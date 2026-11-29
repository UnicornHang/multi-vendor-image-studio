"""``/v1`` 开放 API 的请求 / 响应 DTO。

形状对齐 OpenAI 的 Images API，同时保留归档 JS 版的扩展字段
（``provider`` / ``mode`` / ``reference_image`` / ``negative_prompt`` /
``prompt_optimizer`` / ``extra_body``）。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from productflow_backend.application.openapi import ALL_SCOPES


class ImageContentPart(BaseModel):
    """多模态提示词里的一段（目前只取 ``text``）。"""

    model_config = ConfigDict(extra="allow")

    type: str = "text"
    text: str = ""


class ImageGenerationRequest(BaseModel):
    """``POST /v1/images/generations`` 的请求体。

    未知字段一律放行（OpenAI 会持续扩展参数），语义校验在应用层做，
    错误统一走 OpenAI 错误信封。
    """

    model_config = ConfigDict(extra="allow")

    model: str = ""
    provider: str | None = None
    mode: str | None = None
    prompt: str | list[str | ImageContentPart] = ""
    n: int | str | None = None
    size: str | None = None
    quality: str | None = None
    response_format: str | None = None
    seed: int | str | None = None
    reference_image: str | None = None
    reference_type: str | None = None
    negative_prompt: str | None = None
    negative_mode: str | None = None
    prompt_optimizer: bool | None = None
    extra_body: dict[str, Any] | None = None


class ImageGenerationData(BaseModel):
    """``data[]`` 的一条：要么 ``url``，要么 ``b64_json``。"""

    url: str | None = None
    b64_json: str | None = None


class ImageGenerationUsage(BaseModel):
    """本次请求的用量。"""

    images: int = 0
    requests: int = 0
    latency_ms: int = 0


class ImageGenerationResponse(BaseModel):
    """``POST /v1/images/generations`` 的响应体。"""

    created: int
    data: list[ImageGenerationData] = Field(default_factory=list)
    model: str
    provider: str
    usage: ImageGenerationUsage


class ModelEntry(BaseModel):
    """``GET /v1/models`` 的一个模型条目。"""

    id: str
    object: str = "model"
    created: int
    owned_by: str
    provider: str
    provider_label: str
    mode: str
    mode_label: str
    is_default: bool
    capabilities: dict[str, Any] = Field(default_factory=dict)


class ModelListResponse(BaseModel):
    """``GET /v1/models`` 的响应体。"""

    object: str = "list"
    data: list[ModelEntry] = Field(default_factory=list)


class ProviderEntry(BaseModel):
    """``GET /v1/providers`` 的一个渠道条目（不含密钥）。"""

    id: str
    name: str
    provider: str
    provider_label: str
    mode: str
    mode_label: str
    purpose: str | None = None
    provider_kind: str | None = None
    provider_type: str
    capabilities: list[str] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    base_url: str | None = None
    enabled: bool = True
    priority: int = 100
    has_key: bool = False


class ProviderListResponse(BaseModel):
    """``GET /v1/providers`` 的响应体。"""

    object: str = "list"
    data: list[ProviderEntry] = Field(default_factory=list)


class UsageResponse(BaseModel):
    """``GET /v1/usage`` 的响应体。"""

    object: str = "usage"
    merchant_id: str
    total_requests: int = 0
    total_images: int = 0
    total_errors: int = 0
    latency_sum_ms: int = 0
    avg_latency_ms: int = 0
    by_model: dict[str, dict[str, Any]] = Field(default_factory=dict)
    by_provider: dict[str, dict[str, Any]] = Field(default_factory=dict)
    by_day: dict[str, dict[str, int]] = Field(default_factory=dict)
    by_error_type: dict[str, int] = Field(default_factory=dict)
    quota: dict[str, Any] = Field(default_factory=dict)


class ApiKeyCreateRequest(BaseModel):
    """签发 API Key 的请求体（平台管理员侧）。"""

    model_config = ConfigDict(extra="forbid")

    merchant_id: str
    name: str
    scopes: list[str] = Field(default_factory=lambda: list(ALL_SCOPES))


class ApiKeyResponse(BaseModel):
    """API Key 的视图；``key`` 只在签发响应里出现一次。"""

    id: str
    merchant_id: str
    name: str
    key_prefix: str
    scopes: list[str] = Field(default_factory=list)
    created_at: str | None = None
    last_used_at: str | None = None
    revoked_at: str | None = None
    revoked: bool = False
    key: str | None = None


class ApiKeyListResponse(BaseModel):
    """API Key 列表。"""

    object: str = "list"
    data: list[ApiKeyResponse] = Field(default_factory=list)


__all__ = [
    "ApiKeyCreateRequest",
    "ApiKeyListResponse",
    "ApiKeyResponse",
    "ImageContentPart",
    "ImageGenerationData",
    "ImageGenerationRequest",
    "ImageGenerationResponse",
    "ImageGenerationUsage",
    "ModelEntry",
    "ModelListResponse",
    "ProviderEntry",
    "ProviderListResponse",
    "UsageResponse",
]
