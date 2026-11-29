"""九厂商适配层的 ImageProvider 实现。

把 ``infrastructure/image/vendor`` 产出的请求体 / URL / 请求头 / 图片列表
接到既有的 ``ImageProvider`` 契约上：

.. code-block:: text

    PosterGenerationInput
      → 厂商配置（比例 / 清晰度 / 质量 / seed / 张数，按 mode 能力换算）
      → build_context → build_payload → build_url / build_headers
      → httpx 请求上游
      → extract_items → ImageItem
      → 字节（base64 直解；URL 走 SSRF 防护的二次下载）

安全说明：归档的 JS 版把上游返回的图片 URL 直接交给浏览器渲染，服务端不参与，
因此没有 SSRF 面。这里必须自己把 URL 拉回服务端，所以补了一层防护：协议白名单 +
私网 IP 段拒绝 + DNS 解析后二次校验 + 重定向逐跳复检 + 体积上限。
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import logging
import re
import socket
from collections.abc import Callable, Mapping, Sequence
from math import gcd
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from productflow_backend.application.contracts import PosterGenerationInput
from productflow_backend.application.language_policy import image_visible_text_requirements
from productflow_backend.config import get_runtime_settings
from productflow_backend.domain.enums import PosterKind
from productflow_backend.infrastructure.image.base import (
    GeneratedImagePayload,
    ImageProvider,
    image_dimensions_from_bytes,
)
from productflow_backend.infrastructure.image.vendor import (
    VendorContext,
    VendorMode,
    build_context,
    build_headers,
    build_payload,
    build_url,
    extract_items,
    get_mode,
    mode_capabilities,
    pick_error_message,
    size_to_ratio,
    tier_to_long_side,
)
from productflow_backend.infrastructure.prompts import render_prompt_template
from productflow_backend.infrastructure.provider_config import (
    ResolvedImageProviderConfig,
    resolve_image_provider_config,
)

logger = logging.getLogger(__name__)

# 既有 provider 的失败文案约定：上游原文只进日志，不透给用户
VENDOR_REQUEST_FAILURE_MESSAGE = "图片供应商请求失败，请检查供应商配置后重试"
VENDOR_MISSING_OUTPUT_MESSAGE = "图片供应商没有返回图片结果，请稍后重试"

VENDOR_REQUEST_TIMEOUT_SECONDS = 120.0
VENDOR_MAX_IMAGE_BYTES = 20 * 1024 * 1024
VENDOR_MAX_REDIRECTS = 3
VENDOR_ALLOWED_URL_SCHEMES = ("http", "https")
VENDOR_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".home", ".lan")

# 传输层签名：(url, headers, body, timeout) → 上游 JSON
VendorTransport = Callable[[str, Mapping[str, str], Mapping[str, Any], float], Any]
# 图片下载签名：(url) → (字节, mime)
ImageFetcher = Callable[[str], tuple[bytes, str]]
# DNS 解析签名：(host, port) → IP 列表
HostResolver = Callable[[str, int], list[str]]

_SIZE_RE = re.compile(r"^(\d+)\s*x\s*(\d+)$")

# 请求体模板占位符：{{model}} {{prompt}} ...
_TEMPLATE_PLACEHOLDER_RE = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")
# JSON 字符串字面量（用于判断占位符是否落在字符串内部）
_JSON_STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"')


class VendorUpstreamError(RuntimeError):
    """上游返回了错误（保留上游文案，仅用于日志）。"""


class VendorImageFetchError(RuntimeError):
    """图片 URL 下载失败（含 SSRF 拦截）。"""


# --------------------------------------------------------------------------- #
# 比例 / 清晰度映射
# --------------------------------------------------------------------------- #


def _positive_int(value: str | None) -> int:
    try:
        number = int(str(value or "").strip())
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def aspect_ratio_of(value: str | None) -> str:
    """把各种比例 / 尺寸写法归一成约分后的 ``w:h``。

    ``1024x1536`` → ``2:3``；``1024*1536`` → ``2:3``；``2:3`` → ``2:3``。
    """
    text = str(value or "").strip().lower()
    if not text:
        return ""
    if ":" in text:
        left, _, right = text.partition(":")
        left_number = _positive_int(left)
        right_number = _positive_int(right)
        if left_number and right_number:
            divisor = gcd(left_number, right_number)
            return f"{left_number // divisor}:{right_number // divisor}"
        return text
    return size_to_ratio(text.replace("*", "x"))


def resolve_aspect_value(allowed: Sequence[str], requested_size: str | None) -> str:
    """把 ProductFlow 的尺寸映射成厂商允许的比例 / 尺寸写法。

    厂商的比例取值有三种写法（``1:1`` / ``1024x1024`` / ``1024*1024``），
    不能把 ``aspect_ratio`` 直接塞进去。优先级：

    1. 精确尺寸（``1024x1024``）
    2. 星号尺寸（``1024*1024``）
    3. 等价比例（``1024x1536`` → ``2:3``）
    4. 兜底取第一个可选值
    """
    if not allowed:
        return str(requested_size or "")
    requested = str(requested_size or "").strip()
    lowered = requested.lower()
    for candidate in allowed:
        if candidate.lower() == lowered:
            return candidate
    star = lowered.replace("x", "*")
    for candidate in allowed:
        if candidate.lower() == star:
            return candidate
    ratio = aspect_ratio_of(requested)
    if ratio:
        for candidate in allowed:
            if aspect_ratio_of(candidate) == ratio:
                return candidate
    return allowed[0]


def long_side_of(size: str | None) -> int:
    """取尺寸的长边像素（``1024x1536`` → 1536）；比例写法返回 0。"""
    text = str(size or "").strip().lower().replace("*", "x")
    if ":" in text:
        return 0
    match = _SIZE_RE.match(text)
    if not match:
        return 0
    return max(int(match.group(1)), int(match.group(2)))


def resolve_resolution_value(allowed_tiers: Sequence[str], requested_size: str | None) -> str:
    """把尺寸映射到厂商的清晰度档位（``1K`` / ``1.5K`` / ``2K`` / ``4K``）。

    取长边最接近的档位；厂商没有声明档位时返回空串。
    """
    if not allowed_tiers:
        return ""
    long_side = long_side_of(requested_size)
    if long_side <= 0:
        return ""
    best = ""
    best_distance: int | None = None
    for tier in allowed_tiers:
        tier_long_side = tier_to_long_side(tier)
        if tier_long_side <= 0:
            continue
        distance = abs(tier_long_side - long_side)
        if best_distance is None or distance < best_distance:
            best = tier
            best_distance = distance
    return best


# --------------------------------------------------------------------------- #
# SSRF 防护
# --------------------------------------------------------------------------- #


def is_public_ip(ip_text: str) -> bool:
    """判断 IP 是否为公网地址。

    私网 / 回环 / 链路本地 / 保留 / 组播地址一律视为不可信。
    """
    try:
        address = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        mapped = address.ipv4_mapped
        if mapped is not None:
            return is_public_ip(str(mapped))
    if (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    ):
        return False
    return bool(address.is_global)


def resolve_host_ips(host: str, port: int) -> list[str]:
    """默认 DNS 解析：返回主机名解析出的全部 IP。"""
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, ValueError):
        return []
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            ips.append(sockaddr[0])
    return ips


def _ip_literal(host: str) -> str | None:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return None
    return host


def assert_public_url(url: str, resolver: HostResolver = resolve_host_ips) -> None:
    """SSRF 防护：协议白名单 + 私网 IP 段拒绝 + DNS 解析后二次校验。

    解析不出任何 IP 时按不可信处理（失败即拒绝）。
    """
    parsed = urlparse(str(url or ""))
    scheme = parsed.scheme.lower()
    if scheme not in VENDOR_ALLOWED_URL_SCHEMES:
        raise VendorImageFetchError("图片地址协议不被允许")
    host = parsed.hostname
    if not host:
        raise VendorImageFetchError("图片地址缺少主机名")
    lowered = host.lower()
    if lowered == "localhost" or lowered.endswith(VENDOR_BLOCKED_HOST_SUFFIXES):
        raise VendorImageFetchError("图片地址指向内网主机")
    port = parsed.port or (443 if scheme == "https" else 80)
    literal = _ip_literal(host)
    if literal is not None:
        addresses = [literal]
    else:
        addresses = resolver(host, port)
        if not addresses:
            raise VendorImageFetchError("图片地址域名解析失败")
    for address in addresses:
        if not is_public_ip(address):
            raise VendorImageFetchError("图片地址指向内网或保留地址")


def fetch_image_bytes(
    url: str,
    *,
    resolver: HostResolver = resolve_host_ips,
    max_bytes: int = VENDOR_MAX_IMAGE_BYTES,
    timeout: float = VENDOR_REQUEST_TIMEOUT_SECONDS,
    max_redirects: int = VENDOR_MAX_REDIRECTS,
) -> tuple[bytes, str]:
    """把上游返回的图片 URL 拉回服务端。

    每一次重定向都重新做一次 SSRF 校验；下载体积有上限。
    """
    current = str(url or "")
    for _ in range(max_redirects + 1):
        assert_public_url(current, resolver=resolver)
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            with client.stream("GET", current) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        raise VendorImageFetchError("图片地址重定向缺少目标")
                    current = urljoin(current, location)
                    continue
                if response.status_code >= 400:
                    raise VendorImageFetchError(f"图片下载失败 HTTP {response.status_code}")
                mime = response.headers.get("content-type", "").split(";")[0].strip() or "image/png"
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise VendorImageFetchError("图片体积超过上限")
                    chunks.append(chunk)
                return b"".join(chunks), mime
    raise VendorImageFetchError("图片地址重定向次数过多")


def decode_base64_image(src: str) -> tuple[bytes, str]:
    """解码 base64 图片（允许带 ``data:<mime>;base64,`` 前缀）。"""
    payload = str(src or "")
    mime = "image/png"
    if payload.startswith("data:"):
        header, _, payload = payload.partition(",")
        mime = header[len("data:") :].split(";")[0] or "image/png"
    try:
        return base64.b64decode(payload), mime
    except (binascii.Error, ValueError) as exc:
        raise VendorImageFetchError("上游返回的图片不是合法 base64") from exc


def placeholders_inside_json_strings(template: str) -> set[str]:
    """找出落在 JSON 字符串字面量内部的占位符名称。

    自定义模板模式是「原始字符串替换」，多行提示词会直接把模板 JSON 打破。
    只对位于字符串内部的占位符做转义即可修好，字符串外的占位符（如 ``{{n}}``）
    保持原样。
    """
    names: set[str] = set()
    for match in _JSON_STRING_RE.finditer(str(template or "")):
        names.update(_TEMPLATE_PLACEHOLDER_RE.findall(match.group(0)))
    return names


def escape_json_string(value: str) -> str:
    """把字符串转义成 JSON 字符串字面量的内容（不含首尾引号）。"""
    return json.dumps(str(value), ensure_ascii=False)[1:-1]


def _decode_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def default_vendor_transport(
    url: str,
    headers: Mapping[str, str],
    body: Mapping[str, Any],
    timeout: float,
) -> Any:
    """默认传输层：POST 请求上游并返回解析后的 JSON。"""
    with httpx.Client(timeout=timeout) as client:
        response = client.post(url, headers=dict(headers), json=dict(body))
    payload = _decode_json(response)
    if response.status_code >= 400:
        raise VendorUpstreamError(pick_error_message(payload, response.text))
    return payload


# --------------------------------------------------------------------------- #
# Provider
# --------------------------------------------------------------------------- #


class VendorImageProvider(ImageProvider):
    """九厂商适配层的图片生成器。

    通道配置来自 ``ResolvedImageProviderConfig``（provider_kind == "vendor"）。
    """

    provider_name = "vendor"
    prompt_version = "vendor-v1"

    def __init__(
        self,
        provider_config: ResolvedImageProviderConfig | None = None,
        *,
        transport: VendorTransport | None = None,
        image_fetcher: ImageFetcher | None = None,
        resolver: HostResolver | None = None,
        timeout_seconds: float = VENDOR_REQUEST_TIMEOUT_SECONDS,
        max_image_bytes: int = VENDOR_MAX_IMAGE_BYTES,
    ) -> None:
        self.provider_config = provider_config or resolve_image_provider_config()
        self.transport = transport or default_vendor_transport
        self.resolver = resolver or resolve_host_ips
        self.image_fetcher = image_fetcher or self._fetch_image
        self.timeout_seconds = timeout_seconds
        self.max_image_bytes = max_image_bytes

    # ---------------- ImageProvider 契约 ---------------- #

    def generate_poster_image(
        self,
        poster: PosterGenerationInput,
        kind: PosterKind,
    ) -> tuple[GeneratedImagePayload, str]:
        return self.generate_poster_images(poster=poster, kind=kind, count=1)[0]

    def generate_poster_images(
        self,
        poster: PosterGenerationInput,
        kind: PosterKind,
        count: int,
    ) -> list[tuple[GeneratedImagePayload, str]]:
        if count <= 0:
            return []
        _, mode = self._resolve_mode()
        model = self._effective_model(poster, mode)
        capabilities = mode_capabilities(mode, model)
        settings = get_runtime_settings()
        size = self._target_size(poster, kind, settings)
        options = poster.tool_options or {}

        aspect = (
            self.provider_config.vendor_aspect
            or _option_text(options, "aspect")
            or resolve_aspect_value(capabilities["aspect"], size)
        )
        resolution = (
            self.provider_config.vendor_resolution
            or _option_text(options, "resolution")
            or resolve_resolution_value(mode.resolutions, size)
        )
        quality = self._resolve_quality(options, capabilities)
        seed = self.provider_config.vendor_seed
        if seed is None:
            seed = _option_text(options, "seed")
        max_n = int(capabilities.get("max_n") or 9)
        request_count = max(1, min(count, max_n))
        # 通道配置了单次最大张数时再夹一层（未配置则不额外限制）
        if self.provider_config.vendor_count:
            request_count = min(request_count, max(1, self.provider_config.vendor_count))

        prompt = self._build_prompt(poster, kind, size, settings)
        negative, negative_mode = self._resolve_negative(poster)
        if negative and negative_mode == "inline":
            # inline 模式由调用方拼接负向提示词
            prompt = f"{prompt}\nAvoid: {negative}"
            negative = ""

        body_template = (
            self.provider_config.vendor_body_template
            or str((mode.defaults or {}).get("bodyTemplate") or "")
        )
        resp_path = (
            self.provider_config.vendor_resp_path
            or str((mode.defaults or {}).get("respPath") or "data[].url")
        )
        # 自定义模板是原始字符串替换，落在 JSON 字符串里的占位符需要先转义
        template_names = placeholders_inside_json_strings(body_template)

        def template_value(name: str, value: str) -> str:
            return escape_json_string(value) if name in template_names else value

        reference = self._resolve_reference(poster)
        if reference is not None:
            reference = {
                "type": reference["type"],
                "base64": template_value("refBase64", reference["base64"]),
            }

        context = build_context(
            {
                "config": {
                    "model": template_value("model", model),
                    "aspect": template_value("aspect", aspect),
                    "resolution": resolution,
                    "n": request_count,
                    "quality": template_value("quality", quality),
                    "responseFormat": (
                        _option_text(options, "response_format")
                        or _option_text(options, "responseFormat")
                        or str((mode.defaults or {}).get("responseFormat") or "")
                    ),
                    "optimizer": bool(
                        options.get("optimizer", (mode.defaults or {}).get("optimizer", False))
                    ),
                    "seed": template_value("seed", str(seed)) if seed is not None else "",
                    "bodyTemplate": body_template,
                    "respPath": resp_path,
                },
                "prompt": template_value("prompt", prompt),
                "negative": template_value("negative", negative),
                "negativeMode": negative_mode,
                "ref": reference,
            },
            mode,
        )

        body = self._build_body(mode, context)
        channel = self._channel_config(mode, model)
        url = build_url(channel)
        headers = build_headers(channel, self.provider_config.api_key or "")
        payload = self._request(url, headers, body)
        items = extract_items(mode, payload, context)
        if not items:
            raise RuntimeError(VENDOR_MISSING_OUTPUT_MESSAGE)

        results: list[tuple[GeneratedImagePayload, str]] = []
        # 实际拿到多少张取决于上游（n 被 max_n 夹住），返回实际数量由调用方判断
        for index, item in enumerate(items[:request_count], start=1):
            data, mime = self._item_bytes(item)
            dimensions = image_dimensions_from_bytes(data)
            width, height = dimensions if dimensions else self._fallback_size(size)
            results.append(
                (
                    GeneratedImagePayload(
                        kind=kind,
                        bytes_data=data,
                        mime_type=mime,
                        width=width,
                        height=height,
                        variant_label=f"v{index}",
                        provider_output_json={
                            # 只留请求体字段名，不落库提示词原文（与既有 provider 一致）
                            "vendor_request_fields": sorted(body.keys()),
                            "_productflow": {
                                "provider_id": self.provider_config.vendor_provider_id,
                                "mode_id": self.provider_config.vendor_mode_id,
                                "model": model,
                                "aspect": aspect,
                                "resolution": resolution,
                                "quality": quality,
                                "image_count": request_count,
                            },
                        },
                    ),
                    model,
                )
            )
        return results

    # ---------------- 内部实现 ---------------- #

    def _resolve_mode(self) -> tuple[Any, VendorMode]:
        provider_id = self.provider_config.vendor_provider_id
        mode_id = self.provider_config.vendor_mode_id
        if not provider_id or not mode_id:
            raise RuntimeError("九厂商图片通道缺少厂商或模式标识")
        found = get_mode(provider_id, mode_id)
        if found is None:
            raise RuntimeError(f"未知的九厂商图片模式：{provider_id}/{mode_id}")
        return found

    def _effective_model(self, poster: PosterGenerationInput, mode: VendorMode) -> str:
        options = poster.tool_options or {}
        return (
            _option_text(options, "model")
            or self.provider_config.model
            or str((mode.defaults or {}).get("model") or "")
        )

    def _resolve_quality(
        self,
        options: Mapping[str, Any],
        capabilities: Mapping[str, Any],
    ) -> str:
        """质量取值必须落在该模型的能力矩阵内，否则丢弃（避免上游直接拒绝）。"""
        allowed = list(capabilities.get("quality") or [])
        quality = self.provider_config.vendor_quality or _option_text(options, "quality")
        if not quality:
            return ""
        if allowed and quality not in allowed:
            logger.warning("九厂商图片质量不被该模型支持，已忽略：quality=%s", quality)
            return ""
        return quality

    def _resolve_negative(self, poster: PosterGenerationInput) -> tuple[str, str]:
        options = poster.tool_options or {}
        negative = _option_text(options, "negative") or _option_text(options, "negative_prompt")
        negative_mode = (
            _option_text(options, "negative_mode")
            or ("field" if negative else "off")
        )
        return negative, negative_mode

    def _resolve_reference(self, poster: PosterGenerationInput) -> dict[str, str] | None:
        """参考图：厂商只接受 base64，这里统一转成不带前缀的 base64。"""
        reference = poster.reference_images[0] if poster.reference_images else None
        if reference is not None:
            data = reference.path.read_bytes()
            return {
                "type": reference.role or "character",
                "base64": base64.b64encode(data).decode("ascii"),
            }
        if poster.source_image is not None:
            data = poster.source_image.read_bytes()
            return {"type": "character", "base64": base64.b64encode(data).decode("ascii")}
        return None

    def _channel_config(self, mode: VendorMode, model: str) -> dict[str, Any]:
        defaults = mode.defaults or {}
        config = self.provider_config
        return {
            "baseUrl": config.base_url or str(defaults.get("baseUrl") or ""),
            "path": config.vendor_path if config.vendor_path is not None else str(defaults.get("path") or ""),
            "authHeader": (
                config.vendor_auth_header
                if config.vendor_auth_header is not None
                else str(defaults.get("authHeader") or "")
            ),
            "authPrefix": (
                config.vendor_auth_prefix
                if config.vendor_auth_prefix is not None
                else str(defaults.get("authPrefix") or "")
            ),
            "model": model,
        }

    def _build_body(self, mode: VendorMode, context: VendorContext) -> dict[str, Any]:
        try:
            return build_payload(mode, context, self.provider_config.vendor_extra_json or "")
        except ValueError as exc:
            # 请求体模板 / 附加参数解析失败：只进日志，不把原文透给用户
            logger.error("九厂商图片请求体构造失败：error=%s", exc)
            raise RuntimeError(VENDOR_REQUEST_FAILURE_MESSAGE) from exc

    def _request(
        self,
        url: str,
        headers: Mapping[str, str],
        body: Mapping[str, Any],
    ) -> Any:
        try:
            return self.transport(url, headers, body, self.timeout_seconds)
        except VendorUpstreamError as exc:
            logger.error("九厂商图片上游返回错误：upstream_message=%s", exc)
            raise RuntimeError(VENDOR_REQUEST_FAILURE_MESSAGE) from exc
        except httpx.HTTPError as exc:
            logger.error("九厂商图片请求异常：error_class=%s", type(exc).__name__)
            raise RuntimeError(VENDOR_REQUEST_FAILURE_MESSAGE) from exc

    def _item_bytes(self, item: Any) -> tuple[bytes, str]:
        src = str(getattr(item, "src", "") or "")
        item_type = str(getattr(item, "type", "") or "")
        if item_type == "base64" or src.startswith("data:"):
            try:
                return decode_base64_image(src)
            except VendorImageFetchError as exc:
                logger.error("九厂商图片 base64 解码失败：error=%s", exc)
                raise RuntimeError(VENDOR_REQUEST_FAILURE_MESSAGE) from exc
        try:
            return self.image_fetcher(src)
        except VendorImageFetchError as exc:
            logger.error("九厂商图片下载失败：error=%s", exc)
            raise RuntimeError(VENDOR_REQUEST_FAILURE_MESSAGE) from exc
        except httpx.HTTPError as exc:
            logger.error("九厂商图片下载异常：error_class=%s", type(exc).__name__)
            raise RuntimeError(VENDOR_REQUEST_FAILURE_MESSAGE) from exc

    def _fetch_image(self, url: str) -> tuple[bytes, str]:
        return fetch_image_bytes(
            url,
            resolver=self.resolver,
            max_bytes=self.max_image_bytes,
            timeout=self.timeout_seconds,
        )

    def _target_size(self, poster: PosterGenerationInput, kind: PosterKind, settings: Any) -> str:
        if poster.image_size:
            return poster.image_size
        if kind == PosterKind.MAIN_IMAGE:
            return settings.image_main_image_size
        return settings.image_promo_poster_size

    def _fallback_size(self, size: str) -> tuple[int, int]:
        match = _SIZE_RE.match(str(size or "").strip().lower().replace("*", "x"))
        if not match:
            return 1024, 1024
        return int(match.group(1)), int(match.group(2))

    def _build_prompt(
        self,
        poster: PosterGenerationInput,
        kind: PosterKind,
        size: str,
        settings: Any,
    ) -> str:
        """与既有图片 provider 保持同一套提示词模板（模板可在后台配置里改）。"""
        copy_mode = poster.copy_prompt_mode == "copy"
        template = (
            settings.prompt_poster_image_template
            if copy_mode
            else settings.prompt_poster_image_edit_template
        )
        has_reference = bool(poster.reference_images) or poster.source_image is not None
        return render_prompt_template(
            template,
            {
                "product_name": poster.product_name,
                "category": poster.category or "",
                "price": poster.price or "",
                "source_note": poster.source_note or "",
                "instruction": poster.instruction or "Free image generation.",
                "context_block": self._build_context_block(poster),
                "reference_policy": settings.prompt_poster_image_reference_policy if has_reference else "",
                "visible_text_language_hint": poster.visible_text_language_hint or "",
                "size": size,
                "kind": kind.value,
                "kind_label": "main image" if kind == PosterKind.MAIN_IMAGE else "promotional poster",
                "kind_requirements": image_visible_text_requirements(
                    kind, visible_text_language_hint=poster.visible_text_language_hint
                ),
            },
        )

    def _build_context_block(self, poster: PosterGenerationInput) -> str:
        lines: list[str] = []
        if poster.product_name:
            lines.append(f"- Subject: {poster.product_name}")
        if poster.category:
            lines.append(f"- Category/type: {poster.category}")
        if poster.price:
            lines.append(f"- Price: {poster.price}")
        if poster.source_note:
            lines.append(f"- Additional notes: {poster.source_note}")
        if poster.copy_prompt_mode == "copy" and poster.structured_copy_context:
            lines.append(
                "- Available copy text (use only when visible text is requested or clearly useful; "
                "do not render field names, labels, or context notes):\n"
                f"{poster.structured_copy_context}"
            )
        if poster.reference_images or poster.source_image is not None:
            reference_paths = {str(reference.path.resolve()) for reference in poster.reference_images}
            if poster.source_image is not None:
                reference_paths.add(str(poster.source_image.resolve()))
            lines.append(f"- Reference image count: {len(reference_paths)}")
            if poster.source_image is not None:
                lines.append("- Source product image: input image 1")
            reference_labels = [
                f"{reference.label or reference.filename} (role: {reference.role or 'reference'})"
                for reference in poster.reference_images
            ]
            if reference_labels:
                lines.append(f"- Reference images: {', '.join(reference_labels)}")
        return "\n".join(lines) if lines else "- No explicit upstream context."


def _option_text(options: Mapping[str, Any], key: str) -> str:
    value = options.get(key)
    if value is None:
        return ""
    return str(value).strip()
