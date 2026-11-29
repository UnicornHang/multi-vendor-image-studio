"""账号认证用例：引导初始化、登录、注册、找回密码与改密。

密码与验证码都**只存哈希**：密码用 PBKDF2-HMAC-SHA256，验证码同样只存哈希，
明文只在生成后立刻交给邮件通道，绝不落库、绝不进日志。

会话行的签发与吊销在 :mod:`application.identity.sessions`；
本模块只负责「账号本身怎么被创建、验证与修改」。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from productflow_backend.application.identity.members import find_user_by_email
from productflow_backend.application.identity.scopes import CROSS_MERCHANT_DETAIL
from productflow_backend.application.identity.sessions import (
    issue_session,
    own_membership,
    revoke_user_sessions,
)
from productflow_backend.config import get_settings
from productflow_backend.domain.errors import BusinessError, NotFoundError
from productflow_backend.infrastructure.db.identity_models import (
    AccountStatus,
    MembershipStatus,
    Merchant,
    MerchantMember,
    MerchantRole,
    MerchantStatus,
    PasswordRecoveryChallenge,
    RegistrationChallenge,
    User,
    normalize_email,
)
from productflow_backend.infrastructure.db.models import utcnow

# ---------------------------------------------------------------------------
# 参数
# ---------------------------------------------------------------------------

MIN_PASSWORD_LENGTH = 8
# 前端（web/src/lib/accountValidation.ts）用同样的 72 字节上限，这里必须一致。
MAX_PASSWORD_BYTES = 72
MAX_EMAIL_LENGTH = 320
MAX_DISPLAY_NAME_LENGTH = 160
MAX_MERCHANT_NAME_LENGTH = 160

VERIFICATION_CODE_DIGITS = 6
VERIFICATION_CODE_UPPER_BOUND = 10 ** VERIFICATION_CODE_DIGITS

REGISTRATION_CHALLENGE_TTL = timedelta(minutes=10)
REGISTRATION_RESEND_INTERVAL = timedelta(seconds=60)
REGISTRATION_MAX_FAILED_ATTEMPTS = 5

PASSWORD_RECOVERY_CHALLENGE_TTL = timedelta(minutes=10)
PASSWORD_RECOVERY_RESEND_INTERVAL = timedelta(seconds=60)
PASSWORD_RECOVERY_MAX_FAILED_ATTEMPTS = 5

DEFAULT_LOCALE = "zh-CN"
DEFAULT_THEME = "system"
SUPPORTED_LOCALES = ("zh-CN", "en-US", "ja-JP", "vi-VN")
SUPPORTED_THEMES = ("light", "dark", "system")

# 密码哈希方案：PBKDF2-HMAC-SHA256。
#
# 选它而不是 bcrypt 的原因：**bcrypt / argon2 都不在 backend/pyproject.toml 的依赖里**，
# 任务明确要求不引入新依赖。PBKDF2 是标准库的 ``hashlib.pbkdf2_hmac``，
# 不需要任何第三方包就能拿到带盐、带迭代次数的口令派生。
# 迭代次数默认 600000（OWASP 对 PBKDF2-HMAC-SHA256 的推荐值），
# 可用环境变量 ``AUTH_PASSWORD_HASH_ITERATIONS`` 覆盖（测试用低轮次提速）。
PASSWORD_HASH_SCHEME = "pbkdf2_sha256"
DEFAULT_PASSWORD_HASH_ITERATIONS = 600_000
MAX_PASSWORD_HASH_ITERATIONS = 10_000_000
PASSWORD_HASH_ITERATIONS_ENV = "AUTH_PASSWORD_HASH_ITERATIONS"


# ---------------------------------------------------------------------------
# 错误
# ---------------------------------------------------------------------------


class AuthError(BusinessError):
    """身份接口的可公开失败。

    ``code`` 是可选的机器可读标记；``retry_after_seconds`` 用于 429 的 Retry-After。
    """

    status_code = 400
    code: str | None = None

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.retry_after_seconds = retry_after_seconds


class AuthenticationFailed(AuthError):
    """凭据不正确；文案必须能覆盖「账号不存在」与「密码错误」两种情况。"""

    status_code = 401


class AuthenticationConflict(AuthError):
    """状态冲突，例如重复引导初始化、实例尚未初始化。"""

    status_code = 409


class VerificationFailed(AuthError):
    """验证码错误。"""

    status_code = 400
    code = "invalid_verification_code"


class RecoveryCodeInvalid(AuthError):
    """找回密码验证码无效或已过期。"""

    status_code = 400
    code = "invalid_recovery_code"


class TooManyAttempts(AuthError):
    """触发限流。"""

    status_code = 429


class AuthServiceUnavailable(AuthError):
    """依赖服务（邮件、限流）不可用。"""

    status_code = 503


# ---------------------------------------------------------------------------
# 哈希
# ---------------------------------------------------------------------------


def _as_utc(value: datetime) -> datetime:
    """把数据库读出的时间统一成 UTC 感知时间。

    SQLite 不保存时区，读出来的是 naive datetime；直接和 aware 时间比较会抛
    ``TypeError``，所以比较前必须先归一。
    """

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _hash_iterations() -> int:
    raw = os.environ.get(PASSWORD_HASH_ITERATIONS_ENV, "").strip()
    if not raw:
        return DEFAULT_PASSWORD_HASH_ITERATIONS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_PASSWORD_HASH_ITERATIONS
    if value < 1:
        return DEFAULT_PASSWORD_HASH_ITERATIONS
    return min(value, MAX_PASSWORD_HASH_ITERATIONS)


def hash_secret(secret: str) -> str:
    """生成 ``pbkdf2_sha256$轮次$盐$摘要`` 形式的哈希串。"""

    salt = secrets.token_bytes(16)
    rounds = _hash_iterations()
    derived = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, rounds)
    return "$".join(
        (
            PASSWORD_HASH_SCHEME,
            str(rounds),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(derived).decode("ascii"),
        )
    )


def verify_secret(secret: str, encoded: str) -> bool:
    """校验明文与哈希串是否匹配；格式非法一律返回 ``False``。"""

    try:
        scheme, rounds_text, salt_text, digest_text = (encoded or "").split("$")
    except ValueError:
        return False
    if scheme != PASSWORD_HASH_SCHEME:
        return False
    try:
        rounds = int(rounds_text)
        salt = base64.b64decode(salt_text, validate=True)
        expected = base64.b64decode(digest_text, validate=True)
    except (ValueError, TypeError):
        return False
    if rounds < 1 or rounds > MAX_PASSWORD_HASH_ITERATIONS:
        return False
    derived = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(derived, expected)


_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    """给不存在的账号也跑一次口令派生，避免用响应耗时枚举账号。"""

    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_secret("productflow-dummy-password")
    return _DUMMY_HASH


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------


def normalize_and_validate_email(raw: str) -> str:
    """规范化并校验邮箱。"""

    email = normalize_email(raw)
    if not email:
        raise AuthError("邮箱不能为空")
    if len(email) > MAX_EMAIL_LENGTH:
        raise AuthError("邮箱过长")
    local, _, domain = email.partition("@")
    if not local or not domain or "." not in domain:
        raise AuthError("邮箱格式无效")
    return email


def validate_password(password: str) -> str:
    """校验密码强度；规则与前端保持一致（至少 8 个字符、不超过 72 字节）。"""

    if len(password or "") < MIN_PASSWORD_LENGTH:
        raise AuthError(f"密码至少 {MIN_PASSWORD_LENGTH} 个字符")
    if len((password or "").encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise AuthError("密码过长")
    return password


def validate_verification_code(code: str) -> str:
    """校验验证码格式（6 位数字）。"""

    candidate = (code or "").strip()
    if len(candidate) != VERIFICATION_CODE_DIGITS:
        raise AuthError("验证码格式无效")
    if not candidate.isascii() or not candidate.isdigit():
        raise AuthError("验证码格式无效")
    return candidate


def generate_verification_code() -> str:
    """生成 6 位数字验证码。"""

    return f"{secrets.randbelow(VERIFICATION_CODE_UPPER_BOUND):0{VERIFICATION_CODE_DIGITS}d}"


def _clean_required_text(value: str | None, *, field: str, max_length: int) -> str:
    text = (value or "").strip()
    if not text:
        raise AuthError(f"{field}不能为空")
    if len(text) > max_length:
        raise AuthError(f"{field}不能超过 {max_length} 个字符")
    return text


def _default_display_name(email: str) -> str:
    return email.split("@")[0][:MAX_DISPLAY_NAME_LENGTH] or email


def validate_locale(value: str) -> str:
    if value not in SUPPORTED_LOCALES:
        raise AuthError("语言偏好无效")
    return value


def validate_theme(value: str) -> str:
    if value not in SUPPORTED_THEMES:
        raise AuthError("主题偏好无效")
    return value


# ---------------------------------------------------------------------------
# 结果投影
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AuthenticationResult:
    """登录 / 注册 / 引导初始化之后拿到的身份信息。"""

    user_id: str
    session_id: str
    email: str
    display_name: str
    is_operator: bool
    merchant_id: str | None = None


@dataclass(frozen=True)
class VerificationIssue:
    """一次验证码签发。

    ``code`` 只在邮件通道需要时使用；``should_send=False`` 表示复用了旧验证码
    （仍在重发间隔内），此时不应再次发信。
    """

    challenge_id: str
    code: str
    expires_at: datetime
    expires_in_seconds: int
    resend_after_seconds: int
    should_send: bool = True


@dataclass(frozen=True)
class AccountProfileData:
    """账号页投影：账号 + 自有商家 + 偏好（永不包含密码）。"""

    user_id: str
    email: str
    display_name: str
    is_operator: bool
    locale: str
    theme: str
    merchant_id: str | None = None
    merchant_name: str | None = None
    merchant_status: str | None = None


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------


def count_users(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(User)) or 0)


def count_operators(session: Session) -> int:
    return int(
        session.scalar(select(func.count()).select_from(User).where(User.is_operator.is_(True))) or 0
    )


def operator_exists(session: Session) -> bool:
    """实例是否已经有部署管理员。"""

    return count_operators(session) > 0


# ---------------------------------------------------------------------------
# 用例
# ---------------------------------------------------------------------------


def bootstrap_operator(
    session: Session,
    *,
    admin_key: str,
    expected_admin_key: str,
    email: str,
    password: str,
    display_name: str | None = None,
    merchant_name: str,
) -> AuthenticationResult:
    """用管理员密钥创建部署管理员 + 开发商家。

    同一时刻只允许一个 operator 账号：已经存在 operator 时返回 409。
    """

    if not expected_admin_key or not hmac.compare_digest(
        (admin_key or "").encode("utf-8"),
        expected_admin_key.encode("utf-8"),
    ):
        raise AuthenticationFailed("管理员密钥不正确")

    normalized_email = normalize_and_validate_email(email)
    validate_password(password)
    merchant_title = _clean_required_text(
        merchant_name,
        field="商家名称",
        max_length=MAX_MERCHANT_NAME_LENGTH,
    )
    name = _clean_required_text(
        display_name,
        field="显示名",
        max_length=MAX_DISPLAY_NAME_LENGTH,
    ) if (display_name or "").strip() else _default_display_name(normalized_email)

    try:
        if operator_exists(session):
            raise AuthenticationConflict("实例已初始化，请使用密码登录")
        if find_user_by_email(session, normalized_email) is not None:
            raise AuthenticationConflict("该邮箱已被使用")

        merchant = Merchant(name=merchant_title, status=MerchantStatus.ACTIVE.value)
        session.add(merchant)
        session.flush()

        user = User(
            email=normalized_email,
            password_hash=hash_secret(password),
            display_name=name,
            is_operator=True,
            status=AccountStatus.ACTIVE.value,
            locale=DEFAULT_LOCALE,
            theme=DEFAULT_THEME,
        )
        session.add(user)
        session.flush()

        session.add(
            MerchantMember(
                merchant_id=merchant.id,
                user_id=user.id,
                role=MerchantRole.OWNER.value,
                status=MembershipStatus.ACTIVE.value,
                joined_at=utcnow(),
            )
        )
        auth_session = issue_session(session, user.id)
        session.commit()
    except Exception:
        session.rollback()
        raise

    return AuthenticationResult(
        user_id=user.id,
        session_id=auth_session.id,
        email=user.email,
        display_name=user.display_name,
        is_operator=True,
        merchant_id=merchant.id,
    )


def login(session: Session, *, email: str, password: str) -> AuthenticationResult:
    """邮箱 + 密码登录。

    账号不存在、账号停用、密码错误都返回**同一句** 401 文案，
    避免通过响应差异枚举已注册的邮箱。
    """

    normalized_email = normalize_email(email)
    user = find_user_by_email(session, normalized_email) if normalized_email else None
    if user is None:
        verify_secret(password or "", _dummy_hash())
        raise AuthenticationFailed("邮箱或密码不正确")
    if user.status != AccountStatus.ACTIVE.value:
        verify_secret(password or "", _dummy_hash())
        raise AuthenticationFailed("邮箱或密码不正确")
    if not verify_secret(password or "", user.password_hash):
        raise AuthenticationFailed("邮箱或密码不正确")

    try:
        auth_session = issue_session(session, user.id)
        session.commit()
    except Exception:
        session.rollback()
        raise

    return AuthenticationResult(
        user_id=user.id,
        session_id=auth_session.id,
        email=user.email,
        display_name=user.display_name,
        is_operator=bool(user.is_operator),
    )


def create_registration_challenge(session: Session, *, email: str) -> VerificationIssue:
    """签发注册验证码。

    重发间隔内重复请求返回 429；超过间隔则作废旧验证码并签发新的。
    """

    normalized_email = normalize_and_validate_email(email)
    now = utcnow()

    previous = session.scalars(
        select(RegistrationChallenge)
        .where(
            RegistrationChallenge.email == normalized_email,
            RegistrationChallenge.consumed_at.is_(None),
        )
        .order_by(RegistrationChallenge.created_at.desc(), RegistrationChallenge.id.desc())
    ).first()

    if previous is not None:
        resend_at = _as_utc(previous.resend_available_at)
        if resend_at > now:
            raise TooManyAttempts(
                "验证码发送过于频繁，请稍后再试",
                retry_after_seconds=max(1, int((resend_at - now).total_seconds())),
            )
        previous.consumed_at = now
        session.flush()

    code = generate_verification_code()
    challenge = RegistrationChallenge(
        email=normalized_email,
        code_hash=hash_secret(code),
        failed_attempts=0,
        resend_available_at=now + REGISTRATION_RESEND_INTERVAL,
        expires_at=now + REGISTRATION_CHALLENGE_TTL,
        consumed_at=None,
        created_at=now,
    )
    session.add(challenge)
    session.commit()
    return VerificationIssue(
        challenge_id=challenge.id,
        code=code,
        expires_at=_as_utc(challenge.expires_at),
        expires_in_seconds=int(REGISTRATION_CHALLENGE_TTL.total_seconds()),
        resend_after_seconds=int(REGISTRATION_RESEND_INTERVAL.total_seconds()),
    )


def invalidate_registration_challenge(session: Session, challenge_id: str) -> None:
    """邮件发送失败时作废验证码，保证「拿不到邮件就换不了密码」。"""

    resolved = (challenge_id or "").strip()
    if not resolved:
        return
    row = session.get(RegistrationChallenge, resolved)
    if row is None or row.consumed_at is not None:
        return
    row.consumed_at = utcnow()
    session.commit()


def register_account(
    session: Session,
    *,
    email: str,
    challenge_id: str,
    code: str,
    password: str,
    display_name: str | None = None,
    merchant_name: str,
) -> AuthenticationResult:
    """消费注册验证码，创建普通账号 + 自有商家 + owner 成员关系。"""

    normalized_email = normalize_and_validate_email(email)
    validate_password(password)
    candidate_code = validate_verification_code(code)
    merchant_title = _clean_required_text(
        merchant_name,
        field="商家名称",
        max_length=MAX_MERCHANT_NAME_LENGTH,
    )
    name = (
        _clean_required_text(display_name, field="显示名", max_length=MAX_DISPLAY_NAME_LENGTH)
        if (display_name or "").strip()
        else _default_display_name(normalized_email)
    )
    resolved_challenge_id = (challenge_id or "").strip()
    if not resolved_challenge_id:
        raise VerificationFailed("验证码已失效或已过期")

    try:
        if count_users(session) == 0:
            raise AuthenticationConflict("实例尚未初始化，请先完成引导初始化")

        challenge = session.get(RegistrationChallenge, resolved_challenge_id)
        now = utcnow()
        if (
            challenge is None
            or challenge.email != normalized_email
            or challenge.consumed_at is not None
            or _as_utc(challenge.expires_at) <= now
            or challenge.failed_attempts >= REGISTRATION_MAX_FAILED_ATTEMPTS
        ):
            raise VerificationFailed("验证码已失效或已过期")

        if not verify_secret(candidate_code, challenge.code_hash):
            challenge.failed_attempts += 1
            session.commit()
            raise VerificationFailed("验证码不正确")

        if find_user_by_email(session, normalized_email) is not None:
            raise AuthenticationConflict("该邮箱已注册")

        merchant = Merchant(name=merchant_title, status=MerchantStatus.ACTIVE.value)
        session.add(merchant)
        session.flush()

        user = User(
            email=normalized_email,
            password_hash=hash_secret(password),
            display_name=name,
            is_operator=False,
            status=AccountStatus.ACTIVE.value,
            locale=DEFAULT_LOCALE,
            theme=DEFAULT_THEME,
        )
        session.add(user)
        session.flush()

        session.add(
            MerchantMember(
                merchant_id=merchant.id,
                user_id=user.id,
                role=MerchantRole.OWNER.value,
                status=MembershipStatus.ACTIVE.value,
                joined_at=now,
            )
        )
        auth_session = issue_session(session, user.id)
        challenge.consumed_at = now
        session.commit()
    except Exception:
        session.rollback()
        raise

    return AuthenticationResult(
        user_id=user.id,
        session_id=auth_session.id,
        email=user.email,
        display_name=user.display_name,
        is_operator=False,
        merchant_id=merchant.id,
    )


def _synthetic_recovery_challenge_id(email: str) -> str:
    """给「账号不存在」的找回请求一个稳定的、不暴露邮箱的挑战 id。

    账号存在与不存在返回同样的形状，调用方无法据此枚举账号。
    """

    secret = get_settings().session_secret.encode("utf-8")
    digest = hmac.new(secret, email.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"


def create_password_recovery_challenge(session: Session, *, email: str) -> VerificationIssue:
    """签发找回密码验证码。

    账号不存在或已停用时返回**不落库**的同名形状响应，行为与真实账号一致。
    """

    normalized_email = normalize_and_validate_email(email)
    now = utcnow()
    user = find_user_by_email(session, normalized_email)
    challenge_id = _synthetic_recovery_challenge_id(normalized_email)

    if user is None or user.status != AccountStatus.ACTIVE.value:
        return VerificationIssue(
            challenge_id=challenge_id,
            code="",
            expires_at=now + PASSWORD_RECOVERY_CHALLENGE_TTL,
            expires_in_seconds=int(PASSWORD_RECOVERY_CHALLENGE_TTL.total_seconds()),
            resend_after_seconds=int(PASSWORD_RECOVERY_RESEND_INTERVAL.total_seconds()),
            should_send=False,
        )

    previous = session.scalars(
        select(PasswordRecoveryChallenge)
        .where(
            PasswordRecoveryChallenge.user_id == user.id,
            PasswordRecoveryChallenge.consumed_at.is_(None),
        )
        .order_by(PasswordRecoveryChallenge.created_at.desc(), PasswordRecoveryChallenge.id.desc())
    ).first()

    if previous is not None:
        resend_at = _as_utc(previous.created_at) + PASSWORD_RECOVERY_RESEND_INTERVAL
        if resend_at > now:
            raise TooManyAttempts(
                "验证码发送过于频繁，请稍后再试",
                retry_after_seconds=max(1, int((resend_at - now).total_seconds())),
            )

    code = generate_verification_code()
    code_hash = hash_secret(code)
    expires_at = now + PASSWORD_RECOVERY_CHALLENGE_TTL
    if previous is None:
        previous = PasswordRecoveryChallenge(
            user_id=user.id,
            code_hash=code_hash,
            failed_attempts=0,
            expires_at=expires_at,
            consumed_at=None,
            created_at=now,
        )
        session.add(previous)
    else:
        previous.code_hash = code_hash
        previous.failed_attempts = 0
        previous.expires_at = expires_at
        previous.consumed_at = None
        previous.created_at = now
    session.commit()
    session.refresh(previous)
    return VerificationIssue(
        challenge_id=previous.id,
        code=code,
        expires_at=_as_utc(previous.expires_at),
        expires_in_seconds=int(PASSWORD_RECOVERY_CHALLENGE_TTL.total_seconds()),
        resend_after_seconds=int(PASSWORD_RECOVERY_RESEND_INTERVAL.total_seconds()),
    )


def confirm_password_recovery(
    session: Session,
    *,
    email: str,
    challenge_id: str,
    code: str,
    new_password: str,
) -> None:
    """消费找回密码验证码并重置密码。

    消费验证码、作废旧验证码、吊销该账号全部会话在**同一个事务**内完成。
    """

    normalized_email = normalize_and_validate_email(email)
    validate_password(new_password)
    candidate_code = validate_verification_code(code)
    resolved_challenge_id = (challenge_id or "").strip()
    if not resolved_challenge_id:
        raise RecoveryCodeInvalid("验证码无效或已过期，请重新申请")

    try:
        challenge = session.get(PasswordRecoveryChallenge, resolved_challenge_id)
        now = utcnow()
        if challenge is None:
            raise RecoveryCodeInvalid("验证码无效或已过期，请重新申请")
        user = session.get(User, challenge.user_id)
        if (
            user is None
            or user.email != normalized_email
            or user.status != AccountStatus.ACTIVE.value
            or challenge.consumed_at is not None
            or _as_utc(challenge.expires_at) <= now
            or challenge.failed_attempts >= PASSWORD_RECOVERY_MAX_FAILED_ATTEMPTS
        ):
            raise RecoveryCodeInvalid("验证码无效或已过期，请重新申请")

        if not verify_secret(candidate_code, challenge.code_hash):
            challenge.failed_attempts += 1
            session.commit()
            raise RecoveryCodeInvalid("验证码无效或已过期，请重新申请")

        user.password_hash = hash_secret(new_password)
        user.updated_at = now
        _consume_recovery_challenges(session, user.id, now)
        revoke_user_sessions(session, user.id)
        session.commit()
    except Exception:
        session.rollback()
        raise


def _consume_recovery_challenges(session: Session, user_id: str, now: datetime) -> None:
    """作废某个账号名下所有未消费的找回验证码。"""

    rows = session.scalars(
        select(PasswordRecoveryChallenge).where(
            PasswordRecoveryChallenge.user_id == user_id,
            PasswordRecoveryChallenge.consumed_at.is_(None),
        )
    ).all()
    for row in rows:
        row.consumed_at = now
    session.flush()


def change_password(
    session: Session,
    *,
    user_id: str,
    current_password: str,
    new_password: str,
) -> None:
    """修改当前账号的密码。

    当前密码错误返回 401；成功后作废全部找回验证码并吊销该账号全部会话
    （包括当前会话），调用方需要清理浏览器 cookie。
    """

    validate_password(new_password)
    resolved_user_id = (user_id or "").strip()
    if not resolved_user_id:
        raise AuthenticationFailed("请先登录")

    try:
        user = session.get(User, resolved_user_id)
        now = utcnow()
        if user is None or user.status != AccountStatus.ACTIVE.value:
            raise AuthenticationFailed("请先登录")
        if not verify_secret(current_password or "", user.password_hash):
            raise AuthenticationFailed("当前密码不正确")
        user.password_hash = hash_secret(new_password)
        user.updated_at = now
        _consume_recovery_challenges(session, user.id, now)
        revoke_user_sessions(session, user.id)
        session.commit()
    except Exception:
        session.rollback()
        raise


# ---------------------------------------------------------------------------
# 账号资料与偏好
# ---------------------------------------------------------------------------


def load_account_profile(session: Session, user_id: str) -> AccountProfileData:
    """读取账号资料、自有商家与偏好。"""

    resolved_user_id = (user_id or "").strip()
    user = session.get(User, resolved_user_id) if resolved_user_id else None
    if user is None or user.status != AccountStatus.ACTIVE.value:
        raise AuthenticationFailed("请先登录")
    membership = own_membership(session, user.id)
    merchant = session.get(Merchant, membership.merchant_id) if membership is not None else None
    return AccountProfileData(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        is_operator=bool(user.is_operator),
        locale=user.locale,
        theme=user.theme,
        merchant_id=merchant.id if merchant is not None else None,
        merchant_name=merchant.name if merchant is not None else None,
        merchant_status=merchant.status if merchant is not None else None,
    )


def update_display_name(session: Session, *, user_id: str, display_name: str) -> AccountProfileData:
    """修改当前账号的显示名。"""

    name = _clean_required_text(display_name, field="显示名", max_length=MAX_DISPLAY_NAME_LENGTH)
    resolved_user_id = (user_id or "").strip()
    try:
        user = session.get(User, resolved_user_id)
        if user is None or user.status != AccountStatus.ACTIVE.value:
            raise AuthenticationFailed("请先登录")
        user.display_name = name
        session.commit()
    except Exception:
        session.rollback()
        raise
    return load_account_profile(session, resolved_user_id)


def update_preferences(
    session: Session,
    *,
    user_id: str,
    locale: str | None = None,
    theme: str | None = None,
) -> AccountProfileData:
    """更新当前账号的界面偏好（只更新传入的字段）。"""

    if locale is None and theme is None:
        raise AuthError("至少提供一个账户偏好")
    if locale is not None:
        locale = validate_locale(locale)
    if theme is not None:
        theme = validate_theme(theme)

    resolved_user_id = (user_id or "").strip()
    try:
        user = session.get(User, resolved_user_id)
        if user is None or user.status != AccountStatus.ACTIVE.value:
            raise AuthenticationFailed("请先登录")
        if locale is not None:
            user.locale = locale
        if theme is not None:
            user.theme = theme
        session.commit()
    except Exception:
        session.rollback()
        raise
    return load_account_profile(session, resolved_user_id)


def update_own_merchant_name(session: Session, *, user_id: str, name: str) -> AccountProfileData:
    """重命名当前账号的自有商家。

    账号不属于任何商家时按「跨商家访问」处理：统一 404。
    """

    title = _clean_required_text(name, field="商家名称", max_length=MAX_MERCHANT_NAME_LENGTH)
    resolved_user_id = (user_id or "").strip()

    try:
        user = session.get(User, resolved_user_id)
        if user is None or user.status != AccountStatus.ACTIVE.value:
            raise AuthenticationFailed("请先登录")
        membership = own_membership(session, user.id)
        if membership is None:
            raise NotFoundError(CROSS_MERCHANT_DETAIL)
        merchant = session.get(Merchant, membership.merchant_id)
        if merchant is None:
            raise NotFoundError(CROSS_MERCHANT_DETAIL)
        merchant.name = title
        session.commit()
    except Exception:
        session.rollback()
        raise
    return load_account_profile(session, resolved_user_id)


__all__ = [
    "AccountProfileData",
    "AuthenticationConflict",
    "AuthenticationFailed",
    "AuthenticationResult",
    "AuthError",
    "AuthServiceUnavailable",
    "DEFAULT_LOCALE",
    "DEFAULT_THEME",
    "MAX_PASSWORD_BYTES",
    "MIN_PASSWORD_LENGTH",
    "PASSWORD_HASH_SCHEME",
    "RecoveryCodeInvalid",
    "SUPPORTED_LOCALES",
    "SUPPORTED_THEMES",
    "TooManyAttempts",
    "VerificationFailed",
    "VerificationIssue",
    "change_password",
    "confirm_password_recovery",
    "count_users",
    "create_password_recovery_challenge",
    "create_registration_challenge",
    "hash_secret",
    "invalidate_registration_challenge",
    "load_account_profile",
    "login",
    "normalize_and_validate_email",
    "operator_exists",
    "register_account",
    "update_display_name",
    "update_own_merchant_name",
    "update_preferences",
    "validate_password",
    "validate_verification_code",
    "verify_secret",
]
