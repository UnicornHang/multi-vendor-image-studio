"""开放 API 的用量统计与额度接缝。

## 用量口径

P5 的额度台账（``merchant_quota_events`` 等五张表）尚未落地，本期的用量台账
落在 ``app_settings`` 表里，一行一天：

```
key   = openapi.usage:{merchant_id}:{YYYY-MM-DD}
value = {"requests": 3, "images": 5, "errors": 1, "latency_sum_ms": 1234,
         "by_model": {...}, "by_provider": {...}, "by_error_type": {...}}
```

口径与边界（务必与报表口径一致）：

- **只统计经由 ``/v1`` 发起的请求**。工作台 / 图片会话的生图不经过开放 API，
  因此不在这个口径里；两个口径不可相加。
- **按商家隔离**：行键里带 ``merchant_id``，查询时按同一前缀过滤，
  跨商家不可见。
- **图片数按成功产出的图片计**，失败请求只计入 ``errors``。
- 台账是「尽力而为」的计量，不是计费依据；P5 落地后迁移到
  ``merchant_quota_events``（见下方 TODO）。

## 额度接缝

``read_merchant_quota`` 是额度扣减的唯一入口：

- P5 的 ``merchant_quota_accounts`` 表不存在时返回 ``None`` —— **不扣减、不拦截**；
- 表存在时读取额度并校验，不足则抛 429 ``insufficient_quota``。
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from productflow_backend.application.openapi import quota_exceeded
from productflow_backend.infrastructure.db.models import AppSetting

logger = logging.getLogger(__name__)

#: 用量台账的行键前缀（后面跟商家 id 与日期）。
USAGE_KEY_PREFIX = "openapi.usage"

#: 台账保留的天数（与归档 JS 版的 ``MAX_DAYS`` 一致）。
USAGE_MAX_DAYS = 90

#: P5 额度账户表名；表不存在时开放 API 不做额度拦截。
QUOTA_ACCOUNT_TABLE = "merchant_quota_accounts"

#: 同一进程内的读改写串行锁：避免并发请求把彼此的计数覆盖掉。
_LEDGER_LOCK = threading.Lock()


@dataclass
class UsageBucket:
    """一个维度的累计值。"""

    requests: int = 0
    images: int = 0
    errors: int = 0
    latency_sum_ms: int = 0
    by_model: dict[str, dict[str, int]] = field(default_factory=dict)
    by_provider: dict[str, dict[str, int]] = field(default_factory=dict)
    by_error_type: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "images": self.images,
            "errors": self.errors,
            "latency_sum_ms": self.latency_sum_ms,
            "by_model": self.by_model,
            "by_provider": self.by_provider,
            "by_error_type": self.by_error_type,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> UsageBucket:
        return cls(
            requests=int(payload.get("requests") or 0),
            images=int(payload.get("images") or 0),
            errors=int(payload.get("errors") or 0),
            latency_sum_ms=int(payload.get("latency_sum_ms") or 0),
            by_model={
                str(key): {str(inner): int(value) for inner, value in (value or {}).items()}
                for key, value in (payload.get("by_model") or {}).items()
            },
            by_provider={
                str(key): {str(inner): int(value) for inner, value in (value or {}).items()}
                for key, value in (payload.get("by_provider") or {}).items()
            },
            by_error_type={str(key): int(value) for key, value in (payload.get("by_error_type") or {}).items()},
        )


@dataclass(frozen=True)
class QuotaSnapshot:
    """商家额度快照。"""

    limit: int
    used: int

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


def _usage_key(merchant_id: str, day: str) -> str:
    return f"{USAGE_KEY_PREFIX}:{merchant_id}:{day}"


def _merchant_of_key(key: str) -> str:
    """从台账行键里取出商家段。"""

    parts = str(key or "").split(":")
    if len(parts) < 3:
        return ""
    return parts[1]


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _prune_old_days(session: Session, merchant_id: str, current_day: str) -> None:
    """删除该商家超出保留期的历史日行。

    保留期与归档 JS 版的 ``MAX_DAYS`` 一致（``USAGE_MAX_DAYS``）。按行键的日期段判断，
    并二次校验商家段：``LIKE`` 里的通配符不该让别的商家的行被算进来。
    """

    cutoff = (datetime.now(UTC) - timedelta(days=USAGE_MAX_DAYS)).strftime("%Y-%m-%d")
    pattern = f"{USAGE_KEY_PREFIX}:{merchant_id}:%"
    for row in session.scalars(select(AppSetting).where(AppSetting.key.like(pattern))).all():
        if _merchant_of_key(row.key) != merchant_id:
            continue
        day = str(row.key).rsplit(":", 1)[-1]
        if len(day) != 10 or day == current_day or day >= cutoff:
            continue
        session.delete(row)


def record_usage(
    session: Session,
    merchant_id: str,
    *,
    model: str,
    provider: str,
    images: int = 0,
    ok: bool = True,
    latency_ms: int = 0,
    error_type: str | None = None,
) -> None:
    """记一次 ``/v1`` 生图请求的用量。

    台账写入是**尽力而为**的：写失败只记日志，不影响主流程（与归档 JS 版的
    ``recordUsage`` 语义一致）。
    """

    resolved_merchant_id = str(merchant_id or "").strip()
    if not resolved_merchant_id:
        return
    day = _today()
    key = _usage_key(resolved_merchant_id, day)
    model_key = str(model or "unknown")
    provider_key = str(provider or "unknown")

    with _LEDGER_LOCK:
        try:
            record = session.get(AppSetting, key)
            bucket = UsageBucket.from_dict(_load_payload(record))
            bucket.requests += 1
            bucket.latency_sum_ms += int(latency_ms or 0)
            if ok:
                bucket.images += int(images or 0)
            else:
                bucket.errors += 1
                bucket.by_error_type[str(error_type or "unknown")] = (
                    bucket.by_error_type.get(str(error_type or "unknown"), 0) + 1
                )
            _bump(bucket.by_model, model_key, ok=ok, images=int(images or 0), latency_ms=int(latency_ms or 0))
            _bump(
                bucket.by_provider,
                provider_key,
                ok=ok,
                images=int(images or 0),
                latency_ms=int(latency_ms or 0),
            )

            if record is None:
                record = AppSetting(key=key, value=json.dumps(bucket.to_dict(), ensure_ascii=False))
                session.add(record)
            else:
                record.value = json.dumps(bucket.to_dict(), ensure_ascii=False)
            _prune_old_days(session, resolved_merchant_id, day)
            session.commit()
        except SQLAlchemyError as exc:
            session.rollback()
            logger.warning("开放 API 用量台账写入失败: error_class=%s", type(exc).__name__)


def _bump(
    target: dict[str, dict[str, int]],
    key: str,
    *,
    ok: bool,
    images: int,
    latency_ms: int,
) -> None:
    entry = target.setdefault(key, {"requests": 0, "images": 0, "errors": 0, "latency_sum_ms": 0})
    entry["requests"] += 1
    entry["latency_sum_ms"] += latency_ms
    if ok:
        entry["images"] += images
    else:
        entry["errors"] += 1


def _load_payload(record: AppSetting | None) -> dict[str, Any]:
    if record is None:
        return {}
    try:
        payload = json.loads(record.value or "{}")
    except (TypeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def usage_summary(session: Session, merchant_id: str) -> dict[str, Any]:
    """按商家聚合的用量统计（形状对齐归档 JS 版的 ``getUsage``）。"""

    resolved_merchant_id = str(merchant_id or "").strip()
    pattern = f"{USAGE_KEY_PREFIX}:{resolved_merchant_id}:%"
    rows = [
        row
        for row in session.scalars(select(AppSetting).where(AppSetting.key.like(pattern))).all()
        # 二次校验商家段：LIKE 里的通配符不该让别的商家混进来
        if _merchant_of_key(row.key) == resolved_merchant_id
    ]

    total = UsageBucket()
    by_day: dict[str, dict[str, int]] = {}
    for row in rows:
        day = row.key.rsplit(":", 1)[-1]
        bucket = UsageBucket.from_dict(_load_payload(row))
        total.requests += bucket.requests
        total.images += bucket.images
        total.errors += bucket.errors
        total.latency_sum_ms += bucket.latency_sum_ms
        by_day[day] = {
            "requests": bucket.requests,
            "images": bucket.images,
            "errors": bucket.errors,
        }
        _merge(total.by_model, bucket.by_model)
        _merge(total.by_provider, bucket.by_provider)
        for error_type, count in bucket.by_error_type.items():
            total.by_error_type[error_type] = total.by_error_type.get(error_type, 0) + count

    return {
        "object": "usage",
        "merchant_id": resolved_merchant_id,
        "total_requests": total.requests,
        "total_images": total.images,
        "total_errors": total.errors,
        "latency_sum_ms": total.latency_sum_ms,
        "avg_latency_ms": _average(total.latency_sum_ms, total.requests),
        "by_model": _with_average(total.by_model),
        "by_provider": _with_average(total.by_provider),
        "by_day": dict(sorted(by_day.items())),
        "by_error_type": dict(sorted(total.by_error_type.items())),
        "quota": _quota_view(session, resolved_merchant_id),
    }


def _quota_view(session: Session, merchant_id: str) -> dict[str, Any]:
    """额度视图。

    P5 的额度表还没落地时 ``enforced`` 为 ``False``：不扣减、不拦截，
    但「已用量」仍然来自本台账，方便调用方先对齐口径。
    """

    snapshot = read_merchant_quota(session, merchant_id)
    if snapshot is None:
        return {
            "enforced": False,
            "limit": None,
            "used": None,
            "remaining": None,
            "note": "额度账本尚未启用（P5 落地后生效）",
        }
    return {
        "enforced": True,
        "limit": snapshot.limit,
        "used": snapshot.used,
        "remaining": snapshot.remaining,
        "note": "",
    }


def _merge(target: dict[str, dict[str, int]], source: dict[str, dict[str, int]]) -> None:
    for key, entry in source.items():
        current = target.setdefault(key, {"requests": 0, "images": 0, "errors": 0, "latency_sum_ms": 0})
        for field_name, value in entry.items():
            current[field_name] = int(current.get(field_name, 0)) + int(value)


def _average(total: int, count: int) -> int:
    return round(total / count) if count else 0


def _with_average(bucket: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
    return {
        key: {
            **entry,
            "avg_latency_ms": _average(int(entry.get("latency_sum_ms", 0)), int(entry.get("requests", 0))),
        }
        for key, entry in bucket.items()
    }


# --------------------------------------------------------------------------- #
# 额度接缝（P5 落地后接上真正的扣减）
# --------------------------------------------------------------------------- #


def quota_table_available(session: Session) -> bool:
    """P5 的额度账户表是否已经落库。"""

    try:
        return bool(inspect(session.get_bind()).has_table(QUOTA_ACCOUNT_TABLE))
    except SQLAlchemyError:
        return False


def read_merchant_quota(session: Session, merchant_id: str) -> QuotaSnapshot | None:
    """读取商家额度；额度表尚未落地时返回 ``None``（不扣减、不拦截）。

    TODO(P5): ``merchant_quota_accounts`` 落库后，这里改为读取账户的
    ``limit_units`` / ``used_units``，并在 :func:`ensure_quota_available`
    通过后写入 ``merchant_quota_events``。
    """

    if not quota_table_available(session):
        return None
    try:
        row = session.execute(
            text(f"SELECT limit_units, used_units FROM {QUOTA_ACCOUNT_TABLE} WHERE merchant_id = :merchant_id"),
            {"merchant_id": str(merchant_id or "").strip()},
        ).first()
    except SQLAlchemyError:
        return None
    if row is None:
        return None
    return QuotaSnapshot(limit=int(row[0]), used=int(row[1]))


def ensure_quota_available(session: Session, merchant_id: str, *, images: int) -> QuotaSnapshot | None:
    """额度校验；不足时抛 429 ``insufficient_quota``。

    额度表不存在时返回 ``None``，请求照常放行（本期不做额度拦截）。
    """

    snapshot = read_merchant_quota(session, merchant_id)
    if snapshot is None:
        return None
    if snapshot.remaining < max(0, int(images)):
        raise quota_exceeded("额度不足")
    return snapshot


__all__ = [
    "QUOTA_ACCOUNT_TABLE",
    "USAGE_KEY_PREFIX",
    "USAGE_MAX_DAYS",
    "QuotaSnapshot",
    "UsageBucket",
    "ensure_quota_available",
    "quota_table_available",
    "read_merchant_quota",
    "record_usage",
    "usage_summary",
]
