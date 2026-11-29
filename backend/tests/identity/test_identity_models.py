"""商家/账号相关表模型的契约测试：建表、字段、约束。"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from productflow_backend.infrastructure.db.identity_models import (
    AccountStatus,
    ApiKey,
    AuthSession,
    MembershipStatus,
    Merchant,
    MerchantMember,
    MerchantRole,
    MerchantStatus,
    PasswordRecoveryChallenge,
    RegistrationChallenge,
    User,
    identity_table_names,
)
from productflow_backend.infrastructure.db.models import Base, new_id

EXPECTED_TABLE_NAMES = {
    "merchants",
    "users",
    "merchant_members",
    "auth_sessions",
    "registration_challenges",
    "password_recovery_challenges",
    "api_keys",
}


def _check_constraint_names(table: sa.Table) -> set[str]:
    return {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, sa.CheckConstraint) and constraint.name is not None
    }


def _index_names(table: sa.Table) -> set[str]:
    return {index.name for index in table.indexes}


def _foreign_key_map(table: sa.Table) -> dict[str, tuple[str, str | None]]:
    return {
        fk.parent.name: (fk.target_fullname, fk.ondelete)
        for fk in table.foreign_keys
    }


def test_identity_tables_are_registered_in_base_metadata() -> None:
    assert set(identity_table_names()) == EXPECTED_TABLE_NAMES
    for table_name in EXPECTED_TABLE_NAMES:
        assert table_name in Base.metadata.tables


def test_identity_tables_can_be_created_and_dropped() -> None:
    engine = sa.create_engine("sqlite://")
    tables = [Base.metadata.tables[name] for name in identity_table_names()]

    Base.metadata.create_all(engine, tables=tables)
    assert set(sa.inspect(engine).get_table_names()) == EXPECTED_TABLE_NAMES

    Base.metadata.drop_all(engine, tables=tables)
    assert sa.inspect(engine).get_table_names() == []


def test_merchant_table_contract() -> None:
    table = Merchant.__table__
    assert table.c.id.type.length == 36
    assert not table.c.id.nullable
    assert table.c.id.default is not None
    assert table.c.id.default.arg.__name__ == new_id.__name__
    assert table.c.name.type.length == 160
    assert not table.c.name.nullable
    assert table.c.status.type.length == 32
    assert not table.c.status.nullable
    assert table.c.status.default.arg == MerchantStatus.ACTIVE.value
    assert not table.c.created_at.nullable
    assert not table.c.updated_at.nullable
    assert _check_constraint_names(table) == {"ck_merchants_status"}
    assert _index_names(table) == {"ix_merchants_status"}


def test_user_table_contract() -> None:
    table = User.__table__
    assert table.c.id.type.length == 36
    assert table.c.email.type.length == 320
    assert not table.c.email.nullable
    assert table.c.password_hash.type.length == 255
    assert not table.c.password_hash.nullable
    assert table.c.display_name.type.length == 160
    assert not table.c.display_name.nullable
    assert not table.c.is_operator.nullable
    assert table.c.is_operator.default.arg is False
    assert not table.c.status.nullable
    assert table.c.status.default.arg == AccountStatus.ACTIVE.value
    assert table.c.locale.type.length == 16
    assert table.c.locale.default.arg == "zh-CN"
    assert table.c.theme.type.length == 16
    assert table.c.theme.default.arg == "system"
    assert not table.c.created_at.nullable
    assert not table.c.updated_at.nullable
    assert _check_constraint_names(table) == {"ck_users_status"}
    assert _index_names(table) == {"uq_users_email"}
    assert {index.unique for index in table.indexes} == {True}


def test_users_table_has_no_merchant_id_column() -> None:
    """账号不直接归属商家，归属关系由 merchant_members 承载。"""

    assert "merchant_id" not in User.__table__.c


def test_merchant_member_table_contract() -> None:
    table = MerchantMember.__table__
    assert [column.name for column in table.primary_key.columns] == ["merchant_id", "user_id"]
    assert table.c.merchant_id.type.length == 36
    assert table.c.user_id.type.length == 36
    assert table.c.role.type.length == 16
    assert not table.c.role.nullable
    assert table.c.status.type.length == 32
    assert table.c.status.default.arg == MembershipStatus.ACTIVE.value
    assert not table.c.joined_at.nullable
    assert not table.c.created_at.nullable
    assert not table.c.updated_at.nullable
    assert _check_constraint_names(table) == {"ck_merchant_members_role", "ck_merchant_members_status"}
    assert _index_names(table) == {"ix_merchant_members_user_id"}
    assert _foreign_key_map(table) == {
        "merchant_id": ("merchants.id", "CASCADE"),
        "user_id": ("users.id", "CASCADE"),
    }


def test_auth_session_table_contract() -> None:
    table = AuthSession.__table__
    assert table.c.id.type.length == 36
    assert table.c.user_id.type.length == 36
    assert not table.c.user_id.nullable
    assert not table.c.expires_at.nullable
    assert table.c.revoked_at.nullable
    assert not table.c.created_at.nullable
    assert _index_names(table) == {"ix_auth_sessions_user_id"}
    assert _foreign_key_map(table) == {"user_id": ("users.id", "CASCADE")}


def test_registration_challenge_table_contract() -> None:
    table = RegistrationChallenge.__table__
    assert table.c.email.type.length == 320
    assert not table.c.email.nullable
    assert table.c.code_hash.type.length == 255
    assert not table.c.code_hash.nullable
    assert not table.c.failed_attempts.nullable
    assert table.c.failed_attempts.default.arg == 0
    assert not table.c.resend_available_at.nullable
    assert not table.c.expires_at.nullable
    assert table.c.consumed_at.nullable
    assert not table.c.created_at.nullable
    assert _index_names(table) == {"ix_registration_challenges_email"}


def test_password_recovery_challenge_table_contract() -> None:
    table = PasswordRecoveryChallenge.__table__
    assert table.c.user_id.type.length == 36
    assert not table.c.user_id.nullable
    assert table.c.code_hash.type.length == 255
    assert not table.c.failed_attempts.nullable
    assert table.c.failed_attempts.default.arg == 0
    assert not table.c.expires_at.nullable
    assert table.c.consumed_at.nullable
    assert not table.c.created_at.nullable
    assert _index_names(table) == {"ix_password_recovery_challenges_user_id"}
    assert _foreign_key_map(table) == {"user_id": ("users.id", "CASCADE")}


def test_api_key_table_contract() -> None:
    table = ApiKey.__table__
    assert table.c.merchant_id.type.length == 36
    assert not table.c.merchant_id.nullable
    assert table.c.name.type.length == 120
    assert not table.c.name.nullable
    assert table.c.key_prefix.type.length == 32
    assert not table.c.key_prefix.nullable
    assert table.c.key_hash.type.length == 255
    assert not table.c.key_hash.nullable
    assert isinstance(table.c.scopes.type, sa.JSON)
    assert not table.c.scopes.nullable
    assert not table.c.created_at.nullable
    assert table.c.last_used_at.nullable
    assert table.c.revoked_at.nullable
    assert _index_names(table) == {"uq_api_keys_key_prefix", "ix_api_keys_merchant_id"}
    assert _foreign_key_map(table) == {"merchant_id": ("merchants.id", "CASCADE")}


def _seed_identity_rows(session: Session) -> None:
    merchant = Merchant(name="示例商家", status=MerchantStatus.ACTIVE.value)
    user = User(
        email="owner@example.com",
        password_hash="hash",
        display_name="Owner",
        status=AccountStatus.ACTIVE.value,
    )
    session.add_all([merchant, user])
    session.flush()
    session.add(
        MerchantMember(
            merchant_id=merchant.id,
            user_id=user.id,
            role=MerchantRole.OWNER.value,
            status=MembershipStatus.ACTIVE.value,
        )
    )
    session.flush()


def test_identity_rows_round_trip(db_session: Session) -> None:
    _seed_identity_rows(db_session)
    db_session.commit()

    merchant = db_session.query(Merchant).one()
    member = db_session.query(MerchantMember).one()
    assert merchant.name == "示例商家"
    assert member.role == MerchantRole.OWNER.value
    assert len(merchant.id) == 36
    assert len(member.user_id) == 36


def test_status_check_constraints_are_enforced(db_session: Session) -> None:
    db_session.add(Merchant(name="坏商家", status="archived"))
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_role_check_constraint_is_enforced(db_session: Session) -> None:
    merchant = Merchant(name="商家")
    user = User(email="a@example.com", password_hash="h", display_name="A")
    db_session.add_all([merchant, user])
    db_session.flush()
    db_session.add(
        MerchantMember(
            merchant_id=merchant.id,
            user_id=user.id,
            role="superuser",
            status=MembershipStatus.ACTIVE.value,
        )
    )
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_users_email_is_unique(db_session: Session) -> None:
    db_session.add(User(email="dup@example.com", password_hash="h", display_name="A"))
    db_session.flush()
    db_session.add(User(email="dup@example.com", password_hash="h2", display_name="B"))
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_user_email_is_normalized_on_write(db_session: Session) -> None:
    user = User(email="  Owner@Example.COM  ", password_hash="h", display_name="Owner")

    db_session.add(user)
    db_session.flush()

    assert user.email == "owner@example.com"
    assert db_session.query(User).filter(User.email == "owner@example.com").one().id == user.id


def test_users_email_uniqueness_applies_to_normalized_form(db_session: Session) -> None:
    db_session.add(User(email="dup@example.com", password_hash="h", display_name="A"))
    db_session.flush()
    db_session.add(User(email=" DUP@Example.com ", password_hash="h2", display_name="B"))
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_api_keys_key_prefix_is_unique(db_session: Session) -> None:
    merchant = Merchant(name="商家")
    db_session.add(merchant)
    db_session.flush()
    db_session.add(
        ApiKey(
            merchant_id=merchant.id,
            name="key-1",
            key_prefix="pf_live_abc",
            key_hash="hash-1",
            scopes=["product:read"],
        )
    )
    db_session.flush()
    db_session.add(
        ApiKey(
            merchant_id=merchant.id,
            name="key-2",
            key_prefix="pf_live_abc",
            key_hash="hash-2",
            scopes=["product:read"],
        )
    )
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_merchant_members_composite_primary_key_rejects_duplicates(db_session: Session) -> None:
    merchant = Merchant(name="商家")
    user = User(email="dup-member@example.com", password_hash="h", display_name="A")
    db_session.add_all([merchant, user])
    db_session.flush()
    db_session.add(
        MerchantMember(
            merchant_id=merchant.id,
            user_id=user.id,
            role=MerchantRole.OWNER.value,
            status=MembershipStatus.ACTIVE.value,
        )
    )
    db_session.flush()
    db_session.add(
        MerchantMember(
            merchant_id=merchant.id,
            user_id=user.id,
            role=MerchantRole.VIEWER.value,
            status=MembershipStatus.ACTIVE.value,
        )
    )
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()
