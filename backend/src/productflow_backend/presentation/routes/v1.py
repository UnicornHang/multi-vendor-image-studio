"""``/v1`` 开放 API：OpenAI 兼容协议面。

四个对外端点（语义沿用归档的 ``legacy/vue-node/server/src/routes/v1.js``）：

======================================  ==================================  ==================
端点                                    语义                                scope
======================================  ==================================  ==================
``POST /v1/images/generations``         OpenAI 兼容生图                      ``images:generate``
``GET  /v1/models``                     跨厂商模型注册表 + 能力矩阵         ``models:read``
``GET  /v1/providers``                  渠道列表（不含密钥）                ``providers:read``
``GET  /v1/usage``                      按商家聚合的用量统计                ``usage:read``
======================================  ==================================  ==================

身份与错误：

- 凭证只有 ``Authorization: Bearer pf_live_xxx``，**不读浏览器 Cookie 会话**，
  与内部路由（``/api/*``）的身份完全隔离；
- 错误一律是 OpenAI 信封 ``{"error": {"message", "type", "code"}}``，
  与内部路由的 ``{"detail": "..."}`` 分离；
- 所有查询按 API Key 解析出的 ``merchant_id`` 过滤，跨商家不可见。

另有一组**平台管理员侧**的 API Key 管理端点（``/api/openapi-keys``），
用于签发 / 吊销密钥；它走平台管理员鉴权，不属于开放 API 协议面。
"""

from __future__ import annotations

import functools
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from productflow_backend.application.openapi import (
    SCOPE_IMAGES_GENERATE,
    SCOPE_MODELS_READ,
    SCOPE_PROVIDERS_READ,
    SCOPE_USAGE_READ,
    GenerationCommand,
    OpenApiError,
    execute_generation,
    invalid_request,
    list_channels,
    list_models,
    resolve_aspect,
    resolve_count,
    resolve_model,
    resolve_negative,
    resolve_prompt,
    resolve_quality,
    resolve_response_format,
    serialize_providers,
    server_error,
    to_response_items,
)
from productflow_backend.application.openapi import keys as keys_app
from productflow_backend.application.openapi import usage as usage_app
from productflow_backend.presentation.deps import get_session, require_admin
from productflow_backend.presentation.schemas.v1 import (
    ApiKeyCreateRequest,
    ApiKeyListResponse,
    ApiKeyResponse,
    ImageGenerationData,
    ImageGenerationRequest,
    ImageGenerationResponse,
    ImageGenerationUsage,
    ModelListResponse,
    ProviderListResponse,
    UsageResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["openapi"])
admin_router = APIRouter(prefix="/api/openapi-keys", tags=["openapi-keys"], dependencies=[Depends(require_admin)])

def openai_errors[Endpoint: Callable[..., Any]](func: Endpoint) -> Endpoint:
    """把端点里的意外异常收敛成 OpenAI 500 信封。

    刻意**局部化**：本仓库不注册 catch-all 的 ``Exception`` 处理器（那会改动
    Starlette 的全局兜底语义），因此每个 ``/v1`` 端点自己兜底。异常细节只进
    服务端日志，不进响应体。
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except OpenApiError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("开放 API 请求失败: endpoint=%s error_class=%s", func.__name__, type(exc).__name__)
            raise server_error("服务内部错误") from exc

    return wrapper  # type: ignore[return-value]


def _principal_dependency(*scopes: str):
    """构造「API Key 鉴权 + scope 校验」的依赖。"""

    def dependency(request: Request, session: Session = Depends(get_session)) -> keys_app.ApiKeyPrincipal:
        token = keys_app.extract_bearer_token(request.headers.get("authorization"))
        principal = keys_app.authenticate_api_key(session, token)
        keys_app.require_scope(principal, *scopes)
        return principal

    return dependency


# --------------------------------------------------------------------------- #
# POST /v1/images/generations
# --------------------------------------------------------------------------- #


@router.post(
    "/images/generations",
    response_model=ImageGenerationResponse,
    response_model_exclude_none=True,
)
@openai_errors
def create_image_generation(
    payload: ImageGenerationRequest,
    principal: keys_app.ApiKeyPrincipal = Depends(_principal_dependency(SCOPE_IMAGES_GENERATE)),
    session: Session = Depends(get_session),
) -> ImageGenerationResponse:
    """OpenAI 兼容的生图端点。"""

    resolved = resolve_model(
        model=payload.model,
        provider=payload.provider,
        mode=payload.mode,
        session=session,
    )
    capabilities = resolved.capabilities

    aspect = resolve_aspect(capabilities, payload.size)
    response_format = resolve_response_format(capabilities, payload.response_format)
    quality = resolve_quality(capabilities, resolved.model, payload.quality)
    count = resolve_count(capabilities, payload.n)
    prompt = resolve_prompt(payload.prompt)
    negative, negative_mode = resolve_negative(payload.negative_prompt, payload.negative_mode)

    reference_base64: str | None = None
    if payload.reference_image:
        if not capabilities.get("reference"):
            raise invalid_request(f"模型 {resolved.model} 不支持参考图", "reference_unsupported")
        reference_base64 = payload.reference_image

    usage_app.ensure_quota_available(session, principal.merchant_id, images=count)

    command = GenerationCommand(
        provider=resolved.provider,
        mode=resolved.mode,
        model=resolved.model,
        prompt=prompt,
        negative=negative,
        negative_mode=negative_mode,
        size=aspect,
        quality=quality,
        count=count,
        response_format=response_format,
        seed=payload.seed if payload.seed is not None else "",
        optimizer=bool(payload.prompt_optimizer),
        extra_body=payload.extra_body,
        reference_base64=reference_base64,
        reference_type=str(payload.reference_type or "character"),
    )

    started = time.perf_counter()
    try:
        result = execute_generation(command)
    except OpenApiError as exc:
        usage_app.record_usage(
            session,
            principal.merchant_id,
            model=resolved.model,
            provider=resolved.provider,
            ok=False,
            latency_ms=int((time.perf_counter() - started) * 1000),
            error_type=exc.code,
        )
        raise
    except Exception:
        usage_app.record_usage(
            session,
            principal.merchant_id,
            model=resolved.model,
            provider=resolved.provider,
            ok=False,
            latency_ms=int((time.perf_counter() - started) * 1000),
            error_type="server_error",
        )
        raise

    usage_app.record_usage(
        session,
        principal.merchant_id,
        model=resolved.model,
        provider=resolved.provider,
        images=len(result.images),
        ok=True,
        latency_ms=result.duration_ms,
    )

    want_base64 = str(payload.response_format or "").strip().lower() == "b64_json"
    data = [
        ImageGenerationData(**item)
        for item in to_response_items(result.images, want_base64=want_base64)
    ]
    return ImageGenerationResponse(
        created=int(datetime.now(UTC).timestamp()),
        data=data,
        model=result.model,
        provider=result.provider,
        usage=ImageGenerationUsage(
            images=len(data),
            requests=1,
            latency_ms=result.duration_ms,
        ),
    )


# --------------------------------------------------------------------------- #
# GET /v1/models
# --------------------------------------------------------------------------- #


@router.get("/models", response_model=ModelListResponse)
@openai_errors
def list_v1_models(
    principal: keys_app.ApiKeyPrincipal = Depends(_principal_dependency(SCOPE_MODELS_READ)),
) -> ModelListResponse:
    """跨厂商模型注册表（数据源是适配层的模型目录）。"""

    return ModelListResponse(data=list_models())


# --------------------------------------------------------------------------- #
# GET /v1/providers
# --------------------------------------------------------------------------- #


@router.get("/providers", response_model=ProviderListResponse)
@openai_errors
def list_v1_providers(
    principal: keys_app.ApiKeyPrincipal = Depends(_principal_dependency(SCOPE_PROVIDERS_READ)),
    session: Session = Depends(get_session),
) -> ProviderListResponse:
    """渠道列表（供应商档案 + 用途绑定），**不含密钥**。"""

    return ProviderListResponse(data=serialize_providers(list_channels(session)))


# --------------------------------------------------------------------------- #
# GET /v1/usage
# --------------------------------------------------------------------------- #


@router.get("/usage", response_model=UsageResponse)
@openai_errors
def get_v1_usage(
    principal: keys_app.ApiKeyPrincipal = Depends(_principal_dependency(SCOPE_USAGE_READ)),
    session: Session = Depends(get_session),
) -> UsageResponse:
    """按商家聚合的用量统计。"""

    return UsageResponse(**usage_app.usage_summary(session, principal.merchant_id))


# --------------------------------------------------------------------------- #
# 平台管理员侧：API Key 管理（不属于开放 API 协议面）
# --------------------------------------------------------------------------- #


@admin_router.post(
    "",
    response_model=ApiKeyResponse,
    status_code=status.HTTP_201_CREATED,
    response_model_exclude_none=True,
)
def create_api_key(
    payload: ApiKeyCreateRequest,
    session: Session = Depends(get_session),
) -> ApiKeyResponse:
    """签发一把 API Key；明文只在这次响应里返回。"""

    try:
        issued = keys_app.issue_api_key(
            session,
            merchant_id=payload.merchant_id,
            name=payload.name,
            scopes=payload.scopes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return ApiKeyResponse(**keys_app.serialize_api_key(issued.record, plaintext=issued.plaintext))


@admin_router.get("", response_model=ApiKeyListResponse, response_model_exclude_none=True)
def list_api_keys(
    merchant_id: str,
    session: Session = Depends(get_session),
) -> ApiKeyListResponse:
    """列出某个商家的 API Key（不含明文）。"""

    records = keys_app.list_api_keys(session, merchant_id)
    return ApiKeyListResponse(data=[ApiKeyResponse(**keys_app.serialize_api_key(record)) for record in records])


@admin_router.delete("/{key_id}", response_model=ApiKeyResponse, response_model_exclude_none=True)
def revoke_api_key(
    key_id: str,
    session: Session = Depends(get_session),
) -> ApiKeyResponse:
    """吊销一把 API Key。"""

    try:
        record = keys_app.revoke_api_key(session, key_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ApiKeyResponse(**keys_app.serialize_api_key(record))


__all__: list[str] = ["admin_router", "router"]
