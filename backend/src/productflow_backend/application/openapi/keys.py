"""API Key 签发与校验。

开放 API 的第三种身份（浏览器 Cookie 会话、平台管理员密钥之外）：

- 明文 ``pf_live_<随机>`` 只在签发时返回一次，库里只存 ``key_hash``；
- 校验链路：``key_prefix`` 查表 → 恒定时间比对 ``key_hash`` → 解析 ``merchant_id``
  → 注入商家作用域；
- 撤销（``revoked_at``）与商家停用一律 401，不泄露「key 存在但被停用」的细节；
- scope 缺失一律 403。

``/v1/*`` 完全不读浏览器 Cookie，两套身份互不影响。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.openapi import (
    ALL_SCOPES,
    OpenApiError,
    authentication_error,
    permission_error,
)
from productflow_backend.infrastructure.db.identity_models import ApiKey, Merchant, MerchantStatus
from productflow_backend.infrastructure.db.models import utcnow

#: 开放 API 密钥前缀（对外可见的形态，便于识别与吊销巡检）。
API_KEY_PREFIX = "pf_live_"

#: 参与查表的前缀长度：``pf_live_`` + 8 位随机字符。
API_KEY_LOOKUP_PREFIX_LENGTH = 16

#: 随机部分的字节数（base64url 后 43 个字符，熵 256 bit）。
API_KEY_ENTROPY_BYTES = 32

#: Bearer 头的前缀。
BEARER_PREFIX = "bearer "


@dataclass(frozen=True)
class IssuedApiKey:
    """签发结果：``plaintext`` 只在这一次返回。"""

    record: ApiKey
    plaintext: str


@dataclass(frozen=True)
class ApiKeyPrincipal:
    """通过鉴权的调用方身份。"""

    key_id: str
    merchant_id: str
    name: str
    scopes: frozenset[str]


def generate_api_key() -> str:
    """生成一个新的 API Key 明文。"""

    return f"{API_KEY_PREFIX}{secrets.token_urlsafe(API_KEY_ENTROPY_BYTES)}"


def key_lookup_prefix(raw_key: str) -> str:
    """用于查表的前缀。"""

    return str(raw_key or "")[:API_KEY_LOOKUP_PREFIX_LENGTH]


def hash_api_key(raw_key: str) -> str:
    """密钥哈希。

    密钥本身是 256 bit 随机串，没有可爆破的弱口令空间，因此用 SHA-256 存储即可；
    比对时用 ``hmac.compare_digest`` 保证恒定时间。
    """

    return hashlib.sha256(str(raw_key or "").encode("utf-8")).hexdigest()


def normalize_scopes(scopes: list[str] | tuple[str, ...] | None) -> tuple[str, ...]:
    """校验并归一 scope 列表。未知 scope 直接拒绝，避免签发「看起来有权限」的废 key。"""

    if not scopes:
        return ()
    normalized: list[str] = []
    for scope in scopes:
        value = str(scope or "").strip()
        if not value:
            continue
        if value not in ALL_SCOPES:
            raise ValueError(f"未知 scope: {value}")
        if value not in normalized:
            normalized.append(value)
    return tuple(normalized)


def issue_api_key(
    session: Session,
    *,
    merchant_id: str,
    name: str,
    scopes: list[str] | tuple[str, ...] | None = None,
) -> IssuedApiKey:
    """为商家签发一把 API Key。

    商家必须存在且处于 active 状态；明文只在返回值里出现一次。
    """

    resolved_merchant_id = str(merchant_id or "").strip()
    if not resolved_merchant_id:
        raise ValueError("merchant_id 不能为空")
    merchant = session.get(Merchant, resolved_merchant_id)
    if merchant is None or merchant.status != MerchantStatus.ACTIVE.value:
        raise ValueError("商家不存在或已停用")

    resolved_name = str(name or "").strip()
    if not resolved_name:
        raise ValueError("name 不能为空")

    resolved_scopes = normalize_scopes(scopes)
    plaintext = generate_api_key()
    record = ApiKey(
        merchant_id=resolved_merchant_id,
        name=resolved_name,
        key_prefix=key_lookup_prefix(plaintext),
        key_hash=hash_api_key(plaintext),
        scopes=list(resolved_scopes),
        created_at=utcnow(),
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return IssuedApiKey(record=record, plaintext=plaintext)


def extract_bearer_token(authorization: str | None) -> str:
    """从 ``Authorization`` 头里取出 Bearer 令牌。

    缺失或格式不对时抛 401（而不是 FastAPI 默认的 403）。
    """

    raw = str(authorization or "").strip()
    if not raw:
        raise authentication_error("缺少 API Key", "missing_api_key")
    if not raw.lower().startswith(BEARER_PREFIX):
        raise authentication_error("Authorization 头格式不正确", "invalid_api_key")
    token = raw[len(BEARER_PREFIX) :].strip()
    if not token:
        raise authentication_error("缺少 API Key", "missing_api_key")
    return token


def authenticate_api_key(session: Session, raw_key: str) -> ApiKeyPrincipal:
    """校验 API Key 并返回调用方身份。

    任何失败（不存在、已撤销、哈希不匹配、商家停用）都返回同一个 401，
    避免通过响应差异枚举其它商家的 key。
    """

    token = str(raw_key or "").strip()
    if not token.startswith(API_KEY_PREFIX):
        raise authentication_error("API Key 无效", "invalid_api_key")

    record = session.scalar(select(ApiKey).where(ApiKey.key_prefix == key_lookup_prefix(token)))
    if record is None:
        raise authentication_error("API Key 无效", "invalid_api_key")
    if not hmac.compare_digest(record.key_hash, hash_api_key(token)):
        raise authentication_error("API Key 无效", "invalid_api_key")
    if record.revoked_at is not None:
        raise authentication_error("API Key 无效", "invalid_api_key")

    merchant = session.get(Merchant, record.merchant_id)
    if merchant is None or merchant.status != MerchantStatus.ACTIVE.value:
        raise authentication_error("API Key 无效", "invalid_api_key")

    record.last_used_at = utcnow()
    session.commit()

    return ApiKeyPrincipal(
        key_id=record.id,
        merchant_id=record.merchant_id,
        name=record.name,
        scopes=frozenset(str(scope) for scope in record.scopes or []),
    )


def require_scope(principal: ApiKeyPrincipal, *scopes: str) -> None:
    """检查 scope；缺任一 scope 一律 403。"""

    missing = [scope for scope in scopes if scope not in principal.scopes]
    if missing:
        wanted = ", ".join(scopes)
        raise permission_error(f"当前 API Key 缺少所需权限：{wanted}", "insufficient_scope")


def revoke_api_key(session: Session, key_id: str) -> ApiKey:
    """撤销一把 API Key。已撤销的 key 再次调用同样返回 401。"""

    record = session.get(ApiKey, str(key_id or "").strip())
    if record is None:
        raise ValueError("API Key 不存在")
    if record.revoked_at is None:
        record.revoked_at = utcnow()
        session.commit()
        session.refresh(record)
    return record


def list_api_keys(session: Session, merchant_id: str) -> list[ApiKey]:
    """列出某个商家的 API Key（不含明文与哈希）。"""

    rows = session.scalars(
        select(ApiKey)
        .where(ApiKey.merchant_id == str(merchant_id or "").strip())
        .order_by(ApiKey.created_at, ApiKey.id)
    ).all()
    return list(rows)


def serialize_api_key(record: ApiKey, *, plaintext: str | None = None) -> dict[str, object]:
    """API Key 的对外视图；``plaintext`` 只在签发时出现一次。"""

    payload: dict[str, object] = {
        "id": record.id,
        "merchant_id": record.merchant_id,
        "name": record.name,
        "key_prefix": record.key_prefix,
        "scopes": list(record.scopes or []),
        "created_at": _isoformat(record.created_at),
        "last_used_at": _isoformat(record.last_used_at),
        "revoked_at": _isoformat(record.revoked_at),
        "revoked": record.revoked_at is not None,
    }
    if plaintext is not None:
        payload["key"] = plaintext
    return payload


def _isoformat(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


__all__ = [
    "API_KEY_ENTROPY_BYTES",
    "API_KEY_LOOKUP_PREFIX_LENGTH",
    "API_KEY_PREFIX",
    "ApiKeyPrincipal",
    "IssuedApiKey",
    "OpenApiError",
    "authenticate_api_key",
    "extract_bearer_token",
    "generate_api_key",
    "hash_api_key",
    "issue_api_key",
    "key_lookup_prefix",
    "list_api_keys",
    "normalize_scopes",
    "require_scope",
    "revoke_api_key",
    "serialize_api_key",
]
