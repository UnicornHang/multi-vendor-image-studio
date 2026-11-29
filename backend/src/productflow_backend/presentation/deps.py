from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from productflow_backend.application.identity.auth import (
    AuthServiceUnavailable,
    TooManyAttempts,
)
from productflow_backend.application.identity.ratelimit import (
    AttemptLimiter,
    RateLimiterUnavailableError,
)
from productflow_backend.application.identity.sessions import Principal, load_principal
from productflow_backend.config import get_runtime_settings
from productflow_backend.infrastructure.db.session import get_db_session, get_session_factory
from productflow_backend.presentation.session import read_session_id


def client_ip(request: Request) -> str:
    """取直连对端 IP 作为限流维度。

    刻意**不**信任 ``X-Forwarded-For``：没有可信代理白名单时，转发头可以被伪造，
    用来绕过每 IP 额度。
    """

    host = request.client.host if request.client else ""
    return host.strip() or "unknown"


def admit_credential(request: Request, limiter: AttemptLimiter, subject: str) -> None:
    """凭据交换前的限流准入。

    限流后端不可用时失败关闭（503）；已登录的读取路径不经过这里，因此仍然可用。
    """

    try:
        decision = limiter.allow(client_ip(request), subject)
    except RateLimiterUnavailableError as exc:
        raise AuthServiceUnavailable("认证限流服务暂时不可用，请稍后再试") from exc
    if not decision.allowed:
        raise TooManyAttempts(
            "尝试过于频繁，请稍后再试",
            retry_after_seconds=max(1, decision.retry_after_seconds),
        )


def get_session(session: Session = Depends(get_db_session)) -> Session:
    return session


def get_auth_session() -> Generator[Session, None, None]:
    """认证守卫专用的只读连接。

    认证检查是**旁路判断**：它不应该在业务请求的事务里留下未提交的事务，
    否则像设置导入那样显式 ``session.begin()`` 的接口会撞上
    「A transaction is already begun on this Session」。
    """

    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def _principal_or_none(request: Request, session: Session) -> Principal | None:
    """读取当前主体并立刻结束只读事务。

    事务在这里结束，连接不会一直占着快照；主体本身是普通数据对象，
    不受事务结束影响。
    """

    try:
        principal = load_principal(session, read_session_id(request))
    finally:
        session.rollback()
    return principal


def require_admin(request: Request, session: Session = Depends(get_auth_session)) -> None:
    """受保护路由的准入检查。

    ``admin_access_required`` 关闭时（体验站）保持开放；开启时必须有**有效**的
    会话行：未过期、未吊销、账号未停用。
    """

    if not get_runtime_settings().admin_access_required:
        return
    if _principal_or_none(request, session) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")


def require_principal(request: Request, session: Session = Depends(get_auth_session)) -> Principal:
    """账号级接口的准入检查：必须登录且会话有效。"""

    principal = _principal_or_none(request, session)
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    return principal


def require_deletion_enabled() -> None:
    if not get_runtime_settings().deletion_enabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="删除功能已关闭，请联系管理员")


__all__ = [
    "admit_credential",
    "client_ip",
    "get_auth_session",
    "get_session",
    "require_admin",
    "require_deletion_enabled",
    "require_principal",
]
