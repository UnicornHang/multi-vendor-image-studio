"""身份与商家作用域应用层。

对外暴露三块能力：

- :mod:`~productflow_backend.application.identity.scopes`：商家作用域与角色判定
  （角色矩阵的唯一来源，跨商家统一 404）；
- :mod:`~productflow_backend.application.identity.members`：商家成员与角色用例；
- 账号/会话/验证码/开放 API 凭证的表模型位于
  :mod:`productflow_backend.infrastructure.db.identity_models`。
"""

from productflow_backend.application.identity.members import (
    MemberView,
    add_member,
    find_user_by_email,
    get_member,
    list_members,
    normalize_email,
    owner_count,
    remove_member,
    set_member_status,
    update_member_role,
)
from productflow_backend.application.identity.scopes import (
    CROSS_MERCHANT_DETAIL,
    ROLE_CAPABILITIES,
    ROLE_RANK,
    AccessLevel,
    Capability,
    IdentityContext,
    Membership,
    RoleMatrixRow,
    current_membership,
    is_operator,
    merchant_status,
    require_merchant_role,
    role_allows,
    role_at_least,
    role_matrix,
    role_matrix_row,
    scope_merchant,
)

__all__ = [
    "CROSS_MERCHANT_DETAIL",
    "ROLE_CAPABILITIES",
    "ROLE_RANK",
    "AccessLevel",
    "Capability",
    "IdentityContext",
    "MemberView",
    "Membership",
    "RoleMatrixRow",
    "add_member",
    "current_membership",
    "find_user_by_email",
    "get_member",
    "is_operator",
    "list_members",
    "merchant_status",
    "normalize_email",
    "owner_count",
    "remove_member",
    "require_merchant_role",
    "role_allows",
    "role_at_least",
    "role_matrix",
    "role_matrix_row",
    "scope_merchant",
    "set_member_status",
    "update_member_role",
]
