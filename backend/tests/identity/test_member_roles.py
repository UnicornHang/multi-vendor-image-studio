"""角色矩阵与成员用例测试。"""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from productflow_backend.application.identity.members import (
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
    AccessLevel,
    Capability,
    RoleMatrixRow,
    role_allows,
    role_at_least,
    role_matrix,
    role_matrix_row,
)
from productflow_backend.domain.errors import BusinessValidationError, NotFoundError
from productflow_backend.infrastructure.db.identity_models import (
    AccountStatus,
    MembershipStatus,
    Merchant,
    MerchantRole,
    MerchantStatus,
    User,
)

ALL_CAPABILITIES = tuple(Capability)

# 角色矩阵：每个角色对每项能力的允许/拒绝。
EXPECTED_CAPABILITIES: dict[MerchantRole, dict[Capability, bool]] = {
    MerchantRole.OWNER: {
        Capability.PRODUCT_READ: True,
        Capability.PRODUCT_WRITE: True,
        Capability.PRODUCT_DELETE: True,
        Capability.ASSET_READ: True,
        Capability.ASSET_WRITE: True,
        Capability.IMAGE_GENERATE: True,
        Capability.QUOTA_READ: True,
        Capability.QUOTA_WRITE: True,
        Capability.MEMBER_MANAGE: True,
    },
    MerchantRole.ADMIN: {
        Capability.PRODUCT_READ: True,
        Capability.PRODUCT_WRITE: True,
        Capability.PRODUCT_DELETE: False,
        Capability.ASSET_READ: True,
        Capability.ASSET_WRITE: True,
        Capability.IMAGE_GENERATE: True,
        Capability.QUOTA_READ: True,
        Capability.QUOTA_WRITE: False,
        Capability.MEMBER_MANAGE: True,
    },
    MerchantRole.OPERATOR: {
        Capability.PRODUCT_READ: True,
        Capability.PRODUCT_WRITE: True,
        Capability.PRODUCT_DELETE: False,
        Capability.ASSET_READ: True,
        Capability.ASSET_WRITE: True,
        Capability.IMAGE_GENERATE: True,
        Capability.QUOTA_READ: True,
        Capability.QUOTA_WRITE: False,
        Capability.MEMBER_MANAGE: False,
    },
    MerchantRole.VIEWER: {
        Capability.PRODUCT_READ: True,
        Capability.PRODUCT_WRITE: False,
        Capability.PRODUCT_DELETE: False,
        Capability.ASSET_READ: True,
        Capability.ASSET_WRITE: False,
        Capability.IMAGE_GENERATE: False,
        Capability.QUOTA_READ: True,
        Capability.QUOTA_WRITE: False,
        Capability.MEMBER_MANAGE: False,
    },
}

# 角色矩阵（粗粒度）：商品 / 素材 / 生图 / 额度 / 成员管理 / 删除商品。
EXPECTED_MATRIX: dict[MerchantRole, RoleMatrixRow] = {
    MerchantRole.OWNER: RoleMatrixRow(
        role=MerchantRole.OWNER,
        products=AccessLevel.WRITE,
        assets=AccessLevel.WRITE,
        image_generation=True,
        quota=AccessLevel.WRITE,
        member_management=True,
        product_delete=True,
    ),
    MerchantRole.ADMIN: RoleMatrixRow(
        role=MerchantRole.ADMIN,
        products=AccessLevel.WRITE,
        assets=AccessLevel.WRITE,
        image_generation=True,
        quota=AccessLevel.READ,
        member_management=True,
        product_delete=False,
    ),
    MerchantRole.OPERATOR: RoleMatrixRow(
        role=MerchantRole.OPERATOR,
        products=AccessLevel.WRITE,
        assets=AccessLevel.WRITE,
        image_generation=True,
        quota=AccessLevel.READ,
        member_management=False,
        product_delete=False,
    ),
    MerchantRole.VIEWER: RoleMatrixRow(
        role=MerchantRole.VIEWER,
        products=AccessLevel.READ,
        assets=AccessLevel.READ,
        image_generation=False,
        quota=AccessLevel.READ,
        member_management=False,
        product_delete=False,
    ),
}


def _make_merchant(session: Session, name: str = "商家") -> Merchant:
    merchant = Merchant(name=name, status=MerchantStatus.ACTIVE.value)
    session.add(merchant)
    session.flush()
    return merchant


def _make_user(session: Session, email: str = "user@example.com") -> User:
    user = User(
        email=email,
        password_hash="hash",
        display_name=email.split("@")[0],
        status=AccountStatus.ACTIVE.value,
    )
    session.add(user)
    session.flush()
    return user


def test_every_role_capability_pair_matches_the_matrix() -> None:
    for role, expectations in EXPECTED_CAPABILITIES.items():
        for capability in ALL_CAPABILITIES:
            assert role_allows(role, capability) is expectations[capability], (
                f"{role} 对 {capability} 的判定与角色矩阵不一致"
            )


def test_role_matrix_rows_match_the_specification() -> None:
    assert role_matrix() == EXPECTED_MATRIX
    for role, expected in EXPECTED_MATRIX.items():
        assert role_matrix_row(role) == expected


def test_role_allows_accepts_string_role() -> None:
    assert role_allows("owner", Capability.MEMBER_MANAGE) is True
    assert role_allows("viewer", Capability.MEMBER_MANAGE) is False


def test_role_ranking() -> None:
    assert role_at_least(MerchantRole.OWNER, MerchantRole.ADMIN) is True
    assert role_at_least(MerchantRole.ADMIN, MerchantRole.ADMIN) is True
    assert role_at_least(MerchantRole.OPERATOR, MerchantRole.ADMIN) is False
    assert role_at_least(MerchantRole.VIEWER, MerchantRole.OPERATOR) is False


def test_normalize_email_lowercases_and_trims() -> None:
    assert normalize_email("  User@Example.COM ") == "user@example.com"
    assert normalize_email("") == ""


def test_find_user_by_email_uses_normalized_form(db_session: Session) -> None:
    _make_user(db_session, "Owner@Example.com")

    assert find_user_by_email(db_session, " owner@example.com ") is not None
    assert find_user_by_email(db_session, "missing@example.com") is None


def test_add_member_creates_membership(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)

    member = add_member(db_session, merchant.id, user.id, MerchantRole.OPERATOR)

    assert member.role == MerchantRole.OPERATOR
    assert member.status == MembershipStatus.ACTIVE
    assert member.email == user.email
    assert owner_count(db_session, merchant.id) == 0


def test_add_member_rejects_duplicate_active_membership(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    add_member(db_session, merchant.id, user.id, MerchantRole.OPERATOR)

    with pytest.raises(BusinessValidationError):
        add_member(db_session, merchant.id, user.id, MerchantRole.VIEWER)


def test_add_member_rejects_unknown_user(db_session: Session) -> None:
    merchant = _make_merchant(db_session)

    with pytest.raises(NotFoundError):
        add_member(db_session, merchant.id, "00000000-0000-0000-0000-000000000000", MerchantRole.OWNER)


def test_add_member_reactivates_suspended_membership(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    add_member(db_session, merchant.id, user.id, MerchantRole.OPERATOR)
    set_member_status(db_session, merchant.id, user.id, MembershipStatus.SUSPENDED)

    member = add_member(db_session, merchant.id, user.id, MerchantRole.ADMIN)

    assert member.role == MerchantRole.ADMIN
    assert member.status == MembershipStatus.ACTIVE


def test_list_and_get_member(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    other_merchant = _make_merchant(db_session, "商家 B")
    user = _make_user(db_session)
    add_member(db_session, merchant.id, user.id, MerchantRole.ADMIN)
    add_member(db_session, other_merchant.id, user.id, MerchantRole.VIEWER)

    members = list_members(db_session, merchant.id)

    assert [member.user_id for member in members] == [user.id]
    assert get_member(db_session, merchant.id, user.id).role == MerchantRole.ADMIN
    assert get_member(db_session, merchant.id, "00000000-0000-0000-0000-000000000000") is None


def test_update_member_role(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    user = _make_user(db_session)
    add_member(db_session, merchant.id, user.id, MerchantRole.OPERATOR)

    member = update_member_role(db_session, merchant.id, user.id, MerchantRole.ADMIN)

    assert member.role == MerchantRole.ADMIN


def test_update_member_role_rejects_missing_member(db_session: Session) -> None:
    merchant = _make_merchant(db_session)

    with pytest.raises(NotFoundError):
        update_member_role(db_session, merchant.id, "00000000-0000-0000-0000-000000000000", MerchantRole.ADMIN)


def test_last_owner_cannot_be_demoted(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    owner = _make_user(db_session, "owner@example.com")
    other = _make_user(db_session, "admin@example.com")
    add_member(db_session, merchant.id, owner.id, MerchantRole.OWNER)
    add_member(db_session, merchant.id, other.id, MerchantRole.ADMIN)

    with pytest.raises(BusinessValidationError):
        update_member_role(db_session, merchant.id, owner.id, MerchantRole.ADMIN)

    assert owner_count(db_session, merchant.id) == 1


def test_owner_can_be_demoted_when_another_owner_exists(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    owner = _make_user(db_session, "owner@example.com")
    second_owner = _make_user(db_session, "owner2@example.com")
    add_member(db_session, merchant.id, owner.id, MerchantRole.OWNER)
    add_member(db_session, merchant.id, second_owner.id, MerchantRole.OWNER)

    member = update_member_role(db_session, merchant.id, owner.id, MerchantRole.VIEWER)

    assert member.role == MerchantRole.VIEWER
    assert owner_count(db_session, merchant.id) == 1


def test_last_owner_cannot_be_suspended(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    owner = _make_user(db_session, "owner@example.com")
    add_member(db_session, merchant.id, owner.id, MerchantRole.OWNER)

    with pytest.raises(BusinessValidationError):
        set_member_status(db_session, merchant.id, owner.id, MembershipStatus.SUSPENDED)


def test_last_owner_cannot_be_removed(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    owner = _make_user(db_session, "owner@example.com")
    add_member(db_session, merchant.id, owner.id, MerchantRole.OWNER)

    with pytest.raises(BusinessValidationError):
        remove_member(db_session, merchant.id, owner.id)


def test_remove_member_deletes_row(db_session: Session) -> None:
    merchant = _make_merchant(db_session)
    owner = _make_user(db_session, "owner@example.com")
    member = _make_user(db_session, "member@example.com")
    add_member(db_session, merchant.id, owner.id, MerchantRole.OWNER)
    add_member(db_session, merchant.id, member.id, MerchantRole.VIEWER)

    remove_member(db_session, merchant.id, member.id)

    assert get_member(db_session, merchant.id, member.id) is None
    assert owner_count(db_session, merchant.id) == 1
