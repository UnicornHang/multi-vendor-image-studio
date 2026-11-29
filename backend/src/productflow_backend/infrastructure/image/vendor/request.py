"""请求构造：请求体、URL、请求头与错误信息。

移植自 ``legacy/vue-node/server/src/adapters/index.js`` 的
``buildPayload`` / ``buildUrl`` / ``buildHeaders`` / ``pickErrorMessage``，
以及 ``legacy/vue-node/shared/adapters/profiles.js`` 里各模式的 ``build``。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from productflow_backend.infrastructure.image.vendor.resolution import (
    ratio_to_size,
    seedream_size,
    tier_to_long_side,
)

if TYPE_CHECKING:
    from productflow_backend.infrastructure.image.vendor.context import VendorContext
    from productflow_backend.infrastructure.image.vendor.profiles import VendorMode

# gpt-image-* 系列不接受 response_format 字段
_GPT_IMAGE_RE = re.compile(r"^gpt-image", re.IGNORECASE)

# encodeURIComponent 不转义的字符集
_URI_COMPONENT_SAFE = "-_.!~*'()"


def _js_number(value: Any) -> int | float | None:
    """等价于 JS 的 ``Number(value)``；无法解析时返回 ``None``（对应 NaN → null）。"""
    if value is None:
        return 0
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    if not text:
        return 0
    try:
        return int(text)
    except ValueError:
        pass
    try:
        number = float(text)
    except ValueError:
        return None
    return int(number) if number.is_integer() else number


def _has_seed(seed: Any) -> bool:
    """JS：``seed !== null && seed !== undefined && seed !== ""``。"""
    return seed is not None and seed != ""


def _apply_seed(body: dict[str, Any], seed: Any) -> None:
    if _has_seed(seed):
        body["seed"] = _js_number(seed)


# --------------------------------------------------------------------------- #
# 各厂商请求体
# --------------------------------------------------------------------------- #


def openai_compatible_build(ctx: VendorContext) -> dict[str, Any]:
    """OpenAI 兼容协议的公共请求体（SiliconFlow / 智谱 / OpenAI 等共用）。"""
    body: dict[str, Any] = {"model": ctx.model, "prompt": ctx.prompt, "n": ctx.n}
    if ctx.aspect and ctx.aspect != "auto":
        body["size"] = ctx.aspect
    if ctx.quality:
        body["quality"] = ctx.quality
    # gpt-image-1 只返回 b64_json，不接受 response_format 字段
    if not _GPT_IMAGE_RE.match(ctx.model or ""):
        body["response_format"] = ctx.responseFormat
    _apply_seed(body, ctx.seed)
    return body


def minimax_build(ctx: VendorContext) -> dict[str, Any]:
    """MiniMax：宽高与 aspect_ratio 二选一，参考图走 subject_reference。"""
    body: dict[str, Any] = {
        "model": ctx.model,
        "prompt": ctx.prompt,
        "response_format": ctx.responseFormat,
        "n": ctx.n,
        "prompt_optimizer": bool(ctx.optimizer),
    }
    # width/height 与 aspect_ratio 不能同时传：官方文档说明 aspect_ratio 优先级更高，会覆盖宽高
    size = (
        ratio_to_size(ctx.aspect, tier_to_long_side(ctx.resolution))
        if ctx.resolution
        else None
    )
    if size:
        body["width"] = size["width"]
        body["height"] = size["height"]
    else:
        body["aspect_ratio"] = ctx.aspect
    _apply_seed(body, ctx.seed)
    if ctx.negative:
        body["negative_prompt"] = ctx.negative
    if ctx.ref:
        body["subject_reference"] = [{"type": ctx.ref.type, "image_file": ctx.ref.base64}]
    return body


def ark_build(ctx: VendorContext) -> dict[str, Any]:
    """火山方舟（豆包 Seedream）：size 走「档位 × 比例」换算，不与档位混用。"""
    body: dict[str, Any] = {
        "model": ctx.model,
        "prompt": ctx.prompt,
        "n": ctx.n,
        "response_format": ctx.responseFormat,
    }
    # size 传具体宽高（档位 × 比例换算），两者不能混用
    body["size"] = (
        seedream_size(ctx.aspect, ctx.resolution)
        if ctx.resolution
        else seedream_size(ctx.aspect, "2K")
    )
    if ctx.quality:
        body["quality"] = ctx.quality
    _apply_seed(body, ctx.seed)
    return body


def dashscope_build(ctx: VendorContext) -> dict[str, Any]:
    """阿里百炼（通义万相）：``input.prompt`` + ``parameters``。"""
    parameters: dict[str, Any] = {"size": ctx.aspect, "n": ctx.n}
    _apply_seed(parameters, ctx.seed)
    if ctx.negative:
        parameters["negative_prompt"] = ctx.negative
    return {"model": ctx.model, "input": {"prompt": ctx.prompt}, "parameters": parameters}


def stability_build(ctx: VendorContext) -> dict[str, Any]:
    """Stability AI：比例走 aspect_ratio，负向提示词走 negative_prompt。"""
    body: dict[str, Any] = {
        "prompt": ctx.prompt,
        "aspect_ratio": ctx.aspect,
        "output_format": "png",
    }
    _apply_seed(body, ctx.seed)
    if ctx.negative:
        body["negative_prompt"] = ctx.negative
    return body


def imagen_build(ctx: VendorContext) -> dict[str, Any]:
    """Gemini Imagen：清晰度写 ``parameters.sampleImageSize``，负向写 ``negativePrompt``。"""
    parameters: dict[str, Any] = {"sampleCount": ctx.n, "aspectRatio": ctx.aspect}
    if ctx.resolution:
        parameters["sampleImageSize"] = ctx.resolution
    if ctx.negative:
        parameters["negativePrompt"] = ctx.negative
    return {"instances": [{"prompt": ctx.prompt}], "parameters": parameters}


def gemini_image_build(ctx: VendorContext) -> dict[str, Any]:
    """Gemini 图像模型：``generationConfig`` + ``contents``。"""
    generation_config: dict[str, Any] = {"responseModalities": ["IMAGE"]}
    if ctx.aspect:
        generation_config["imageConfig"] = {"aspectRatio": ctx.aspect}
    return {
        "contents": [{"role": "user", "parts": [{"text": ctx.prompt}]}],
        "generationConfig": generation_config,
    }


def custom_build(ctx: VendorContext) -> dict[str, Any]:
    """自定义模板：替换 ``{{model}}`` 等占位符后解析成 JSON。"""
    variables: dict[str, Any] = {
        "model": ctx.model,
        "prompt": ctx.prompt,
        "negative": ctx.negative or "",
        "aspect": ctx.aspect,
        "n": ctx.n,
        "seed": ctx.seed if _has_seed(ctx.seed) else "",
        "quality": ctx.quality or "",
        "refBase64": ctx.ref.base64 if ctx.ref else "",
    }
    template = ctx.bodyTemplate or "{}"
    for key, value in variables.items():
        template = template.replace("{{" + key + "}}", str(value))
    try:
        return json.loads(template)
    except json.JSONDecodeError as exc:
        raise ValueError(f"请求体模板解析失败：{exc}") from exc


# --------------------------------------------------------------------------- #
# URL / 请求头 / 附加参数
# --------------------------------------------------------------------------- #


def build_payload(
    mode: VendorMode,
    ctx: VendorContext,
    extra_json: str = "",
) -> dict[str, Any]:
    """请求体：适配层产出 + 附加自定义参数合并。"""
    payload = dict(mode.build(ctx))
    extra = str(extra_json or "").strip()
    if extra:
        try:
            extra_obj = json.loads(extra)
        except json.JSONDecodeError as exc:
            raise ValueError(f"附加参数 JSON 解析失败：{exc}") from exc
        if isinstance(extra_obj, dict):
            payload.update(extra_obj)
    return payload


def build_url(config: Mapping[str, Any]) -> str:
    """完整请求 URL（``{model}`` 占位符替换成 URL 编码后的模型名）。"""
    base = str(config.get("baseUrl") or "").rstrip("/")
    path = str(config.get("path") or "").strip()
    if not path.startswith("/"):
        path = "/" + path
    model = quote(str(config.get("model") or ""), safe=_URI_COMPONENT_SAFE)
    return base + path.replace("{model}", model)


def build_headers(config: Mapping[str, Any], api_key: str = "") -> dict[str, str]:
    """请求头：鉴权头 + JSON。"""
    headers = {"Content-Type": "application/json"}
    auth_header = config.get("authHeader")
    if auth_header:
        headers[str(auth_header)] = str(config.get("authPrefix") or "") + str(api_key or "")
    return headers


def pick_error_message(json_body: Any, text: str = "") -> str:
    """从厂商返回体里找一条可读的错误信息（兼容各家不同的错误结构）。"""
    payload = json_body if isinstance(json_body, Mapping) else {}

    error = payload.get("error")
    if isinstance(error, Mapping):
        message = error.get("message")
        if message:
            return str(message)

    base_resp = payload.get("base_resp")
    if isinstance(base_resp, Mapping):
        status_msg = base_resp.get("status_msg")
        if status_msg:
            return str(status_msg)

    message = payload.get("message")
    if message:
        return str(message)

    if isinstance(error, Mapping):
        nested = error.get("error")
        if isinstance(nested, Mapping):
            nested_message = nested.get("message")
            if nested_message:
                return str(nested_message)

    return str(text or "")[:400]
