"""会话行：签发、校验与吊销。

Cookie 里只有**会话 id**；``auth_sessions`` 行才是权威状态。这样：

- 吊销立即生效（不需要等 cookie 过期）；
- 账号被停用时旧会话立刻失效；
- cookie 被复制也无法延长会话有效期。

本模块只回答「当前请求是谁」，不负责密码与验证码；
那些在 :mod:`application.identity.auth`。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.identity.scopes import ROLE_RANK
from productflow_backend.domain.errors import BusinessError, NotFoundError
from productflow_backend.infrastructure.db.identity_models import (
    AccountStatus,
    AuthSession,
    MembershipStatus,
    Merchant,
    MerchantMember,
    MerchantRole,
    User,
)
from productflow_backend.infrastructure.db.models import utcnow

# 会话有效期：与上游 Go 实现一致（14 天）。
SESSION_TTL = timedelta(days=14)

ACCOUNT_SESSION_DEFAULT_LIMIT = 20
ACCOUNT_SESSION_MAX_LIMIT = 100

# 跨账号/跨商家访问统一 404，防枚举：与「资源不存在」使用完全一致的文案。
CROSS_SCOPE_DETAIL = "资源不存在"


class InvalidSessionCursor(BusinessError):
    """会话列表游标非法。"""

    status_code = 400


def _as_utc(value: datetime) -> datetime:
    """把数据库读出的时间统一成 UTC 感知时间。

    SQLite 不保存时区，读出来的是 naive datetime；直接和 aware 时间比较会抛
    ``TypeError``，所以比较前必须先归一。
    """

    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True)
class Principal:
    """已认证请求的主体。

    ``merchant_*`` 是账号的「自有商家」投影；Operator 没有自有商家时为 ``None``。
    """

    user_id: str
    session_id: str
    email: str
    display_name: str
    is_operator: bool
    locale: str
    theme: str
    merchant_id: str | None = None
    merchant_name: str | None = None
    merchant_status: str | None = None


@dataclass(frozen=True)
class AccountSessionView:
    """账号会话列表项：只暴露不透明 id 与时间戳。"""

    id: str
    created_at: datetime
    expires_at: datetime
    current: bool


@dataclass(frozen=True)
class AccountSessionPage:
    """账号会话列表页（keyset 分页）。"""

    items: list[AccountSessionView]
    next_cursor: str | None


def issue_session(session: Session, user_id: str, *, ttl: timedelta = SESSION_TTL) -> AuthSession:
    """签发一条会话行。调用方负责提交事务。"""

    now = utcnow()
    row = AuthSession(user_id=user_id, expires_at=now + ttl, created_at=now)
    session.add(row)
    session.flush()
    return row


def revoke_session(session: Session, session_id: str) -> bool:
    """吊销单条会话；已吊销或不存在返回 ``False``。"""

    resolved = (session_id or "").strip()
    if not resolved:
        return False
    row = session.get(AuthSession, resolved)
    if row is None or row.revoked_at is not None:
        return False
    row.revoked_at = utcnow()
    session.flush()
    return True


def revoke_user_sessions(session: Session, user_id: str) -> int:
    """吊销某个账号的全部未吊销会话，返回受影响的行数。"""

    resolved = (user_id or "").strip()
    if not resolved:
        return 0
    rows = session.scalars(
        select(AuthSession).where(
            AuthSession.user_id == resolved,
            AuthSession.revoked_at.is_(None),
        )
    ).all()
    now = utcnow()
    for row in rows:
        row.revoked_at = now
    session.flush()
    return len(rows)


def own_membership(session: Session, user_id: str) -> MerchantMember | None:
    """取账号的「自有商家」成员关系。

    一个账号可能出现在多个商家里（成员管理场景），这里按角色等级取最高的一条：
    owner > admin > operator > viewer；同级按 merchant_id 排序保证稳定。
    没有有效成员关系时返回 ``None``。
    """

    resolved = (user_id or "").strip()
    if not resolved:
        return None
    rows = session.scalars(
        select(MerchantMember).where(
            MerchantMember.user_id == resolved,
            MerchantMember.status == MembershipStatus.ACTIVE.value,
        )
    ).all()
    if not rows:
        return None
    ranked = sorted(
        rows,
        key=lambda row: (-ROLE_RANK.get(MerchantRole(row.role), -1), row.merchant_id),
    )
    return ranked[0]


def load_principal(session: Session, session_id: str | None) -> Principal | None:
    """按会话 id 装载主体；会话无效时返回 ``None``。

    判定条件：会话存在、未吊销、未过期、账号未停用。
    """

    resolved = (session_id or "").strip()
    if not resolved:
        return None
    row = session.get(AuthSession, resolved)
    if row is None or row.revoked_at is not None:
        return None
    if _as_utc(row.expires_at) <= utcnow():
        return None
    user = session.get(User, row.user_id)
    if user is None or user.status != AccountStatus.ACTIVE.value:
        return None
    membership = own_membership(session, user.id)
    merchant: Merchant | None = None
    if membership is not None:
        merchant = session.get(Merchant, membership.merchant_id)
    return Principal(
        user_id=user.id,
        session_id=row.id,
        email=user.email,
        display_name=user.display_name,
        is_operator=bool(user.is_operator),
        locale=user.locale,
        theme=user.theme,
        merchant_id=merchant.id if merchant is not None else None,
        merchant_name=merchant.name if merchant is not None else None,
        merchant_status=merchant.status if merchant is not None else None,
    )


def _encode_cursor(created_at: datetime, session_id: str) -> str:
    raw = f"{_as_utc(created_at).isoformat()}|{session_id}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(raw: str) -> tuple[datetime, str] | None:
    text = (raw or "").strip()
    if not text:
        return None
    padding = "=" * (-len(text) % 4)
    try:
        decoded = base64.urlsafe_b64decode(text + padding).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None
    created_at, _, session_id = decoded.partition("|")
    if not session_id:
        return None
    try:
        return datetime.fromisoformat(created_at), session_id
    except ValueError:
        return None


def list_account_sessions(
    session: Session,
    *,
    user_id: str,
    current_session_id: str | None = None,
    after: str | None = None,
    limit: int = ACCOUNT_SESSION_DEFAULT_LIMIT,
) -> AccountSessionPage:
    """列出账号自己的未吊销、未过期会话。

    按 ``(created_at, id)`` 倒序做 keyset 分页；``after`` 是上一页返回的游标。
    """

    resolved_user_id = (user_id or "").strip()
    if not resolved_user_id:
        raise NotFoundError(CROSS_SCOPE_DETAIL)
    bounded_limit = max(1, min(int(limit or ACCOUNT_SESSION_DEFAULT_LIMIT), ACCOUNT_SESSION_MAX_LIMIT))
    cursor = _decode_cursor(after or "")
    if after and cursor is None:
        raise InvalidSessionCursor("会话列表游标无效")

    query = select(AuthSession).where(
        AuthSession.user_id == resolved_user_id,
        AuthSession.revoked_at.is_(None),
        AuthSession.expires_at > utcnow(),
    )
    if cursor is not None:
        cursor_at, cursor_id = cursor
        query = query.where(
            (AuthSession.created_at < cursor_at)
            | ((AuthSession.created_at == cursor_at) & (AuthSession.id < cursor_id))
        )
    rows = session.scalars(
        query.order_by(AuthSession.created_at.desc(), AuthSession.id.desc()).limit(bounded_limit + 1)
    ).all()

    has_more = len(rows) > bounded_limit
    visible = rows[:bounded_limit]
    items = [
        AccountSessionView(
            id=row.id,
            created_at=_as_utc(row.created_at),
            expires_at=_as_utc(row.expires_at),
            current=row.id == (current_session_id or "").strip(),
        )
        for row in visible
    ]
    next_cursor = None
    if has_more and visible:
        next_cursor = _encode_cursor(visible[-1].created_at, visible[-1].id)
    return AccountSessionPage(items=items, next_cursor=next_cursor)


def revoke_own_session(session: Session, *, user_id: str, session_id: str) -> bool:
    """吊销属于该账号的会话。

    会话不存在或属于别的账号时统一 404，避免通过响应差异枚举他人会话 id。
    """

    resolved_user_id = (user_id or "").strip()
    resolved_session_id = (session_id or "").strip()
    if not resolved_user_id or not resolved_session_id:
        raise NotFoundError(CROSS_SCOPE_DETAIL)
    row = session.get(AuthSession, resolved_session_id)
    if row is None or row.user_id != resolved_user_id:
        raise NotFoundError(CROSS_SCOPE_DETAIL)
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        session.flush()
    return True


__all__ = [
    "ACCOUNT_SESSION_DEFAULT_LIMIT",
    "ACCOUNT_SESSION_MAX_LIMIT",
    "CROSS_SCOPE_DETAIL",
    "SESSION_TTL",
    "AccountSessionPage",
    "AccountSessionView",
    "InvalidSessionCursor",
    "Principal",
    "issue_session",
    "list_account_sessions",
    "load_principal",
    "own_membership",
    "revoke_own_session",
    "revoke_session",
    "revoke_user_sessions",
]
