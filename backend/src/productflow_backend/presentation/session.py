from __future__ import annotations

import threading

from itsdangerous import TimestampSigner
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request

SESSION_TIMESTAMP_ROLLBACK_TOLERANCE_SECONDS = 5

# Cookie 载荷里的键：只保存会话 id，不保存账号身份。
# 身份与有效期一律以 ``auth_sessions`` 行为准，行被吊销后 cookie 立刻失效。
SESSION_ID_KEY = "session_id"


class MonotonicTimestampSigner(TimestampSigner):
    """Keep session timestamp validation stable if wall-clock time briefly moves backward."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._timestamp_lock = threading.Lock()
        self._last_timestamp = 0

    def get_timestamp(self) -> int:
        current_timestamp = super().get_timestamp()
        with self._timestamp_lock:
            if self._last_timestamp <= current_timestamp:
                self._last_timestamp = current_timestamp
            elif self._last_timestamp - current_timestamp > SESSION_TIMESTAMP_ROLLBACK_TOLERANCE_SECONDS:
                self._last_timestamp = current_timestamp
            return self._last_timestamp


class ClockStableSessionMiddleware(SessionMiddleware):
    """Starlette session middleware with process-local monotonic timestamp signing."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.signer = MonotonicTimestampSigner(self.signer.secret_key)


def read_session_id(request: Request) -> str | None:
    """从签名 Cookie 里读出会话 id；没有或格式非法返回 ``None``。"""

    value = request.session.get(SESSION_ID_KEY)
    if not isinstance(value, str):
        return None
    resolved = value.strip()
    return resolved or None


def bind_session_id(request: Request, session_id: str) -> None:
    """把会话 id 写进签名 Cookie，并清空旧载荷。

    清空是有意为之：``settings_unlocked`` 这类应用状态属于「上一次解锁」，
    重新完成一次凭据交换就应该重新要求解锁，不能顺手继承。
    """

    request.session.clear()
    request.session[SESSION_ID_KEY] = session_id


def clear_session(request: Request) -> None:
    """清空签名 Cookie 载荷（登出）。"""

    request.session.clear()


__all__ = [
    "SESSION_ID_KEY",
    "SESSION_TIMESTAMP_ROLLBACK_TOLERANCE_SECONDS",
    "ClockStableSessionMiddleware",
    "MonotonicTimestampSigner",
    "bind_session_id",
    "clear_session",
    "read_session_id",
]
