"""商家、账号与成员关系的数据模型。

与既有业务表相比，这组表是「多租户隔离根」：

- ``merchants`` 是商家作用域的根，商品/素材/任务/额度都按商家隔离；
- ``users`` 是可认证账号，**不带** ``merchant_id``，归属关系走 ``merchant_members``，
  以便一个商家下存在多个成员；
- ``merchant_members`` 承载 (merchant_id, user_id) -> role 的成员关系。

枚举列统一使用 ``String`` + ``CHECK`` 约束（不建 PG 原生 enum），
保证 SQLite 测试库与 PG 生产库结构一致。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from productflow_backend.infrastructure.db.models import Base, TimestampMixin, new_id, utcnow


def normalize_email(email: str) -> str:
    """规范化邮箱：去首尾空白并转小写，作为账号唯一键的存储形式。"""

    return (email or "").strip().lower()


class MerchantStatus(StrEnum):
    """商家状态：正常 / 停用。"""

    ACTIVE = "active"
    SUSPENDED = "suspended"


class AccountStatus(StrEnum):
    """账号状态：正常 / 停用。"""

    ACTIVE = "active"
    SUSPENDED = "suspended"


class MembershipStatus(StrEnum):
    """成员关系状态：正常 / 已退出或被停用。"""

    ACTIVE = "active"
    SUSPENDED = "suspended"


class MerchantRole(StrEnum):
    """商家成员角色，决定该成员在商家内的能力。"""

    OWNER = "owner"
    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"


MERCHANT_STATUS_VALUES = tuple(member.value for member in MerchantStatus)
ACCOUNT_STATUS_VALUES = tuple(member.value for member in AccountStatus)
MEMBERSHIP_STATUS_VALUES = tuple(member.value for member in MembershipStatus)
MERCHANT_ROLE_VALUES = tuple(member.value for member in MerchantRole)


def _in_check(column: str, values: tuple[str, ...]) -> str:
    rendered = ", ".join(f"'{value}'" for value in values)
    return f"{column} IN ({rendered})"


class Merchant(Base, TimestampMixin):
    """商家：账号商品、素材、任务与额度的隔离根。"""

    __tablename__ = "merchants"
    __table_args__ = (
        CheckConstraint(_in_check("status", MERCHANT_STATUS_VALUES), name="ck_merchants_status"),
        Index("ix_merchants_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=MerchantStatus.ACTIVE.value)

    members: Mapped[list[MerchantMember]] = relationship(
        back_populates="merchant",
        cascade="all, delete-orphan",
    )
    api_keys: Mapped[list[ApiKey]] = relationship(
        back_populates="merchant",
        cascade="all, delete-orphan",
    )


class User(Base, TimestampMixin):
    """账号：可认证自然人；站点 Operator 用 ``is_operator`` 单独标记。"""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(_in_check("status", ACCOUNT_STATUS_VALUES), name="ck_users_status"),
        Index("uq_users_email", "email", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_operator: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=AccountStatus.ACTIVE.value)
    locale: Mapped[str] = mapped_column(String(16), nullable=False, default="zh-CN")
    theme: Mapped[str] = mapped_column(String(16), nullable=False, default="system")

    memberships: Mapped[list[MerchantMember]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    @validates("email")
    def _normalize_email(self, _key: str, value: str) -> str:
        """写入时归一化邮箱，保证唯一约束与查询都基于同一个规范形式。"""

        return normalize_email(value)


class MerchantMember(Base, TimestampMixin):
    """商家成员：账号在某个商家下的角色。

    复合主键 ``(merchant_id, user_id)`` 保证同一账号在一个商家内只有一条成员关系。
    """

    __tablename__ = "merchant_members"
    __table_args__ = (
        CheckConstraint(_in_check("role", MERCHANT_ROLE_VALUES), name="ck_merchant_members_role"),
        CheckConstraint(_in_check("status", MEMBERSHIP_STATUS_VALUES), name="ck_merchant_members_status"),
        Index("ix_merchant_members_user_id", "user_id"),
    )

    merchant_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("merchants.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=MembershipStatus.ACTIVE.value)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    merchant: Mapped[Merchant] = relationship(back_populates="members")
    user: Mapped[User] = relationship(back_populates="memberships")


class AuthSession(Base):
    """密码会话：cookie 只保存 session id，行可被撤销。"""

    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_auth_sessions_user_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class RegistrationChallenge(Base):
    """邮箱注册验证码；只保存验证码哈希，不保存明文。"""

    __tablename__ = "registration_challenges"
    __table_args__ = (Index("ix_registration_challenges_email", "email"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resend_available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class PasswordRecoveryChallenge(Base):
    """找回密码验证码；与注册验证码分表，避免两种用途共享消费与重放语义。"""

    __tablename__ = "password_recovery_challenges"
    __table_args__ = (Index("ix_password_recovery_challenges_user_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class ApiKey(Base):
    """开放 API 凭证：明文只在创建时返回一次，库内只存哈希与展示用前缀。"""

    __tablename__ = "api_keys"
    __table_args__ = (
        Index("uq_api_keys_key_prefix", "key_prefix", unique=True),
        Index("ix_api_keys_merchant_id", "merchant_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    merchant_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("merchants.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    merchant: Mapped[Merchant] = relationship(back_populates="api_keys")


def identity_table_names() -> tuple[str, ...]:
    """返回身份相关表名，供迁移自检与测试使用。"""

    return (
        Merchant.__tablename__,
        User.__tablename__,
        MerchantMember.__tablename__,
        AuthSession.__tablename__,
        RegistrationChallenge.__tablename__,
        PasswordRecoveryChallenge.__tablename__,
        ApiKey.__tablename__,
    )
