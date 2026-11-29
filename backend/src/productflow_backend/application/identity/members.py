"""商家成员与角色用例。

成员关系存放在 ``merchant_members``：``(merchant_id, user_id)`` 复合主键，
``role`` 决定该成员在商家内的能力（判定逻辑见 :mod:`application.identity.scopes`）。

本模块只负责「成员关系怎么变」；能不能改由路由层用
``require_merchant_role(..., Capability.MEMBER_MANAGE)`` 判定。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from productflow_backend.domain.errors import BusinessValidationError, NotFoundError
from productflow_backend.infrastructure.db.identity_models import (
    AccountStatus,
    MembershipStatus,
    MerchantMember,
    MerchantRole,
    User,
    normalize_email,
)
from productflow_backend.infrastructure.db.models import utcnow


@dataclass(frozen=True)
class MemberView:
    """成员视图：成员关系 + 账号快照。"""

    merchant_id: str
    user_id: str
    email: str
    display_name: str
    role: MerchantRole
    status: MembershipStatus
    joined_at: datetime
    is_operator: bool
    user_status: AccountStatus


def _member_view(row: MerchantMember, user: User) -> MemberView:
    return MemberView(
        merchant_id=row.merchant_id,
        user_id=row.user_id,
        email=user.email,
        display_name=user.display_name,
        role=MerchantRole(row.role),
        status=MembershipStatus(row.status),
        joined_at=row.joined_at,
        is_operator=bool(user.is_operator),
        user_status=AccountStatus(user.status),
    )


def find_user_by_email(session: Session, email: str) -> User | None:
    """按规范化邮箱查找账号。"""

    normalized = normalize_email(email)
    if not normalized:
        return None
    return session.scalar(select(User).where(User.email == normalized))


def list_members(session: Session, merchant_id: str) -> list[MemberView]:
    """列出商家下的全部成员（含已停用关系）。"""

    rows = session.scalars(
        select(MerchantMember)
        .where(MerchantMember.merchant_id == merchant_id)
        .order_by(MerchantMember.joined_at, MerchantMember.user_id)
    ).all()
    if not rows:
        return []
    users = {
        user.id: user
        for user in session.scalars(
            select(User).where(User.id.in_([row.user_id for row in rows]))
        ).all()
    }
    return [_member_view(row, users[row.user_id]) for row in rows if row.user_id in users]


def get_member(session: Session, merchant_id: str, user_id: str) -> MemberView | None:
    """读取单个成员；不存在返回 ``None``。"""

    row = session.get(MerchantMember, (merchant_id, user_id))
    if row is None:
        return None
    user = session.get(User, user_id)
    if user is None:
        return None
    return _member_view(row, user)


def owner_count(session: Session, merchant_id: str) -> int:
    """统计商家下仍然有效的 owner 数量。"""

    return int(
        session.scalar(
            select(func.count())
            .select_from(MerchantMember)
            .where(
                MerchantMember.merchant_id == merchant_id,
                MerchantMember.role == MerchantRole.OWNER.value,
                MerchantMember.status == MembershipStatus.ACTIVE.value,
            )
        )
        or 0
    )


def add_member(
    session: Session,
    merchant_id: str,
    user_id: str,
    role: MerchantRole | str,
) -> MemberView:
    """把账号加入商家并授予角色。

    账号必须已存在；已是有效成员的账号不能重复加入。
    """

    resolved_role = MerchantRole(role)
    user = session.get(User, user_id)
    if user is None:
        raise NotFoundError("账号不存在")
    existing = session.get(MerchantMember, (merchant_id, user_id))
    if existing is not None and existing.status == MembershipStatus.ACTIVE.value:
        raise BusinessValidationError("该账号已经是本商家成员")
    if existing is not None:
        existing.role = resolved_role.value
        existing.status = MembershipStatus.ACTIVE.value
        existing.joined_at = utcnow()
        session.flush()
        return _member_view(existing, user)
    row = MerchantMember(
        merchant_id=merchant_id,
        user_id=user_id,
        role=resolved_role.value,
        status=MembershipStatus.ACTIVE.value,
        joined_at=utcnow(),
    )
    session.add(row)
    session.flush()
    return _member_view(row, user)


def update_member_role(
    session: Session,
    merchant_id: str,
    user_id: str,
    role: MerchantRole | str,
) -> MemberView:
    """调整成员角色；不允许把最后一个有效 owner 降级。"""

    resolved_role = MerchantRole(role)
    row = session.get(MerchantMember, (merchant_id, user_id))
    if row is None:
        raise NotFoundError("成员不存在")
    user = session.get(User, user_id)
    if user is None:
        raise NotFoundError("账号不存在")
    if row.role == MerchantRole.OWNER.value and resolved_role != MerchantRole.OWNER:
        if owner_count(session, merchant_id) <= 1:
            raise BusinessValidationError("商家必须保留至少一名 Owner")
    row.role = resolved_role.value
    session.flush()
    return _member_view(row, user)


def set_member_status(
    session: Session,
    merchant_id: str,
    user_id: str,
    status: MembershipStatus | str,
) -> MemberView:
    """启用/停用成员关系；不允许停用最后一个有效 owner。"""

    resolved_status = MembershipStatus(status)
    row = session.get(MerchantMember, (merchant_id, user_id))
    if row is None:
        raise NotFoundError("成员不存在")
    user = session.get(User, user_id)
    if user is None:
        raise NotFoundError("账号不存在")
    if resolved_status != MembershipStatus.ACTIVE and row.role == MerchantRole.OWNER.value:
        if owner_count(session, merchant_id) <= 1:
            raise BusinessValidationError("商家必须保留至少一名 Owner")
    row.status = resolved_status.value
    session.flush()
    return _member_view(row, user)


def remove_member(session: Session, merchant_id: str, user_id: str) -> None:
    """移除成员；不允许移除最后一个有效 owner。"""

    row = session.get(MerchantMember, (merchant_id, user_id))
    if row is None:
        raise NotFoundError("成员不存在")
    if row.role == MerchantRole.OWNER.value and row.status == MembershipStatus.ACTIVE.value:
        if owner_count(session, merchant_id) <= 1:
            raise BusinessValidationError("商家必须保留至少一名 Owner")
    session.delete(row)
    session.flush()


__all__ = [
    "MemberView",
    "add_member",
    "find_user_by_email",
    "get_member",
    "list_members",
    "normalize_email",
    "owner_count",
    "remove_member",
    "set_member_status",
    "update_member_role",
]
