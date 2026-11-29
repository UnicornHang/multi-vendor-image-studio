"""统一模型注册表与能力矩阵。

移植自 ``legacy/vue-node/server/src/adapters/registry.js``。

把各厂商 profile 里散落的 models 收敛成一份跨厂商的模型目录，
每个条目带一份「能力矩阵」，调用方据此校验参数，而不是靠猜。

与 JS 原版的唯一差异：``quality`` / ``response_format`` 返回的是**取值**而不是文案。

JS 原版写的是 ``qualities.map((q) => q[1])`` / ``responseFormats.map((r) => r[1])``，
取到的是文案（如 ``"standard（DALL·E 3）"``）。但选项数组的约定是 ``[取值, 文案]``，
能力矩阵要用于校验用户传入的值（``caps.quality.includes(body.quality)``），
取文案会导致 ``quality="standard"`` 被误判为不支持。

JS 里 ``server/src/services/agent.js`` 的 ``buildConstraints`` 用的是 ``q[0]`` / ``r[0]``，
与此处一致。
"""

from __future__ import annotations

import math
import re
from typing import Any

from productflow_backend.infrastructure.image.vendor.profiles import PROFILES, VendorMode

# 固定时间戳：模型条目需要稳定的 created 字段
BASE_CREATED = 1735689600  # 2025-01-01

# 尺寸写法：``1536x1024`` / ``1536×1024``
_SIZE_RE = re.compile(r"^(\d+)\s*[x×]\s*(\d+)$", re.IGNORECASE)


def mode_capabilities(mode: VendorMode, model: str | None = None) -> dict[str, Any]:
    """某个 mode 下，指定模型的能力（支持模型级覆盖）。

    ``modelCaps[model]`` 优先于 mode 级默认值。
    """
    caps = (mode.modelCaps or {}).get(model or "") or {}
    aspect_options = caps.get("aspectOptions") or mode.aspectOptions or ()
    qualities = caps.get("qualities") or mode.qualities or ()
    response_formats = caps.get("responseFormats") or mode.responseFormats or ()
    supports = mode.supports or {}
    return {
        # aspectOptions 是 [文案, 取值]
        "aspect": [option[1] for option in aspect_options],
        "aspect_detail": [
            {"value": option[1], "label": option[0]} for option in aspect_options
        ],
        # 其余选项数组是 [取值, 文案]
        "quality": [option[0] for option in qualities],
        "response_format": [option[0] for option in response_formats],
        "negative_mode": [option[0] for option in mode.negativeModes or ()],
        "seed": bool(supports.get("seed")),
        "optimizer": bool(supports.get("optimizer")),
        "reference": bool(supports.get("reference")),
        "max_n": caps.get("max_n") or 9,
    }


def mode_models(mode: VendorMode) -> tuple[str, ...]:
    """该 mode 提供的模型列表。"""
    if mode.models:
        return tuple(mode.models)
    default_model = (mode.defaults or {}).get("model")
    return (default_model,) if default_model else ()


def list_model_entries() -> list[dict[str, Any]]:
    """全部模型条目（跨厂商聚合）。"""
    entries: list[dict[str, Any]] = []
    for provider_id, profile in PROFILES.items():
        for mode in profile.modes:
            for model in mode_models(mode):
                entries.append(
                    {
                        "id": model,
                        "object": "model",
                        "created": BASE_CREATED,
                        "owned_by": provider_id,
                        "provider": provider_id,
                        "provider_label": profile.label,
                        "mode": mode.id,
                        "mode_label": mode.label,
                        "is_default": (mode.defaults or {}).get("model") == model,
                        "capabilities": mode_capabilities(mode, model),
                    }
                )
    return entries


def find_model_entries(
    model_id: str | None,
    provider_id: str | None = None,
) -> list[dict[str, Any]]:
    """按模型名查找候选条目。

    同一个模型可能被多个厂商提供（例如各类 OpenAI 兼容网关都叫 gpt-image-1），
    由调用方按渠道优先级挑选。
    """
    model = str(model_id or "").strip()
    if not model:
        return []
    return [
        entry
        for entry in list_model_entries()
        if entry["id"] == model and (not provider_id or entry["provider"] == provider_id)
    ]


def resolve_model_entry(
    model_id: str | None,
    provider_id: str | None = None,
) -> dict[str, Any] | None:
    """唯一命中（只有一个厂商提供该模型）。"""
    hits = find_model_entries(model_id, provider_id)
    return hits[0] if hits else None


def size_to_ratio(size: str | None) -> str:
    """把 ``1536x1024`` 这类尺寸换算成比例 ``3:2``。"""
    match = _SIZE_RE.match(str(size or ""))
    if not match:
        return ""
    width = int(match.group(1))
    height = int(match.group(2))
    if not width or not height:
        return ""
    divisor = math.gcd(width, height)
    return f"{width // divisor}:{height // divisor}"
