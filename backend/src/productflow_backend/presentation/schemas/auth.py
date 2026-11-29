from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field


class BootstrapRequest(BaseModel):
    """引导初始化：管理员密钥 + 部署管理员账号 + 开发商家。"""

    admin_key: str = Field(default="")
    email: str
    password: str
    display_name: str | None = None
    merchant_name: str


class BootstrapResponse(BaseModel):
    ok: bool = True
    user_id: str
    merchant_id: str


class SessionCreateRequest(BaseModel):
    """邮箱密码登录。"""

    email: str
    password: str


class SessionResponse(BaseModel):
    ok: bool = True


class SessionUserView(BaseModel):
    id: str
    email: str
    display_name: str
    is_operator: bool


class SessionMerchantView(BaseModel):
    id: str
    name: str
    status: str


class AccountPreferencesView(BaseModel):
    locale: str
    theme: str


class AnonymousSessionState(BaseModel):
    """匿名会话态：``user`` / ``merchant`` / ``preferences`` 一律不出现。"""

    authenticated: Literal[False] = False
    access_required: bool
    needs_bootstrap: bool
    registration_available: bool


class AuthenticatedSessionState(BaseModel):
    """已认证会话态：必须有 ``user``、``preferences``，``merchant`` 可为 null。"""

    authenticated: Literal[True] = True
    access_required: bool
    needs_bootstrap: bool
    registration_available: bool
    user: SessionUserView
    merchant: SessionMerchantView | None = None
    preferences: AccountPreferencesView


# 判别联合：``authenticated`` 决定走哪一支，保证匿名字段不会出现。
SessionStateResponse = Annotated[
    AnonymousSessionState | AuthenticatedSessionState,
    Field(discriminator="authenticated"),
]


class RegistrationCodeRequest(BaseModel):
    email: str


class RegistrationCodeResponse(BaseModel):
    challenge_id: str
    retry_after_seconds: int


class RegisterRequest(BaseModel):
    email: str
    challenge_id: str
    code: str
    password: str
    display_name: str | None = None
    merchant_name: str


class RegisterResponse(BaseModel):
    ok: bool = True
    user_id: str
    merchant_id: str


class PasswordRecoveryRequest(BaseModel):
    email: str


class PasswordRecoveryChallengeResponse(BaseModel):
    challenge_id: str
    expires_in_seconds: int
    resend_after_seconds: int


class PasswordRecoveryConfirmRequest(BaseModel):
    email: str
    challenge_id: str
    code: str
    new_password: str


__all__ = [
    "AccountPreferencesView",
    "AnonymousSessionState",
    "AuthenticatedSessionState",
    "BootstrapRequest",
    "BootstrapResponse",
    "PasswordRecoveryChallengeResponse",
    "PasswordRecoveryConfirmRequest",
    "PasswordRecoveryRequest",
    "RegistrationCodeRequest",
    "RegistrationCodeResponse",
    "RegisterRequest",
    "RegisterResponse",
    "SessionCreateRequest",
    "SessionMerchantView",
    "SessionResponse",
    "SessionStateResponse",
    "SessionUserView",
]
