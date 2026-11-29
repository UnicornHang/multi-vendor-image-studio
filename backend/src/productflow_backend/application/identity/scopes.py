"""商家作用域与角色判定。

本模块是角色能力的**唯一判定来源**：所有路由想要判断「当前账号在某商家下能不能做某件事」，
都必须走 ``require_merchant_role``，不要在别处另写一份角色分支。

防枚举约定：跨商家访问、商家不存在、角色不足，一律返回同一个 404 文案
（``CROSS_MERCHANT_DETAIL``），不区分「存在但无权」与「根本不存在」。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from productflow_backend.domain.errors import NotFoundError
from productflow_backend.infrastructure.db.identity_models import (
    MembershipStatus,
    MerchantRole,
    MerchantStatus,
    User,
)

# 跨商家根对象统一对外 404，防枚举：与「资源不存在」使用完全一致的文案。
CROSS_MERCHANT_DETAIL = "资源不存在"


class Capability(StrEnum):
    """商家内可被角色授予的能力。"""

    PRODUCT_READ = "product:read"
    PRODUCT_WRITE = "product:write"
    PRODUCT_DELETE = "product:delete"
    ASSET_READ = "asset:read"
    ASSET_WRITE = "asset:write"
    IMAGE_GENERATE = "image:generate"
    QUOTA_READ = "quota:read"
    QUOTA_WRITE = "quota:write"
    MEMBER_MANAGE = "member:manage"


class AccessLevel(StrEnum):
    """资源在角色下的访问级别。"""

    NONE = "none"
    READ = "read"
    WRITE = "write"


# 角色 -> 能力集合。这是角色矩阵的唯一事实来源，其余视图都从它派生。
ROLE_CAPABILITIES: dict[MerchantRole, frozenset[Capability]] = {
    MerchantRole.OWNER: frozenset(
        {
            Capability.PRODUCT_READ,
            Capability.PRODUCT_WRITE,
            Capability.PRODUCT_DELETE,
            Capability.ASSET_READ,
            Capability.ASSET_WRITE,
            Capability.IMAGE_GENERATE,
            Capability.QUOTA_READ,
            Capability.QUOTA_WRITE,
            Capability.MEMBER_MANAGE,
        }
    ),
    MerchantRole.ADMIN: frozenset(
        {
            Capability.PRODUCT_READ,
            Capability.PRODUCT_WRITE,
            Capability.ASSET_READ,
            Capability.ASSET_WRITE,
            Capability.IMAGE_GENERATE,
            Capability.QUOTA_READ,
            Capability.MEMBER_MANAGE,
        }
    ),
    MerchantRole.OPERATOR: frozenset(
        {
            Capability.PRODUCT_READ,
            Capability.PRODUCT_WRITE,
            Capability.ASSET_READ,
            Capability.ASSET_WRITE,
            Capability.IMAGE_GENERATE,
            Capability.QUOTA_READ,
        }
    ),
    MerchantRole.VIEWER: frozenset(
        {
            Capability.PRODUCT_READ,
            Capability.ASSET_READ,
            Capability.QUOTA_READ,
        }
    ),
}

# 角色等级，用于「至少是 admin」这类比较；数值越大权限越高。
ROLE_RANK: dict[MerchantRole, int] = {
    MerchantRole.VIEWER: 0,
    MerchantRole.OPERATOR: 1,
    MerchantRole.ADMIN: 2,
    MerchantRole.OWNER: 3,
}


@dataclass(frozen=True)
class RoleMatrixRow:
    """角色矩阵的一行，用于展示与自检。"""

    role: MerchantRole
    products: AccessLevel
    assets: AccessLevel
    image_generation: bool
    quota: AccessLevel
    member_management: bool
    product_delete: bool


def _access_level(capabilities: frozenset[Capability], write: Capability, read: Capability) -> AccessLevel:
    if write in capabilities:
        return AccessLevel.WRITE
    if read in capabilities:
        return AccessLevel.READ
    return AccessLevel.NONE


def role_matrix_row(role: MerchantRole | str) -> RoleMatrixRow:
    """把角色能力集合投影成角色矩阵的一行。"""

    resolved = MerchantRole(role)
    capabilities = ROLE_CAPABILITIES[resolved]
    return RoleMatrixRow(
        role=resolved,
        products=_access_level(capabilities, Capability.PRODUCT_WRITE, Capability.PRODUCT_READ),
        assets=_access_level(capabilities, Capability.ASSET_WRITE, Capability.ASSET_READ),
        image_generation=Capability.IMAGE_GENERATE in capabilities,
        quota=_access_level(capabilities, Capability.QUOTA_WRITE, Capability.QUOTA_READ),
        member_management=Capability.MEMBER_MANAGE in capabilities,
        product_delete=Capability.PRODUCT_DELETE in capabilities,
    )


def role_matrix() -> dict[MerchantRole, RoleMatrixRow]:
    """返回完整角色矩阵。"""

    return {role: role_matrix_row(role) for role in MerchantRole}


def role_allows(role: MerchantRole | str, capability: Capability) -> bool:
    """判断角色是否具备某项能力。"""

    resolved = MerchantRole(role)
    return capability in ROLE_CAPABILITIES[resolved]


def role_at_least(role: MerchantRole | str, minimum: MerchantRole) -> bool:
    """判断角色等级是否不低于 ``minimum``。"""

    return ROLE_RANK[MerchantRole(role)] >= ROLE_RANK[MerchantRole(minimum)]


@dataclass(frozen=True)
class Membership:
    """账号在某商家下的有效成员关系。"""

    merchant_id: str
    user_id: str
    role: MerchantRole
    status: MembershipStatus


@dataclass(frozen=True)
class IdentityContext:
    """请求身份上下文。

    由认证中间件在进入路由前构造：

    - ``user_id``：当前登录账号；匿名请求为 ``None``；
    - ``merchant_id``：本次请求的目标商家；尚未确定时为 ``None``；
    - ``operator``：站点 Operator 标记；``None`` 表示回落到数据库查询；
    - ``session``：数据库会话。
    """

    session: Session
    user_id: str | None = None
    merchant_id: str | None = None
    operator: bool | None = None


def _clean(value: str | None) -> str:
    return (value or "").strip()


def _membership_for(session: Session, user_id: str | None, merchant_id: str | None) -> Membership | None:
    """读取 (merchant_id, user_id) 的成员行；不存在或状态无效返回 ``None``。"""

    from productflow_backend.infrastructure.db.identity_models import MerchantMember

    resolved_user_id = _clean(user_id)
    resolved_merchant_id = _clean(merchant_id)
    if not resolved_user_id or not resolved_merchant_id:
        return None
    row = session.get(MerchantMember, (resolved_merchant_id, resolved_user_id))
    if row is None:
        return None
    if row.status != MembershipStatus.ACTIVE.value:
        return None
    return Membership(
        merchant_id=row.merchant_id,
        user_id=row.user_id,
        role=MerchantRole(row.role),
        status=MembershipStatus(row.status),
    )


def current_membership(context: IdentityContext) -> Membership | None:
    """取当前账号在目标商家下的有效成员关系。

    没有成员行、成员关系已停用、或上下文缺少账号/商家，都返回 ``None``。
    """

    return _membership_for(context.session, context.user_id, context.merchant_id)


def _resolve_column(query: Any, column: Any) -> Any:
    """把字符串列名解析成查询实体的列属性，避免拼接原始 SQL。"""

    if not isinstance(column, str):
        return column
    entity = query.column_descriptions[0].get("entity")
    if entity is None:
        raise ValueError(f"无法在查询中解析列名: {column}")
    return getattr(entity, column)


def scope_merchant(query: Any, column: Any, merchant_id: str) -> Any:
    """给查询追加商家过滤，保证读取路径永远不跨商家。

    ``column`` 可以是映射属性（如 ``Product.merchant_id``），也可以是列名字符串
    （如 ``"merchant_id"``，此时按查询实体的同名属性解析）。
    """

    resolved = _resolve_column(query, column)
    return query.filter(resolved == merchant_id)


def require_merchant_role(
    context: IdentityContext,
    merchant_id: str,
    capability: Capability,
) -> Membership:
    """要求当前账号在目标商家下具备能力，返回成员关系。

    能力不足时抛 **404**（不是 403）：跨商家访问、商家不存在、角色不足三者
    使用完全一致的 detail，避免通过响应差异枚举其他商家的资源。
    """

    membership = _membership_for(context.session, context.user_id, merchant_id)
    if membership is None:
        raise NotFoundError(CROSS_MERCHANT_DETAIL)
    if not role_allows(membership.role, capability):
        raise NotFoundError(CROSS_MERCHANT_DETAIL)
    return membership


def is_operator(context: IdentityContext) -> bool:
    """判断当前账号是否为站点 Operator。

    这是独立权限位，不依赖任何商家成员关系；上下文已带标记时直接采用，
    否则回落到 ``users.is_operator`` 查询。
    """

    if context.operator is not None:
        return bool(context.operator)
    resolved_user_id = _clean(context.user_id)
    if not resolved_user_id:
        return False
    user = context.session.get(User, resolved_user_id)
    return bool(user is not None and user.is_operator)


def merchant_status(context: IdentityContext, merchant_id: str) -> MerchantStatus | None:
    """读取商家状态；商家不存在返回 ``None``。"""

    from productflow_backend.infrastructure.db.identity_models import Merchant

    resolved_merchant_id = _clean(merchant_id)
    if not resolved_merchant_id:
        return None
    merchant = context.session.get(Merchant, resolved_merchant_id)
    if merchant is None:
        return None
    return MerchantStatus(merchant.status)


__all__ = [
    "CROSS_MERCHANT_DETAIL",
    "ROLE_CAPABILITIES",
    "ROLE_RANK",
    "AccessLevel",
    "Capability",
    "IdentityContext",
    "Membership",
    "RoleMatrixRow",
    "current_membership",
    "is_operator",
    "merchant_status",
    "require_merchant_role",
    "role_allows",
    "role_at_least",
    "role_matrix",
    "role_matrix_row",
    "scope_merchant",
]
