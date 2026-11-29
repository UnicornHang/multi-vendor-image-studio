from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from productflow_backend.presentation.schemas.auth import (
    AccountPreferencesView,
    SessionMerchantView,
    SessionUserView,
)


class AccountProfileResponse(BaseModel):
    """账号资料：账号 + 自有商家 + 偏好（永不包含密码或哈希）。"""

    user: SessionUserView
    merchant: SessionMerchantView | None = None
    preferences: AccountPreferencesView


class AccountUpdateRequest(BaseModel):
    display_name: str


class AccountPreferencesRequest(BaseModel):
    """部分偏好：只更新请求体里出现的字段。"""

    locale: str | None = None
    theme: str | None = None


class AccountMerchantRequest(BaseModel):
    name: str


class AccountPasswordRequest(BaseModel):
    current_password: str
    new_password: str


class AccountSessionView(BaseModel):
    id: str
    created_at: datetime
    expires_at: datetime
    current: bool


class AccountSessionPageResponse(BaseModel):
    items: list[AccountSessionView]
    next_cursor: str | None = None


class OkResponse(BaseModel):
    ok: bool = True


__all__ = [
    "AccountMerchantRequest",
    "AccountPasswordRequest",
    "AccountPreferencesRequest",
    "AccountProfileResponse",
    "AccountSessionPageResponse",
    "AccountSessionView",
    "AccountUpdateRequest",
    "OkResponse",
]
