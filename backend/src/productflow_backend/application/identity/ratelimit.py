"""认证限流：Redis 原子固定窗口。

凭据交换（登录、引导初始化、注册、找回密码、改密）在做口令派生**之前**
先过一次限流：

- 每个 IP 每 15 分钟最多 100 次；
- 每个 (IP, 账号) 每 15 分钟最多 10 次。

两个计数器在**一次 Lua 调用**里一起判断，避免并发下的「检查后使用」竞态。

Redis 不可用时**失败关闭**：凭据交换返回 503。已经登录的读取路径不走限流，
因此仍然可用。

键的命名空间从环境变量 ``AUTH_RATE_LIMIT_NAMESPACE`` 读取，
默认 ``productflow:auth:attempt``。
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Protocol

from productflow_backend.config import get_settings

NAMESPACE_ENV = "AUTH_RATE_LIMIT_NAMESPACE"
DEFAULT_NAMESPACE = "productflow:auth:attempt"

DEFAULT_WINDOW_SECONDS = 15 * 60
DEFAULT_IP_MAX = 100
DEFAULT_SUBJECT_MAX = 10


class RateLimiterUnavailableError(RuntimeError):
    """限流后端不可用；凭据交换必须失败关闭。"""


@dataclass(frozen=True)
class AttemptDecision:
    """一次限流判定。"""

    allowed: bool
    retry_after_seconds: int = 0


class AttemptLimiter(Protocol):
    """凭据交换的限流器。"""

    def allow(self, ip: str, subject: str) -> AttemptDecision:
        """消费一次额度；超出额度时返回 ``allowed=False``。"""


def _digest(value: str) -> str:
    """键名里只放摘要，避免邮箱或 IP 明文进 Redis key。"""

    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# 两个计数器在同一个 Lua 脚本里判断：IP 超额直接拒绝，账号维度再判一次。
_ATTEMPT_SCRIPT = """
local ip_count = redis.call('INCR', KEYS[1])
if ip_count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
if ip_count > tonumber(ARGV[2]) then
  local ip_ttl = redis.call('TTL', KEYS[1])
  if ip_ttl < 1 then ip_ttl = 1 end
  return {0, ip_ttl}
end
local subject_count = redis.call('INCR', KEYS[2])
if subject_count == 1 then redis.call('EXPIRE', KEYS[2], ARGV[1]) end
local retry_after = 0
if subject_count > tonumber(ARGV[3]) then
  local ip_ttl = redis.call('TTL', KEYS[1])
  local subject_ttl = redis.call('TTL', KEYS[2])
  retry_after = ip_ttl
  if subject_ttl > retry_after then retry_after = subject_ttl end
  if retry_after < 1 then retry_after = 1 end
  return {0, retry_after}
end
return {1, retry_after}
"""


class RedisAttemptLimiter:
    """Redis 固定窗口限流器。"""

    def __init__(
        self,
        client: Any,
        *,
        namespace: str = DEFAULT_NAMESPACE,
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
        ip_max: int = DEFAULT_IP_MAX,
        subject_max: int = DEFAULT_SUBJECT_MAX,
        now: Any = None,
    ) -> None:
        self._client = client
        self._namespace = namespace or DEFAULT_NAMESPACE
        self._window_seconds = max(1, int(window_seconds))
        self._ip_max = max(1, int(ip_max))
        self._subject_max = max(1, int(subject_max))
        self._now = now or time.time

    def allow(self, ip: str, subject: str) -> AttemptDecision:
        now = int(self._now())
        bucket = now // self._window_seconds
        remaining = self._window_seconds - (now % self._window_seconds)
        keys = (
            f"{self._namespace}:ip:{_digest(ip)}:{bucket}",
            f"{self._namespace}:subject:{_digest(f'{ip}\\x00{subject}')}:{bucket}",
        )
        try:
            result = self._client.eval(
                _ATTEMPT_SCRIPT,
                2,
                *keys,
                remaining,
                self._ip_max,
                self._subject_max,
            )
        except Exception as exc:  # noqa: BLE001 —— Redis 故障一律失败关闭
            raise RateLimiterUnavailableError("限流后端不可用") from exc

        if not isinstance(result, (list, tuple)) or len(result) != 2:
            raise RateLimiterUnavailableError("限流后端返回了无法解析的结果")
        allowed = _to_int(result[0])
        retry_after = _to_int(result[1])
        if allowed is None or retry_after is None:
            raise RateLimiterUnavailableError("限流后端返回了无法解析的结果")
        return AttemptDecision(allowed=allowed == 1, retry_after_seconds=max(0, retry_after))


def _to_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, bytes):
        try:
            return int(value.decode("ascii"))
        except (UnicodeDecodeError, ValueError):
            return None
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


class InMemoryAttemptLimiter:
    """进程内限流器：测试与单进程部署使用。"""

    def __init__(
        self,
        *,
        window_seconds: int = DEFAULT_WINDOW_SECONDS,
        ip_max: int = DEFAULT_IP_MAX,
        subject_max: int = DEFAULT_SUBJECT_MAX,
        now: Any = None,
    ) -> None:
        self._window_seconds = max(1, int(window_seconds))
        self._ip_max = max(1, int(ip_max))
        self._subject_max = max(1, int(subject_max))
        self._now = now or time.time
        self._counters: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allow(self, ip: str, subject: str) -> AttemptDecision:
        now = float(self._now())
        with self._lock:
            for key, limit in (
                (f"ip:{ip}", self._ip_max),
                (f"subject:{ip}\x00{subject}", self._subject_max),
            ):
                hits = [
                    stamp
                    for stamp in self._counters.get(key, [])
                    if now - stamp < self._window_seconds
                ]
                hits.append(now)
                self._counters[key] = hits
                if len(hits) > limit:
                    retry_after = max(1, int(self._window_seconds - (now - hits[0])))
                    return AttemptDecision(allowed=False, retry_after_seconds=retry_after)
        return AttemptDecision(allowed=True, retry_after_seconds=0)


@lru_cache(maxsize=8)
def _build_redis_limiter(redis_url: str, namespace: str) -> RedisAttemptLimiter:
    try:
        import redis
    except ImportError as exc:  # pragma: no cover —— 依赖缺失属于部署问题
        raise RateLimiterUnavailableError("限流后端不可用") from exc
    client = redis.Redis.from_url(
        redis_url,
        socket_connect_timeout=2,
        socket_timeout=2,
        health_check_interval=30,
    )
    return RedisAttemptLimiter(client, namespace=namespace)


def limiter_namespace() -> str:
    """限流键命名空间（来自环境变量）。"""

    return os.environ.get(NAMESPACE_ENV, "").strip() or DEFAULT_NAMESPACE


def get_attempt_limiter() -> AttemptLimiter:
    """FastAPI 依赖：返回当前进程使用的限流器。

    Redis 客户端本身惰性连接；真正不可用时 :meth:`allow` 会抛
    :class:`RateLimiterUnavailableError`，由路由层转成 503。
    """

    return _build_redis_limiter(get_settings().redis_url, limiter_namespace())


__all__ = [
    "DEFAULT_IP_MAX",
    "DEFAULT_NAMESPACE",
    "DEFAULT_SUBJECT_MAX",
    "DEFAULT_WINDOW_SECONDS",
    "NAMESPACE_ENV",
    "AttemptDecision",
    "AttemptLimiter",
    "InMemoryAttemptLimiter",
    "RateLimiterUnavailableError",
    "RedisAttemptLimiter",
    "get_attempt_limiter",
    "limiter_namespace",
]
