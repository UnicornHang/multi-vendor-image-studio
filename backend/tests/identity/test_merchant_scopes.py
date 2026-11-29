"""商家作用域隔离测试：跨商家统一 404，不泄漏「存在但无权」与「不存在」的区别。"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.identity.scopes import (
    CROSS_MERCHANT_DETAIL,
    Capability,
    IdentityContext,
    current_membership,
    is_operator,
    require_merchant_role,
    scope_merchant,
)
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.infrastructure.db.identity_models import (
    AccountStatus,
    MembershipStatus,
    Merchant,
    MerchantMember,
    MerchantRole,
    MerchantStatus,
    User,
)
from productflow_backend.presentation.errors import business_error_to_response


def _make_merchant(session: Session, name: str = "商家 A") -> Merchant:
    merchant = Merchant(name=name, status=MerchantStatus.ACTIVE.value)
    session.add(merchant)
    session.flush()
    return merchant


def _make_user(session: Session, email: str = "user@example.com", *, is_operator: bool = False) -> User:
    user = User(
        email=email,
        password_hash="hash",
        display_name=email.split("@")[0],
        is_operator=is_operator,
        status=AccountStatus.ACTIVE.value,
    )
    session.add(user)
    session.flush()
    return user


def _add_member(
    session: Session,
    merchant: Merchant,
    user: User,
    role: MerchantRole = MerchantRole.OWNER,
    *,
    status: MembershipStatus = MembershipStatus.ACTIVE,
) -> MerchantMember:
    member = MerchantMember(
        merchant_id=merchant.id,
        user_id=user.id,
        role=role.value,
        status=status.value,
    )
    session.add(member)
    session.flush()
    return member


def _context(session: Session, user: User | None, merchant: Merchant | None) -> IdentityContext:
    return IdentityContext(
        session=session,
        user_id=user.id if user else None,
        merchant_id=merchant.id if merchant else None,
    )


def test_current_membership_returns_none_without_member_row(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)

    assert current_membership(_context(db_session, user, merchant)) is None


def test_current_membership_returns_active_membership(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    _add_member(db_session, merchant, user, MerchantRole.ADMIN)

    membership = current_membership(_context(db_session, user, merchant))

    assert membership is not None
    assert membership.merchant_id == merchant.id
    assert membership.user_id == user.id
    assert membership.role == MerchantRole.ADMIN
    assert membership.status == MembershipStatus.ACTIVE


def test_current_membership_is_none_for_suspended_member(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    _add_member(db_session, merchant, user, MerchantRole.OWNER, status=MembershipStatus.SUSPENDED)

    assert current_membership(_context(db_session, user, merchant)) is None


def test_current_membership_is_none_without_merchant_or_user(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    _add_member(db_session, merchant, user, MerchantRole.OWNER)

    assert current_membership(_context(db_session, user, None)) is None
    assert current_membership(_context(db_session, None, merchant)) is None
    assert current_membership(_context(db_session, None, None)) is None


def test_require_merchant_role_passes_for_permitted_role(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    _add_member(db_session, merchant, user, MerchantRole.OWNER)

    membership = require_merchant_role(
        _context(db_session, user, merchant),
        merchant.id,
        Capability.PRODUCT_DELETE,
    )

    assert membership.role == MerchantRole.OWNER


def test_require_merchant_role_raises_404_without_membership(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    other_merchant = _make_merchant(db_session, "商家 B")
    user = _make_user(db_session)
    _add_member(db_session, other_merchant, user, MerchantRole.OWNER)

    with pytest.raises(NotFoundError) as excinfo:
        require_merchant_role(
            _context(db_session, user, merchant),
            merchant.id,
            Capability.PRODUCT_READ,
        )

    assert excinfo.value.status_code == 404
    assert str(excinfo.value) == CROSS_MERCHANT_DETAIL


def test_require_merchant_role_raises_404_when_role_is_insufficient(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    _add_member(db_session, merchant, user, MerchantRole.VIEWER)

    with pytest.raises(NotFoundError) as excinfo:
        require_merchant_role(
            _context(db_session, user, merchant),
            merchant.id,
            Capability.PRODUCT_WRITE,
        )

    assert excinfo.value.status_code == 404
    assert str(excinfo.value) == CROSS_MERCHANT_DETAIL


def test_cross_merchant_and_missing_resource_return_identical_responses(db_session: Session) -> None:
    """跨商家、角色不足、资源不存在三者的 HTTP 响应必须完全一致。"""

    merchant = _make_merchant(db_session)
    other_merchant = _make_merchant(db_session, "商家 B")
    user = _make_user(db_session)
    _add_member(db_session, merchant, user, MerchantRole.VIEWER)

    context = _context(db_session, user, other_merchant)

    with pytest.raises(NotFoundError) as cross_merchant:
        require_merchant_role(context, other_merchant.id, Capability.PRODUCT_READ)
    with pytest.raises(NotFoundError) as insufficient_role:
        require_merchant_role(context, merchant.id, Capability.PRODUCT_WRITE)
    with pytest.raises(NotFoundError) as missing_resource:
        raise NotFoundError(CROSS_MERCHANT_DETAIL)

    assert str(cross_merchant.value) == str(insufficient_role.value) == str(missing_resource.value)
    assert (
        business_error_to_response(cross_merchant.value).body
        == business_error_to_response(insufficient_role.value).body
        == business_error_to_response(missing_resource.value).body
    )
    assert business_error_to_response(cross_merchant.value).status_code == 404


def test_require_merchant_role_does_not_leak_merchant_existence(db_session: Session) -> None:
    """不存在的商家与无权访问的商家，异常文案完全一致。"""

    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    _add_member(db_session, merchant, user, MerchantRole.VIEWER)
    context = _context(db_session, user, merchant)

    with pytest.raises(NotFoundError) as existing_but_forbidden:
        require_merchant_role(context, merchant.id, Capability.MEMBER_MANAGE)
    with pytest.raises(NotFoundError) as unknown_merchant:
        require_merchant_role(context, "00000000-0000-0000-0000-000000000000", Capability.MEMBER_MANAGE)

    assert str(existing_but_forbidden.value) == str(unknown_merchant.value)


def test_scope_merchant_filters_query_by_merchant_column(db_session: Session) -> None:
    merchant = _make_merchant(db_session, "商家 A")
    other_merchant = _make_merchant(db_session, "商家 B")
    user = _make_user(db_session)
    member = _add_member(db_session, merchant, user, MerchantRole.OWNER)
    other_member = _add_member(db_session, other_merchant, user, MerchantRole.OWNER)

    scoped = scope_merchant(
        select(MerchantMember),
        MerchantMember.merchant_id,
        merchant.id,
    )
    rows = db_session.scalars(scoped).all()

    assert [row.merchant_id for row in rows] == [member.merchant_id]
    assert other_member.merchant_id not in [row.merchant_id for row in rows]


def test_scope_merchant_accepts_column_name_string(db_session: Session) -> None:
    merchant = _make_merchant(db_session, "商家 A")
    other_merchant = _make_merchant(db_session, "商家 B")
    user = _make_user(db_session)
    _add_member(db_session, merchant, user, MerchantRole.OWNER)
    _add_member(db_session, other_merchant, user, MerchantRole.OWNER)

    scoped = scope_merchant(select(MerchantMember), "merchant_id", merchant.id)
    rows = db_session.scalars(scoped).all()

    assert {row.merchant_id for row in rows} == {merchant.id}


def test_is_operator_does_not_depend_on_membership(db_session: Session) -> None:
    operator = _make_user(db_session, "operator@example.com", is_operator=True)
    normal = _make_user(db_session, "normal@example.com")

    assert is_operator(_context(db_session, operator, None)) is True
    assert is_operator(_context(db_session, normal, None)) is False
    assert is_operator(_context(db_session, None, None)) is False


def test_is_operator_honours_context_flag(db_session: Session) -> None:
    normal = _make_user(db_session, "normal@example.com")
    context = IdentityContext(session=db_session, user_id=normal.id, operator=True)

    assert is_operator(context) is True


def test_operator_flag_does_not_grant_merchant_access(db_session: Session) -> None:
    """Operator 是独立权限位，不自动获得任何商家的成员权限。"""

    merchant = _make_merchant(db_session)
    operator = _make_user(db_session, "operator@example.com", is_operator=True)

    with pytest.raises(NotFoundError) as excinfo:
        require_merchant_role(
            _context(db_session, operator, merchant),
            merchant.id,
            Capability.PRODUCT_READ,
        )

    assert str(excinfo.value) == CROSS_MERCHANT_DETAIL
