"""响应解析：把各家厂商的返回体统一成 ``[{src, type}]``。

移植自 ``legacy/vue-node/shared/adapters/profiles.js`` 里各模式的 ``extract``，
以及 ``legacy/vue-node/server/src/adapters/index.js`` 的 ``extractItems``。

约定：

- ``src``：图片直链，或完整的 data URL（base64 模式）
- ``type``：``"url"`` 或 ``"base64"``

与 JS 原版的差异：响应结构不符合预期（例如 ``data`` 不是数组）时，JS 会抛
``TypeError``，这里改为返回空列表——``extract_items`` 的契约是「统一输出
``[{src, type}]``」，遇到脏数据不应该让整个调用崩掉。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from productflow_backend.infrastructure.image.vendor.resolve_path import resolve_path

if TYPE_CHECKING:
    from productflow_backend.infrastructure.image.vendor.context import VendorContext
    from productflow_backend.infrastructure.image.vendor.profiles import VendorMode

# base64 图片的默认 MIME
DEFAULT_BASE64_MIME = "image/png"


@dataclass(frozen=True)
class ImageItem:
    """一张图片。"""

    src: str
    type: str

    def to_dict(self) -> dict[str, str]:
        """转成可 JSON 序列化的结构（与 JS 的 ``{src, type}`` 一致）。"""
        return {"src": self.src, "type": self.type}


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _data_url(payload: str, mime: str = DEFAULT_BASE64_MIME) -> str:
    return f"data:{mime};base64,{payload}"


def openai_compatible_extract(json: Any, ctx: VendorContext | None = None) -> list[ImageItem]:
    """OpenAI 兼容协议：``data[].url`` 或 ``data[].b64_json``。"""
    items: list[ImageItem] = []
    for entry in _as_list(_as_dict(json).get("data")):
        if not isinstance(entry, dict):
            continue
        url = entry.get("url")
        if url:
            items.append(ImageItem(src=str(url), type="url"))
            continue
        b64 = entry.get("b64_json")
        if b64:
            items.append(ImageItem(src=_data_url(str(b64)), type="base64"))
    return items


def minimax_extract(json: Any, ctx: VendorContext | None = None) -> list[ImageItem]:
    """MiniMax：``data.image_urls[]`` 是直链，``data.images[]`` 是 base64。"""
    data = _as_dict(_as_dict(json).get("data"))
    items: list[ImageItem] = []
    for url in _as_list(data.get("image_urls")):
        items.append(ImageItem(src=str(url), type="url"))
    for image in _as_list(data.get("images")):
        text = str(image)
        items.append(
            ImageItem(
                src=text if text.startswith("data:") else _data_url(text),
                type="base64",
            )
        )
    return items


def dashscope_extract(json: Any, ctx: VendorContext | None = None) -> list[ImageItem]:
    """阿里百炼：``output.results[].url``。"""
    output = _as_dict(_as_dict(json).get("output"))
    items: list[ImageItem] = []
    for result in _as_list(output.get("results")):
        if not isinstance(result, dict):
            continue
        url = result.get("url")
        if url:
            items.append(ImageItem(src=str(url), type="url"))
    return items


def stability_extract(json: Any, ctx: VendorContext | None = None) -> list[ImageItem]:
    """Stability AI：``image`` 字段是 base64。"""
    payload = _as_dict(json)
    items: list[ImageItem] = []
    image = payload.get("image")
    if image:
        mime = "image/jpeg" if payload.get("output_format") == "jpeg" else DEFAULT_BASE64_MIME
        items.append(ImageItem(src=_data_url(str(image), mime), type="base64"))
    return items


def imagen_extract(json: Any, ctx: VendorContext | None = None) -> list[ImageItem]:
    """Gemini Imagen：``predictions[].bytesBase64Encoded`` 或 ``predictions[].url``。"""
    items: list[ImageItem] = []
    for prediction in _as_list(_as_dict(json).get("predictions")):
        if not isinstance(prediction, dict):
            continue
        encoded = prediction.get("bytesBase64Encoded")
        if encoded:
            mime = prediction.get("mimeType") or DEFAULT_BASE64_MIME
            items.append(ImageItem(src=_data_url(str(encoded), str(mime)), type="base64"))
            continue
        url = prediction.get("url")
        if url:
            items.append(ImageItem(src=str(url), type="url"))
    return items


def gemini_image_extract(json: Any, ctx: VendorContext | None = None) -> list[ImageItem]:
    """Gemini 图像模型：``candidates[].content.parts[].inlineData``。"""
    items: list[ImageItem] = []
    for candidate in _as_list(_as_dict(json).get("candidates")):
        content = _as_dict(_as_dict(candidate).get("content"))
        for part in _as_list(content.get("parts")):
            inline = _as_dict(_as_dict(part).get("inlineData"))
            data = inline.get("data")
            if data:
                mime = inline.get("mimeType") or DEFAULT_BASE64_MIME
                items.append(ImageItem(src=_data_url(str(data), str(mime)), type="base64"))
    return items


def custom_extract(json: Any, ctx: VendorContext | None = None) -> list[ImageItem]:
    """自定义模板：按 ``respPath`` 取值，再按值的形态判断 url / base64。"""
    resp_path = getattr(ctx, "respPath", "") or "data[].url"
    items: list[ImageItem] = []
    for value in resolve_path(json, resp_path):
        if isinstance(value, str):
            items.append(
                ImageItem(src=value, type="base64" if value.startswith("data:") else "url")
            )
            continue
        if not isinstance(value, Mapping):
            continue
        url = value.get("url")
        if url:
            items.append(ImageItem(src=str(url), type="url"))
            continue
        b64 = value.get("b64_json")
        if b64:
            items.append(ImageItem(src=_data_url(str(b64)), type="base64"))
            continue
        encoded = value.get("bytesBase64Encoded")
        if encoded:
            mime = value.get("mimeType") or DEFAULT_BASE64_MIME
            items.append(ImageItem(src=_data_url(str(encoded), str(mime)), type="base64"))
            continue
        image_url = _as_dict(value.get("image_url")).get("url")
        if image_url:
            items.append(ImageItem(src=str(image_url), type="url"))
    return items


def extract_items(
    mode: VendorMode,
    json: Any,
    ctx: VendorContext | None = None,
) -> list[ImageItem]:
    """从响应里取图片（等价于 JS 的 ``extractItems``）。"""
    items = mode.extract(json, ctx)
    return list(items) if items else []
