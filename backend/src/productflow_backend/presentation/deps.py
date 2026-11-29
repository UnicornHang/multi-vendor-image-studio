from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from productflow_backend.application.identity.sessions import Principal, load_principal
from productflow_backend.config import get_runtime_settings
from productflow_backend.infrastructure.db.session import get_db_session
from productflow_backend.presentation.session import read_session_id


def get_session(session: Session = Depends(get_db_session)) -> Session:
    return session


def require_admin(request: Request, session: Session = Depends(get_session)) -> None:
    """受保护路由的准入检查。

    ``admin_access_required`` 关闭时（体验站）保持开放；开启时必须有**有效**的
    会话行：未过期、未吊销、账号未停用。
    """

    if not get_runtime_settings().admin_access_required:
        return
    if load_principal(session, read_session_id(request)) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")


def require_principal(request: Request, session: Session = Depends(get_session)) -> Principal:
    """账号级接口的准入检查：必须登录且会话有效。"""

    principal = load_principal(session, read_session_id(request))
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    return principal


def require_deletion_enabled() -> None:
    if not get_runtime_settings().deletion_enabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="删除功能已关闭，请联系管理员")


__all__ = [
    "get_session",
    "require_admin",
    "require_deletion_enabled",
    "require_principal",
]
