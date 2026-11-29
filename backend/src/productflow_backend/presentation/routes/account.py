from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from productflow_backend.application.identity.auth import (
    AccountProfileData,
    AuthError,
    change_password,
    load_account_profile,
    update_display_name,
    update_own_merchant_name,
    update_preferences,
)
from productflow_backend.application.identity.ratelimit import AttemptLimiter, get_attempt_limiter
from productflow_backend.application.identity.scopes import CROSS_MERCHANT_DETAIL
from productflow_backend.application.identity.sessions import (
    ACCOUNT_SESSION_DEFAULT_LIMIT,
    ACCOUNT_SESSION_MAX_LIMIT,
    Principal,
    list_account_sessions,
    revoke_own_session,
)
from productflow_backend.domain.errors import NotFoundError
from productflow_backend.presentation.deps import (
    admit_credential,
    get_session,
    require_principal,
)
from productflow_backend.presentation.schemas.account import (
    AccountMerchantRequest,
    AccountPasswordRequest,
    AccountPreferencesRequest,
    AccountProfileResponse,
    AccountSessionPageResponse,
    AccountSessionView,
    AccountUpdateRequest,
    OkResponse,
)
from productflow_backend.presentation.schemas.auth import (
    AccountPreferencesView,
    SessionMerchantView,
    SessionUserView,
)
from productflow_backend.presentation.session import clear_session

router = APIRouter(prefix="/api/account", tags=["account"])


def _profile_response(profile: AccountProfileData) -> AccountProfileResponse:
    return AccountProfileResponse(
        user=SessionUserView(
            id=profile.user_id,
            email=profile.email,
            display_name=profile.display_name,
            is_operator=profile.is_operator,
        ),
        merchant=(
            SessionMerchantView(
                id=profile.merchant_id,
                name=profile.merchant_name or "",
                status=profile.merchant_status or "",
            )
            if profile.merchant_id
            else None
        ),
        preferences=AccountPreferencesView(locale=profile.locale, theme=profile.theme),
    )


def _merchant_response(profile: AccountProfileData) -> SessionMerchantView:
    if not profile.merchant_id:
        # 没有自有商家时按跨商家访问处理：统一 404，不泄露账号归属状态。
        raise NotFoundError(CROSS_MERCHANT_DETAIL)
    return SessionMerchantView(
        id=profile.merchant_id,
        name=profile.merchant_name or "",
        status=profile.merchant_status or "",
    )


@router.get("", response_model=AccountProfileResponse)
def get_account(
    principal: Principal = Depends(require_principal),
    session: Session = Depends(get_session),
) -> AccountProfileResponse:
    """读取当前账号的资料、自有商家与偏好。"""

    return _profile_response(load_account_profile(session, principal.user_id))


@router.patch("", response_model=AccountProfileResponse)
def update_account(
    payload: AccountUpdateRequest,
    principal: Principal = Depends(require_principal),
    session: Session = Depends(get_session),
) -> AccountProfileResponse:
    """修改当前账号的显示名。"""

    profile = update_display_name(
        session,
        user_id=principal.user_id,
        display_name=payload.display_name,
    )
    return _profile_response(profile)


@router.patch("/preferences", response_model=AccountPreferencesView)
def update_account_preferences(
    payload: AccountPreferencesRequest,
    principal: Principal = Depends(require_principal),
    session: Session = Depends(get_session),
) -> AccountPreferencesView:
    """更新当前账号的界面偏好（只更新请求里出现的字段）。"""

    provided = payload.model_fields_set
    if "locale" in provided and payload.locale is None:
        raise AuthError("语言偏好无效")
    if "theme" in provided and payload.theme is None:
        raise AuthError("主题偏好无效")
    profile = update_preferences(
        session,
        user_id=principal.user_id,
        locale=payload.locale if "locale" in provided else None,
        theme=payload.theme if "theme" in provided else None,
    )
    return AccountPreferencesView(locale=profile.locale, theme=profile.theme)


@router.patch("/merchant", response_model=SessionMerchantView)
def update_account_merchant(
    payload: AccountMerchantRequest,
    principal: Principal = Depends(require_principal),
    session: Session = Depends(get_session),
) -> SessionMerchantView:
    """重命名当前账号的自有商家。"""

    profile = update_own_merchant_name(
        session,
        user_id=principal.user_id,
        name=payload.name,
    )
    return _merchant_response(profile)


@router.post("/password", response_model=OkResponse)
def change_account_password(
    payload: AccountPasswordRequest,
    request: Request,
    principal: Principal = Depends(require_principal),
    session: Session = Depends(get_session),
    limiter: AttemptLimiter = Depends(get_attempt_limiter),
) -> OkResponse:
    """修改当前账号的密码。

    成功后该账号的全部会话（含当前会话）都被吊销，因此浏览器 Cookie 一并清空。
    """

    admit_credential(request, limiter, principal.email)
    change_password(
        session,
        user_id=principal.user_id,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    clear_session(request)
    return OkResponse()


@router.get("/sessions", response_model=AccountSessionPageResponse)
def get_account_sessions(
    after: str | None = Query(default=None),
    limit: int = Query(default=ACCOUNT_SESSION_DEFAULT_LIMIT, ge=1, le=ACCOUNT_SESSION_MAX_LIMIT),
    principal: Principal = Depends(require_principal),
    session: Session = Depends(get_session),
) -> AccountSessionPageResponse:
    """列出当前账号的会话；当前会话标记 ``current: true``。"""

    page = list_account_sessions(
        session,
        user_id=principal.user_id,
        current_session_id=principal.session_id,
        after=after,
        limit=limit,
    )
    return AccountSessionPageResponse(
        items=[
            AccountSessionView(
                id=item.id,
                created_at=item.created_at,
                expires_at=item.expires_at,
                current=item.current,
            )
            for item in page.items
        ],
        next_cursor=page.next_cursor,
    )


@router.delete("/sessions/{session_id}", response_model=OkResponse)
def revoke_account_session(
    session_id: str,
    request: Request,
    principal: Principal = Depends(require_principal),
    session: Session = Depends(get_session),
) -> OkResponse:
    """吊销当前账号的某个会话。

    会话不存在或属于别的账号时统一 404（与「资源不存在」文案一致）。
    """

    revoke_own_session(session, user_id=principal.user_id, session_id=session_id)
    session.commit()
    if session_id.strip() == principal.session_id:
        clear_session(request)
    return OkResponse()


__all__ = ["router"]
