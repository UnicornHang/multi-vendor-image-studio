"""开放 API（OpenAI 兼容协议面）的应用层内核。

``/v1/*`` 是对外正式开放的 API，与内部路由（``/api/*``，Cookie 会话 + 管理员密钥）
是两套完全隔离的身份：

- 凭证：``Authorization: Bearer pf_live_xxx``（见 :mod:`application.openapi.keys`）；
- 作用域：API Key 自带 scopes，缺 scope 一律 403；
- 错误信封：OpenAI 格式 ``{"error": {"message", "type", "code"}}``，与内部
  ``{"detail": "..."}`` 分离，且不暴露 secret、上游原始响应体、文件系统路径或 traceback；
- 数据隔离：所有查询按 ``merchant_id`` 过滤，跨商家不可见。

本模块负责三件事：

1. **模型能力矩阵校验** —— 复用适配层 ``infrastructure/image/vendor`` 的只读接口
   （``find_model_entries`` / ``mode_capabilities`` / ``size_to_ratio``），
   语义与归档的 ``legacy/vue-node/server/src/routes/v1.js`` 一致；
2. **生图执行** —— 走共享供应商通道（``infrastructure/image/factory``），
   **不在路由里另写一套 HTTP 调用**，因此 ``/v1`` 与工作台 / 图片会话共用同一条
   供应商链路与失败语义；
3. **供应商档案视图** —— 由 ``provider_profiles`` / ``provider_bindings`` 派生，
   对外只暴露不含密钥的字段。
"""

from __future__ import annotations

import base64
import binascii
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from productflow_backend.application.contracts import PosterGenerationInput, ReferenceImageInput
from productflow_backend.domain.enums import PosterKind
from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile
from productflow_backend.infrastructure.image.vendor import (
    find_model_entries,
    get_mode,
    list_model_entries,
    mode_capabilities,
    size_to_ratio,
)
from productflow_backend.infrastructure.image.vendor.profiles import VendorMode

# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #

#: 开放 API 的 scope 集合。
SCOPE_IMAGES_GENERATE = "images:generate"
SCOPE_MODELS_READ = "models:read"
SCOPE_PROVIDERS_READ = "providers:read"
SCOPE_USAGE_READ = "usage:read"

ALL_SCOPES: tuple[str, ...] = (
    SCOPE_IMAGES_GENERATE,
    SCOPE_MODELS_READ,
    SCOPE_PROVIDERS_READ,
    SCOPE_USAGE_READ,
)

#: OpenAI 错误信封的 type 取值。
ERROR_TYPE_INVALID_REQUEST = "invalid_request_error"
ERROR_TYPE_AUTHENTICATION = "authentication_error"
ERROR_TYPE_PERMISSION = "permission_error"
ERROR_TYPE_SERVER = "server_error"
ERROR_TYPE_UPSTREAM = "upstream_error"
ERROR_TYPE_INSUFFICIENT_QUOTA = "insufficient_quota"

#: 渠道未配置时的默认优先级（与归档 JS 版 ``resolveChannel`` 的回落一致）。
DEFAULT_CHANNEL_PRIORITY = 100

#: 渠道被停用时的排序分值（排在所有可用渠道之后）。
DISABLED_CHANNEL_SCORE = 1e9

#: 参考图转 base64 时的体积上限，防止把超大图拉进内存。
MAX_BASE64_BYTES = 15 * 1024 * 1024

#: 尺寸写法：``1536x1024``。
_SIZE_RE = re.compile(r"^(\d+)\s*[x×]\s*(\d+)$", re.IGNORECASE)

#: JS ``parseInt(value, 10)`` 的等价实现。
_JS_INT_RE = re.compile(r"^[+-]?\d+")


# --------------------------------------------------------------------------- #
# 错误信封
# --------------------------------------------------------------------------- #


class OpenApiError(Exception):
    """``/v1/*`` 的错误。

    只承载对外可见的信息：上游原始响应体、密钥、文件系统路径与 traceback
    一律不得进入 ``message``。
    """

    def __init__(self, status_code: int, message: str, *, error_type: str, code: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.error_type = error_type
        self.code = code

    def to_body(self) -> dict[str, Any]:
        """OpenAI 兼容的错误信封。"""

        return {
            "error": {
                "message": self.message,
                "type": self.error_type,
                "code": self.code,
            }
        }


def invalid_request(message: str, code: str) -> OpenApiError:
    return OpenApiError(400, message, error_type=ERROR_TYPE_INVALID_REQUEST, code=code)


def authentication_error(message: str, code: str) -> OpenApiError:
    return OpenApiError(401, message, error_type=ERROR_TYPE_AUTHENTICATION, code=code)


def permission_error(message: str, code: str) -> OpenApiError:
    return OpenApiError(403, message, error_type=ERROR_TYPE_PERMISSION, code=code)


def not_found(message: str, code: str) -> OpenApiError:
    return OpenApiError(404, message, error_type=ERROR_TYPE_INVALID_REQUEST, code=code)


def upstream_error(message: str, code: str = "upstream_error") -> OpenApiError:
    return OpenApiError(502, message, error_type=ERROR_TYPE_UPSTREAM, code=code)


def server_error(message: str = "服务内部错误") -> OpenApiError:
    return OpenApiError(500, message, error_type=ERROR_TYPE_SERVER, code="server_error")


def quota_exceeded(message: str = "额度不足") -> OpenApiError:
    return OpenApiError(429, message, error_type=ERROR_TYPE_INSUFFICIENT_QUOTA, code="insufficient_quota")


# --------------------------------------------------------------------------- #
# 参数归一（与归档 JS 版逐条对应）
# --------------------------------------------------------------------------- #


def parse_int_like_js(value: Any) -> int | None:
    """等价于 JS 的 ``parseInt(value, 10)``；解析失败返回 ``None``。"""

    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return int(value)
    match = _JS_INT_RE.match(str(value).strip())
    if not match:
        return None
    return int(match.group(0))


def resolve_prompt(prompt: Any) -> str:
    """提示词可以是字符串，也可以是多模态 content 数组（各 part 的 text 用空格连接）。"""

    if isinstance(prompt, list):
        parts: list[str] = []
        for part in prompt:
            if isinstance(part, str):
                text = part
            else:
                text = getattr(part, "text", "") or ""
            if text:
                parts.append(str(text))
        return " ".join(parts)
    return "" if prompt is None else str(prompt)


def resolve_aspect(capabilities: dict[str, Any], size: str | None) -> str:
    """``size`` → 适配层比例值。

    先直接命中能力矩阵的 aspect 取值；否则按比例换算（``1536x1024`` → ``3:2``）
    再匹配；都不命中返回 400 ``unsupported_size``。
    """

    if not size:
        return ""
    aspect_values = [str(value) for value in capabilities.get("aspect") or []]
    text = str(size).strip()
    if text in aspect_values:
        return text
    ratio = size_to_ratio(text)
    if ratio and ratio in aspect_values:
        return ratio
    available = ", ".join(aspect_values)
    raise invalid_request(f'size "{size}" 不被该模型支持，可用值：{available}', "unsupported_size")


def resolve_response_format(capabilities: dict[str, Any], response_format: str | None) -> str:
    """``response_format``（url / b64_json）→ 适配层格式值。

    能力矩阵允许 ``base64`` 时把 ``b64_json`` 映射为 ``base64``。
    """

    if not response_format:
        return ""
    allowed = [str(value) for value in capabilities.get("response_format") or []]
    if not allowed:
        return ""
    value = str(response_format).strip().lower()
    if value in allowed:
        return value
    if value == "b64_json" and "base64" in allowed:
        return "base64"
    if value == "url" and "url" in allowed:
        return "url"
    available = ", ".join(allowed)
    raise invalid_request(
        f'response_format "{response_format}" 不被该模型支持，可用值：{available}',
        "unsupported_response_format",
    )


def resolve_quality(capabilities: dict[str, Any], model: str, quality: str | None) -> str:
    """``quality`` 必须落在能力矩阵允许的取值内。"""

    if not quality:
        return ""
    allowed = [str(value) for value in capabilities.get("quality") or []]
    if not allowed:
        raise invalid_request(f"模型 {model} 不支持 quality 参数", "unsupported_quality")
    value = str(quality)
    if value not in allowed:
        available = ", ".join(allowed)
        raise invalid_request(
            f'quality "{quality}" 不被该模型支持，可用值：{available}',
            "unsupported_quality",
        )
    return value


def resolve_count(capabilities: dict[str, Any], n: Any) -> int:
    """``n`` = ``min(caps.max_n, max(1, int(n) or 1))``。"""

    max_n = int(capabilities.get("max_n") or 9)
    parsed = parse_int_like_js(n)
    return min(max_n, max(1, parsed if parsed else 1))


def resolve_negative(negative_prompt: str | None, negative_mode: str | None) -> tuple[str, str]:
    """返回 ``(negative, negative_mode)``；缺省时按「有负向词即 field，否则 off」处理。"""

    negative = str(negative_prompt or "")
    mode = str(negative_mode or ("field" if negative else "off"))
    return negative, mode


# --------------------------------------------------------------------------- #
# 模型解析
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ResolvedModel:
    """一次请求解析出的模型归属与能力矩阵。"""

    provider: str
    mode: str
    model: str
    capabilities: dict[str, Any]
    vendor_mode: VendorMode | None = None


def rank_model_hits(session: Session | None, hits: list[dict[str, Any]]) -> dict[str, Any]:
    """同名模型多厂商时选第一个：按渠道 ``enabled`` 与 ``priority`` 排序。"""

    if session is None:
        return min(hits, key=lambda hit: (str(hit["provider"]), str(hit["mode"])))
    channels = list_channels(session)
    scores: dict[tuple[str, str], float] = {}
    for channel in channels:
        key = (channel.vendor, channel.mode)
        if key in scores:
            continue
        scores[key] = float(channel.priority) if channel.enabled else DISABLED_CHANNEL_SCORE
    return min(
        hits,
        key=lambda hit: (
            scores.get((str(hit["provider"]), str(hit["mode"])), float(DEFAULT_CHANNEL_PRIORITY)),
            str(hit["provider"]),
            str(hit["mode"]),
        ),
    )


def resolve_model(
    *,
    model: str | None,
    provider: str | None = None,
    mode: str | None = None,
    session: Session | None = None,
) -> ResolvedModel:
    """模型 → 厂商 / 模式。

    显式指定厂商时优先；否则在跨厂商注册表里按渠道 ``enabled`` 与 ``priority``
    排序取第一个（同名模型多厂商时选优先级最高且已启用的那家）。
    """

    model_id = str(model or "").strip()
    if not model_id:
        raise invalid_request("缺少 model", "missing_model")

    provider_id = str(provider or "").strip()
    if provider_id:
        found = get_mode(provider_id, str(mode or "").strip() or None)
        if found is None:
            raise invalid_request(f"未知厂商或模式：{provider_id}/{mode or ''}", "unknown_provider")
        vendor_profile, vendor_mode = found
        return ResolvedModel(
            provider=vendor_profile.id,
            mode=vendor_mode.id,
            model=model_id,
            capabilities=mode_capabilities(vendor_mode, model_id),
            vendor_mode=vendor_mode,
        )

    hits = find_model_entries(model_id)
    if not hits:
        raise not_found(
            f"模型注册表中没有 {model_id}，可用模型见 GET /v1/models",
            "model_not_found",
        )
    best = rank_model_hits(session, hits)
    return ResolvedModel(
        provider=str(best["provider"]),
        mode=str(best["mode"]),
        model=model_id,
        capabilities=dict(best["capabilities"]),
        vendor_mode=get_mode(str(best["provider"]), str(best["mode"]))[1],
    )


def list_models() -> list[dict[str, Any]]:
    """跨厂商模型注册表（``GET /v1/models`` 的数据源）。"""

    return list_model_entries()


# --------------------------------------------------------------------------- #
# 渠道（供应商档案 + 用途绑定）
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ChannelView:
    """渠道视图：供应商档案 + 用途绑定，不含密钥。"""

    id: str
    name: str
    vendor: str
    vendor_label: str
    mode: str
    mode_label: str
    purpose: str | None
    provider_kind: str | None
    provider_type: str
    capabilities: tuple[str, ...]
    models: tuple[str, ...]
    base_url: str | None
    enabled: bool
    priority: int
    has_key: bool


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _profile_vendor(profile: ProviderProfile, binding: ProviderBinding | None = None) -> str:
    """渠道对应的适配层厂商 id。

    落点与九厂商运行时一致：``ProviderBinding.model_settings_json.vendor_provider_id``
    是选择级的厂商，档案的 ``config_json.vendor`` 是连接级的显式声明；
    都没有时退回供应商类型（此时无法与适配层厂商一一对应，仅用于展示与排序）。
    """

    if binding is not None:
        vendor = str(_as_dict(binding.model_settings_json).get("vendor_provider_id") or "").strip()
        if vendor:
            return vendor
    config = _as_dict(profile.config_json)
    vendor = str(config.get("vendor") or "").strip()
    return vendor or profile.provider_type


def _profile_mode(profile: ProviderProfile, binding: ProviderBinding | None = None) -> str:
    if binding is not None:
        mode = str(_as_dict(binding.model_settings_json).get("vendor_mode_id") or "").strip()
        if mode:
            return mode
    config = _as_dict(profile.config_json)
    return str(config.get("mode") or "").strip()


def _profile_priority(profile: ProviderProfile, binding: ProviderBinding | None = None) -> int:
    if binding is not None:
        config = _as_dict(binding.config_json)
        if "priority" in config:
            return _as_int(config.get("priority"), DEFAULT_CHANNEL_PRIORITY)
    config = _as_dict(profile.config_json)
    return _as_int(config.get("priority"), DEFAULT_CHANNEL_PRIORITY)


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _profile_models(profile: ProviderProfile, binding: ProviderBinding | None = None) -> tuple[str, ...]:
    models: list[str] = []
    if binding is not None:
        selected = str(_as_dict(binding.model_settings_json).get("model") or "").strip()
        if selected:
            models.append(selected)
    for value in _as_dict(profile.default_models_json).values():
        text = str(value or "").strip()
        if text and text not in models:
            models.append(text)
    return tuple(models)


def _binding_enabled(profile: ProviderProfile, binding: ProviderBinding | None = None) -> bool:
    if not profile.enabled:
        return False
    if binding is None:
        return True
    config = _as_dict(binding.config_json)
    enabled = config.get("enabled")
    if enabled is None:
        return True
    return str(enabled).strip().lower() not in {"0", "false", "no", "off"}


def _vendor_labels(vendor: str, mode: str) -> tuple[str, str]:
    """取适配层里的厂商 / 模式文案；取不到就退回原值。"""

    found = get_mode(vendor, mode or None)
    if found is None:
        return (vendor, mode)
    vendor_profile, vendor_mode = found
    return (vendor_profile.label, vendor_mode.label)


def list_channels(session: Session) -> list[ChannelView]:
    """列出当前生效的供应商档案与用途绑定（不含密钥）。"""

    profiles = list(
        session.scalars(
            select(ProviderProfile)
            .where(ProviderProfile.archived_at.is_(None))
            .order_by(ProviderProfile.created_at, ProviderProfile.name)
        ).all()
    )
    bindings = list(session.scalars(select(ProviderBinding).order_by(ProviderBinding.purpose)).all())

    bindings_by_profile: dict[str, list[ProviderBinding]] = {}
    for binding in bindings:
        if binding.provider_profile_id:
            bindings_by_profile.setdefault(binding.provider_profile_id, []).append(binding)

    channels: list[ChannelView] = []
    for profile in profiles:
        profile_bindings = bindings_by_profile.get(profile.id, [])
        if not profile_bindings:
            vendor = _profile_vendor(profile)
            mode = _profile_mode(profile)
            vendor_label, mode_label = _vendor_labels(vendor, mode)
            channels.append(
                ChannelView(
                    id=profile.id,
                    name=profile.name,
                    vendor=vendor,
                    vendor_label=vendor_label,
                    mode=mode,
                    mode_label=mode_label,
                    purpose=None,
                    provider_kind=None,
                    provider_type=profile.provider_type,
                    capabilities=tuple(str(item) for item in profile.capabilities_json or []),
                    models=_profile_models(profile),
                    base_url=profile.base_url,
                    enabled=_binding_enabled(profile),
                    priority=_profile_priority(profile),
                    has_key=bool(profile.api_key),
                )
            )
            continue
        for binding in profile_bindings:
            vendor = _profile_vendor(profile, binding)
            mode = _profile_mode(profile, binding)
            vendor_label, mode_label = _vendor_labels(vendor, mode)
            channels.append(
                ChannelView(
                    id=profile.id,
                    name=profile.name,
                    vendor=vendor,
                    vendor_label=vendor_label,
                    mode=mode,
                    mode_label=mode_label,
                    purpose=binding.purpose,
                    provider_kind=binding.provider_kind,
                    provider_type=profile.provider_type,
                    capabilities=tuple(str(item) for item in profile.capabilities_json or []),
                    models=_profile_models(profile, binding),
                    base_url=profile.base_url,
                    enabled=_binding_enabled(profile, binding),
                    priority=_profile_priority(profile, binding),
                    has_key=bool(profile.api_key),
                )
            )
    return channels


def serialize_providers(channels: list[ChannelView]) -> list[dict[str, Any]]:
    """渠道 → 对外 JSON（不含密钥）。"""

    return [
        {
            "id": channel.id,
            "name": channel.name,
            "provider": channel.vendor,
            "provider_label": channel.vendor_label,
            "mode": channel.mode,
            "mode_label": channel.mode_label,
            "purpose": channel.purpose,
            "provider_kind": channel.provider_kind,
            "provider_type": channel.provider_type,
            "capabilities": list(channel.capabilities),
            "models": list(channel.models),
            "base_url": channel.base_url,
            "enabled": channel.enabled,
            "priority": channel.priority,
            "has_key": channel.has_key,
        }
        for channel in channels
    ]


# --------------------------------------------------------------------------- #
# 生图执行（共享供应商通道）
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class GenerationCommand:
    """一次生图请求的归一化入参。"""

    provider: str
    mode: str
    model: str
    prompt: str
    negative: str = ""
    negative_mode: str = "off"
    size: str = ""
    quality: str = ""
    count: int = 1
    response_format: str = ""
    seed: Any = ""
    optimizer: bool = False
    extra_body: dict[str, Any] | None = None
    reference_base64: str | None = None
    reference_type: str = "character"


@dataclass(frozen=True)
class GeneratedImage:
    """生成结果条目：``base64``（内嵌数据）或 ``url``（图片直链）。"""

    kind: Literal["base64", "url"]
    src: str


@dataclass(frozen=True)
class GenerationResult:
    """生图执行结果。"""

    images: tuple[GeneratedImage, ...]
    provider: str
    model: str
    duration_ms: int


def channel_size_for(aspect: str) -> str:
    """把适配层比例换算成共享通道能用的 ``宽x高``。"""

    text = str(aspect or "").strip()
    if _SIZE_RE.match(text):
        return text.lower().replace("×", "x")
    from productflow_backend.infrastructure.image.vendor.resolution import ratio_to_size

    resolved = ratio_to_size(text, 1024)
    if resolved is None:
        return "1024x1024"
    return f"{resolved['width']}x{resolved['height']}"


def _normalize_channel_size(size: str) -> str:
    """按平台的最大单边约束收敛尺寸，避免把超大图交给共享通道。"""

    from productflow_backend.config import normalize_image_generation_size

    try:
        return normalize_image_generation_size(size)
    except ValueError:
        return "1024x1024"


def _decode_reference_image(value: str) -> bytes:
    """参考图 → 原始字节。支持 data URL、http(s) 直链与裸 base64。"""

    text = str(value or "").strip()
    if not text:
        raise invalid_request("参考图为空", "invalid_reference_image")
    if text.startswith("data:"):
        _, _, payload = text.partition(",")
        return _decode_base64(payload)
    if text.lower().startswith(("http://", "https://")):
        return _download_reference_image(text)
    return _decode_base64(text)


def _decode_base64(payload: str) -> bytes:
    cleaned = re.sub(r"\s+", "", payload or "")
    try:
        raw = base64.b64decode(cleaned, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise invalid_request("参考图不是合法的 base64", "invalid_reference_image") from exc
    if len(raw) > MAX_BASE64_BYTES:
        raise invalid_request("参考图超过 15MB 上限", "invalid_reference_image")
    return raw


def _download_reference_image(url: str) -> bytes:
    import httpx

    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            response = client.get(url)
            response.raise_for_status()
            raw = response.content
    except httpx.HTTPError as exc:
        raise upstream_error("参考图下载失败") from exc
    if len(raw) > MAX_BASE64_BYTES:
        raise invalid_request("参考图超过 15MB 上限", "invalid_reference_image")
    return raw


def _tool_options(command: GenerationCommand) -> dict[str, Any] | None:
    """共享通道认识的透传参数。

    九厂商运行时（``VendorImageProvider``）从 ``tool_options`` 里读模型、比例、
    质量、种子、响应格式与负向提示词；OpenAI 兼容通道只取模型与质量，
    多余键会被各自忽略。
    """

    options: dict[str, Any] = {"model": command.model}
    if command.size:
        options["aspect"] = command.size
    if command.quality:
        options["quality"] = command.quality
    if command.response_format:
        options["response_format"] = command.response_format
    if command.seed not in (None, ""):
        options["seed"] = command.seed
    if command.optimizer:
        options["optimizer"] = True
    if command.negative:
        options["negative"] = command.negative
        options["negative_mode"] = command.negative_mode
    return options


def _run_shared_channel(command: GenerationCommand) -> list[GeneratedImage]:
    """走共享供应商通道（``infrastructure/image/factory``）执行一次生图。

    这里刻意不直接发 HTTP 请求：``/v1`` 与工作台 / 图片会话共用同一条供应商链路，
    失败语义（可重试 / 不可重试、unknown 保持 unknown）也共用同一套判定。

    通道当前绑定的实现（mock / OpenAI 兼容 / Responses / Gemini / 九厂商运行时）
    由平台配置决定；本函数只负责把 ``/v1`` 的归一化参数摆成通道认识的形状。
    """

    from productflow_backend.infrastructure.image.factory import get_image_provider

    provider = get_image_provider()
    size = _normalize_channel_size(channel_size_for(command.size))
    poster = PosterGenerationInput(
        copy_prompt_mode="copy",
        product_name=command.model,
        instruction=command.prompt,
        image_size=size,
        tool_options=_tool_options(command),
    )

    reference_path: Path | None = None
    try:
        if command.reference_base64:
            reference_path = _write_reference_file(command)
            poster = poster.model_copy(
                update={
                    "copy_prompt_mode": "image_edit",
                    "reference_images": [
                        ReferenceImageInput(
                            path=reference_path,
                            mime_type="image/png",
                            filename="reference.png",
                            role=command.reference_type,
                        )
                    ],
                }
            )
        kind = PosterKind.MAIN_IMAGE
        batch_generate = getattr(provider, "generate_poster_images", None)
        if callable(batch_generate):
            payloads = list(batch_generate(poster, kind, command.count))
        else:
            payloads = [provider.generate_poster_image(poster, kind) for _ in range(command.count)]
    finally:
        if reference_path is not None:
            reference_path.unlink(missing_ok=True)

    return [
        GeneratedImage(kind="base64", src=base64.b64encode(payload.bytes_data).decode("ascii"))
        for payload, _model_name in payloads
    ]


def _write_reference_file(command: GenerationCommand) -> Path:
    """把参考图写成临时文件，供共享通道按「参考图文件」语义读取。"""

    raw = _decode_reference_image(command.reference_base64 or "")
    suffix = ".png"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
        handle.write(raw)
        return Path(handle.name)


def execute_generation(command: GenerationCommand) -> GenerationResult:
    """执行一次生图；上游异常统一收敛成 502，不泄漏上游原始响应体。"""

    started = time.perf_counter()
    try:
        images = _run_shared_channel(command)
    except OpenApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise upstream_error("图片供应商请求失败，请稍后重试") from exc
    duration_ms = int((time.perf_counter() - started) * 1000)
    return GenerationResult(
        images=tuple(images),
        provider=command.provider,
        model=command.model,
        duration_ms=duration_ms,
    )


def to_response_items(images: tuple[GeneratedImage, ...], *, want_base64: bool) -> list[dict[str, str]]:
    """生成结果 → OpenAI ``data`` 数组。

    共享通道只产出字节，因此恒定返回 ``b64_json``——与归档 JS 版在「厂商返回 base64」
    时的行为一致（那里同样忽略调用方请求的 ``url``）。厂商直链要等 P1b 的九厂商
    运行时通道上线后才会出现。
    """

    items: list[dict[str, str]] = []
    for image in images:
        if image.kind == "base64":
            items.append({"b64_json": image.src})
        elif want_base64:
            items.append({"b64_json": image.src})
        else:
            items.append({"url": image.src})
    return items


__all__ = [
    "ALL_SCOPES",
    "ChannelView",
    "ERROR_TYPE_AUTHENTICATION",
    "ERROR_TYPE_INSUFFICIENT_QUOTA",
    "ERROR_TYPE_INVALID_REQUEST",
    "ERROR_TYPE_PERMISSION",
    "ERROR_TYPE_SERVER",
    "ERROR_TYPE_UPSTREAM",
    "GeneratedImage",
    "GenerationCommand",
    "GenerationResult",
    "MAX_BASE64_BYTES",
    "OpenApiError",
    "ResolvedModel",
    "SCOPE_IMAGES_GENERATE",
    "SCOPE_MODELS_READ",
    "SCOPE_PROVIDERS_READ",
    "SCOPE_USAGE_READ",
    "authentication_error",
    "channel_size_for",
    "execute_generation",
    "invalid_request",
    "list_channels",
    "list_models",
    "not_found",
    "parse_int_like_js",
    "permission_error",
    "quota_exceeded",
    "rank_model_hits",
    "resolve_aspect",
    "resolve_count",
    "resolve_model",
    "resolve_negative",
    "resolve_prompt",
    "resolve_quality",
    "resolve_response_format",
    "serialize_providers",
    "server_error",
    "to_response_items",
    "upstream_error",
]
