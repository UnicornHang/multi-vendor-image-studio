from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from productflow_backend.application.identity.auth import (
    AuthenticationConflict,
    AuthServiceUnavailable,
    TooManyAttempts,
    bootstrap_operator,
    confirm_password_recovery,
    count_users,
    create_password_recovery_challenge,
    create_registration_challenge,
    invalidate_registration_challenge,
    login,
    normalize_and_validate_email,
    operator_exists,
    register_account,
)
from productflow_backend.application.identity.mailer import (
    PASSWORD_RECOVERY_PURPOSE,
    REGISTRATION_PURPOSE,
    Mailer,
    MailerUnavailableError,
    get_mailer,
)
from productflow_backend.application.identity.ratelimit import (
    AttemptLimiter,
    RateLimiterUnavailableError,
    get_attempt_limiter,
)
from productflow_backend.application.identity.sessions import load_principal, revoke_session
from productflow_backend.config import get_runtime_settings, get_settings
from productflow_backend.presentation.deps import get_session
from productflow_backend.presentation.schemas.auth import (
    AnonymousSessionState,
    AuthenticatedSessionState,
    BootstrapRequest,
    BootstrapResponse,
    PasswordRecoveryChallengeResponse,
    PasswordRecoveryConfirmRequest,
    PasswordRecoveryRequest,
    RegisterRequest,
    RegisterResponse,
    RegistrationCodeRequest,
    RegistrationCodeResponse,
    SessionCreateRequest,
    SessionResponse,
    SessionStateResponse,
)
from productflow_backend.presentation.session import bind_session_id, clear_session, read_session_id

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    """取直连对端 IP 作为限流维度。

    刻意**不**信任 ``X-Forwarded-For``：没有可信代理白名单时，转发头可以被伪造，
    用来绕过每 IP 额度。
    """

    host = request.client.host if request.client else ""
    return host.strip() or "unknown"


def _admit_credential(request: Request, limiter: AttemptLimiter, subject: str) -> None:
    """凭据交换前的限流准入。

    限流后端不可用时失败关闭（503）；已登录的读取路径不经过这里，因此仍然可用。
    """

    try:
        decision = limiter.allow(_client_ip(request), subject)
    except RateLimiterUnavailableError as exc:
        raise AuthServiceUnavailable("认证限流服务暂时不可用，请稍后再试") from exc
    if not decision.allowed:
        raise TooManyAttempts(
            "尝试过于频繁，请稍后再试",
            retry_after_seconds=max(1, decision.retry_after_seconds),
        )


@router.post("/bootstrap", response_model=BootstrapResponse)
def bootstrap(
    payload: BootstrapRequest,
    request: Request,
    session: Session = Depends(get_session),
    limiter: AttemptLimiter = Depends(get_attempt_limiter),
) -> BootstrapResponse:
    """用管理员密钥创建部署管理员 + 开发商家。

    同一时刻只允许一个 operator 账号，重复引导返回 409。
    """

    _admit_credential(request, limiter, payload.email)
    result = bootstrap_operator(
        session,
        admin_key=payload.admin_key,
        expected_admin_key=get_settings().admin_access_key,
        email=payload.email,
        password=payload.password,
        display_name=payload.display_name,
        merchant_name=payload.merchant_name,
    )
    bind_session_id(request, result.session_id)
    return BootstrapResponse(user_id=result.user_id, merchant_id=result.merchant_id or "")


@router.post("/session", response_model=SessionResponse)
def create_session(
    payload: SessionCreateRequest,
    request: Request,
    session: Session = Depends(get_session),
    limiter: AttemptLimiter = Depends(get_attempt_limiter),
) -> SessionResponse:
    """邮箱 + 密码登录，成功后签发会话行并把会话 id 写进签名 Cookie。"""

    _admit_credential(request, limiter, payload.email)
    result = login(session, email=payload.email, password=payload.password)
    bind_session_id(request, result.session_id)
    return SessionResponse()


@router.get("/session", response_model=SessionStateResponse)
def get_session_state(
    request: Request,
    session: Session = Depends(get_session),
    mailer: Mailer = Depends(get_mailer),
) -> SessionStateResponse:
    """读取当前会话状态。

    匿名时 ``user`` / ``merchant`` / ``preferences`` 一律不出现；
    已认证时三者齐全（``merchant`` 可为 null）。
    """

    access_required = get_runtime_settings().admin_access_required
    needs_bootstrap = not operator_exists(session)
    registration_available = mailer.available() and count_users(session) > 0

    principal = load_principal(session, read_session_id(request))
    if principal is None:
        return AnonymousSessionState(
            access_required=access_required,
            needs_bootstrap=needs_bootstrap,
            registration_available=registration_available,
        )
    return AuthenticatedSessionState(
        access_required=access_required,
        needs_bootstrap=needs_bootstrap,
        registration_available=registration_available,
        user={
            "id": principal.user_id,
            "email": principal.email,
            "display_name": principal.display_name,
            "is_operator": principal.is_operator,
        },
        merchant=(
            {
                "id": principal.merchant_id,
                "name": principal.merchant_name or "",
                "status": principal.merchant_status or "",
            }
            if principal.merchant_id
            else None
        ),
        preferences={"locale": principal.locale, "theme": principal.theme},
    )


@router.delete("/session", response_model=SessionResponse)
def destroy_session(
    request: Request,
    session: Session = Depends(get_session),
) -> SessionResponse:
    """登出：吊销会话行并清空签名 Cookie。"""

    session_id = read_session_id(request)
    if session_id:
        revoke_session(session, session_id)
        session.commit()
    clear_session(request)
    return SessionResponse()


@router.post("/registration-code", response_model=RegistrationCodeResponse)
def create_registration_code(
    payload: RegistrationCodeRequest,
    request: Request,
    session: Session = Depends(get_session),
    limiter: AttemptLimiter = Depends(get_attempt_limiter),
    mailer: Mailer = Depends(get_mailer),
) -> RegistrationCodeResponse:
    """签发注册验证码并发邮件。"""

    if read_session_id(request):
        raise AuthenticationConflict("当前已登录，请先退出当前账号")
    normalized_email = normalize_and_validate_email(payload.email)
    _admit_credential(request, limiter, normalized_email)
    issue = create_registration_challenge(session, email=normalized_email)
    try:
        mailer.send_verification_code(normalized_email, issue.code, purpose=REGISTRATION_PURPOSE)
    except MailerUnavailableError as exc:
        invalidate_registration_challenge(session, issue.challenge_id)
        raise AuthServiceUnavailable("验证码发送失败，请稍后再试") from exc
    return RegistrationCodeResponse(
        challenge_id=issue.challenge_id,
        retry_after_seconds=issue.resend_after_seconds,
    )


@router.post("/register", response_model=RegisterResponse)
def register(
    payload: RegisterRequest,
    request: Request,
    session: Session = Depends(get_session),
    limiter: AttemptLimiter = Depends(get_attempt_limiter),
) -> RegisterResponse:
    """消费注册验证码，创建普通账号 + 自有商家 + owner 成员关系。"""

    if read_session_id(request):
        raise AuthenticationConflict("当前已登录，请先退出当前账号")
    normalized_email = normalize_and_validate_email(payload.email)
    _admit_credential(request, limiter, normalized_email)
    result = register_account(
        session,
        email=normalized_email,
        challenge_id=payload.challenge_id,
        code=payload.code,
        password=payload.password,
        display_name=payload.display_name,
        merchant_name=payload.merchant_name,
    )
    bind_session_id(request, result.session_id)
    return RegisterResponse(user_id=result.user_id, merchant_id=result.merchant_id or "")


@router.post("/password-recovery/request", response_model=PasswordRecoveryChallengeResponse)
def request_password_recovery(
    payload: PasswordRecoveryRequest,
    request: Request,
    session: Session = Depends(get_session),
    limiter: AttemptLimiter = Depends(get_attempt_limiter),
    mailer: Mailer = Depends(get_mailer),
) -> PasswordRecoveryChallengeResponse:
    """签发找回密码验证码。

    账号存在与否返回同样的形状，避免通过响应枚举账号。
    """

    normalized_email = normalize_and_validate_email(payload.email)
    if not mailer.available():
        raise AuthServiceUnavailable("密码恢复服务暂时不可用，请稍后再试")
    _admit_credential(request, limiter, normalized_email)
    issue = create_password_recovery_challenge(session, email=normalized_email)
    if issue.should_send:
        try:
            mailer.send_verification_code(
                normalized_email,
                issue.code,
                purpose=PASSWORD_RECOVERY_PURPOSE,
            )
        except MailerUnavailableError as exc:
            raise AuthServiceUnavailable("密码恢复服务暂时不可用，请稍后再试") from exc
    return PasswordRecoveryChallengeResponse(
        challenge_id=issue.challenge_id,
        expires_in_seconds=issue.expires_in_seconds,
        resend_after_seconds=issue.resend_after_seconds,
    )


@router.post("/password-recovery/confirm", response_model=SessionResponse)
def confirm_password_recovery_route(
    payload: PasswordRecoveryConfirmRequest,
    request: Request,
    session: Session = Depends(get_session),
    limiter: AttemptLimiter = Depends(get_attempt_limiter),
) -> SessionResponse:
    """消费找回密码验证码、重置密码并吊销该账号全部会话。"""

    normalized_email = normalize_and_validate_email(payload.email)
    _admit_credential(request, limiter, normalized_email)
    confirm_password_recovery(
        session,
        email=normalized_email,
        challenge_id=payload.challenge_id,
        code=payload.code,
        new_password=payload.new_password,
    )
    clear_session(request)
    return SessionResponse()


__all__ = ["router"]
