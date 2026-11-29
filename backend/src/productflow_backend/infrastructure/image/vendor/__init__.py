"""九厂商图像适配层（从 JavaScript 移植）。

来源：``legacy/vue-node/shared/adapters/profiles.js`` 与
``legacy/vue-node/server/src/adapters/{index,registry}.js``。

模块划分：

- ``profiles``   —— 厂商档案（profile / mode）、比例选项、查询辅助
- ``context``    —— 请求上下文（``build_context``）
- ``request``    —— 请求体 / URL / 请求头（``build_payload`` / ``build_url`` / ``build_headers``）
- ``extract``    —— 响应解析（``extract_items``）
- ``resolve_path`` —— 响应路径解析（自定义模板用）
- ``resolution`` —— 清晰度档位换算（``tier_to_long_side`` / ``ratio_to_size`` / ``seedream_size``）
- ``capability`` —— 模型注册表与能力矩阵（``mode_capabilities`` / ``list_model_entries``）
"""

from __future__ import annotations

from productflow_backend.infrastructure.image.vendor.capability import (
    BASE_CREATED,
    find_model_entries,
    list_model_entries,
    mode_capabilities,
    mode_models,
    resolve_model_entry,
    size_to_ratio,
)
from productflow_backend.infrastructure.image.vendor.context import (
    VendorContext,
    VendorRef,
    build_context,
)
from productflow_backend.infrastructure.image.vendor.extract import (
    ImageItem,
    custom_extract,
    dashscope_extract,
    extract_items,
    gemini_image_extract,
    imagen_extract,
    minimax_extract,
    openai_compatible_extract,
    stability_extract,
)
from productflow_backend.infrastructure.image.vendor.profiles import (
    ASPECTS,
    PROFILES,
    VendorMode,
    VendorProfile,
    get_mode,
    profile_meta,
)
from productflow_backend.infrastructure.image.vendor.request import (
    ark_build,
    build_headers,
    build_payload,
    build_url,
    custom_build,
    dashscope_build,
    gemini_image_build,
    imagen_build,
    minimax_build,
    openai_compatible_build,
    pick_error_message,
    stability_build,
)
from productflow_backend.infrastructure.image.vendor.resolution import (
    SEEDREAM_SIZE,
    ratio_to_size,
    seedream_size,
    tier_to_long_side,
)
from productflow_backend.infrastructure.image.vendor.resolve_path import resolve_path

__all__ = [
    "ASPECTS",
    "BASE_CREATED",
    "PROFILES",
    "SEEDREAM_SIZE",
    "ImageItem",
    "VendorContext",
    "VendorMode",
    "VendorProfile",
    "VendorRef",
    "ark_build",
    "build_context",
    "build_headers",
    "build_payload",
    "build_url",
    "custom_build",
    "custom_extract",
    "dashscope_build",
    "dashscope_extract",
    "extract_items",
    "find_model_entries",
    "gemini_image_build",
    "gemini_image_extract",
    "get_mode",
    "imagen_build",
    "imagen_extract",
    "list_model_entries",
    "minimax_build",
    "minimax_extract",
    "mode_capabilities",
    "mode_models",
    "openai_compatible_build",
    "openai_compatible_extract",
    "pick_error_message",
    "profile_meta",
    "ratio_to_size",
    "resolve_model_entry",
    "resolve_path",
    "seedream_size",
    "size_to_ratio",
    "stability_build",
    "stability_extract",
    "tier_to_long_side",
]
