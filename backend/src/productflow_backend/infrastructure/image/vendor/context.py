"""适配层上下文。

移植自 ``legacy/vue-node/server/src/adapters/index.js`` 的 ``buildContext``。

提示词已经由调用方按栏目拼好（inline 模式的负向提示词也已拼进去），
这里只负责决定负向提示词是否走独立字段，并把用户配置归一成厂商无关的上下文。

字段名与 JS 版一一对应（``responseFormat`` / ``bodyTemplate`` / ``respPath`` 等），
以便与前端共享同一份契约。
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from productflow_backend.infrastructure.image.vendor.profiles import VendorMode

# JS parseInt(value, 10) 的等价实现
_JS_INT_RE = re.compile(r"^[+-]?\d+")


@dataclass(frozen=True)
class VendorRef:
    """参考图。``base64`` 为纯 base64 串（不含 data URL 前缀）。"""

    type: str
    base64: str


@dataclass(frozen=True)
class VendorContext:
    """厂商无关的请求上下文（与 JS ``buildContext`` 产出一一对应）。"""

    model: str = ""
    prompt: str = ""
    negative: str = ""
    aspect: str = ""
    resolution: str = ""
    n: int = 1
    quality: str = ""
    responseFormat: str = ""
    optimizer: bool = False
    seed: Any = ""
    bodyTemplate: str = ""
    respPath: str = "data[].url"
    ref: VendorRef | None = None


def _js_parse_int(value: Any) -> int | None:
    """模拟 JS 的 ``parseInt(value, 10)``；解析失败返回 ``None``。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):  # NaN / ±Infinity
            return None
        return int(value)
    match = _JS_INT_RE.match(str(value).strip())
    if not match:
        return None
    return int(match.group(0))


def build_context(
    options: Mapping[str, Any] | None = None,
    mode: VendorMode | None = None,
) -> VendorContext:
    """组装适配层上下文。

    :param options: 形如 ``{"config": {...}, "prompt": "...", "negative": "...",
        "negativeMode": "field", "ref": {...}}`` 的参数字典
    :param mode: 当前厂商模式，用于判断是否支持参考图
    """
    opts = dict(options or {})
    config = dict(opts.get("config") or {})

    prompt = opts.get("prompt") or ""
    negative = opts.get("negative") or ""
    negative_mode = opts.get("negativeMode") or ""
    ref = opts.get("ref")

    trimmed_negative = str(negative).strip()
    # 负向提示词只有走独立字段（field）时才保留，否则拼进提示词或直接不用
    negative_value = trimmed_negative if trimmed_negative and negative_mode == "field" else ""

    parsed_n = _js_parse_int(config.get("n"))
    count = min(9, max(1, parsed_n if parsed_n else 1))

    seed = config.get("seed")
    seed_value = "" if seed is None else seed

    context = VendorContext(
        model=config.get("model") or "",
        prompt=str(prompt),
        negative=negative_value,
        aspect=config.get("aspect") or "",
        resolution=config.get("resolution") or "",
        n=count,
        quality=config.get("quality") or "",
        responseFormat=config.get("responseFormat") or "",
        optimizer=bool(config.get("optimizer")),
        seed=seed_value,
        bodyTemplate=config.get("bodyTemplate") or "",
        respPath=config.get("respPath") or "data[].url",
    )

    # 只有模式本身声明支持参考图时才带上 ref
    supports = getattr(mode, "supports", None) or {}
    if ref and ref.get("base64") and supports.get("reference"):
        return replace(
            context,
            ref=VendorRef(type=ref.get("type") or "character", base64=ref["base64"]),
        )
    return context
