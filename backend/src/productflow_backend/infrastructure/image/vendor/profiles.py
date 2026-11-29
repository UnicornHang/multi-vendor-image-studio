"""厂商档案（profile）：9 家厂商 / 10 个模式 / 21 个模型。

移植自 ``legacy/vue-node/shared/adapters/profiles.js``。

这是前后端共用的唯一来源：

- 后端按 profile → mode → 端点 / 鉴权 / 请求体 / 响应取值 组织调用
- 前端（``profile_meta()``）按同一份数据渲染厂商、模式、比例与参数控件

新增厂商只需在此注册一个 profile：

``defaults``      —— base/path/auth/model 等默认值
``aspectOptions`` —— 比例选项 ``[[文案, 取值], ...]``
``supports``      —— 决定前端显示哪些参数控件
``build(ctx)``    —— 返回请求体
``extract(json, ctx)`` —— 返回图片数组 ``[{src, type}]``

下标约定（与 JS 版一致）：

- ``aspectOptions`` 是 ``[文案, 取值]``
- 其余选项数组（``responseFormats`` / ``qualities`` / ``negativeModes`` / ``resolutions``）
  是 ``[取值, 文案]``
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from productflow_backend.infrastructure.image.vendor.context import VendorContext
from productflow_backend.infrastructure.image.vendor.extract import (
    ImageItem,
    custom_extract,
    dashscope_extract,
    gemini_image_extract,
    imagen_extract,
    minimax_extract,
    openai_compatible_extract,
    stability_extract,
)
from productflow_backend.infrastructure.image.vendor.request import (
    ark_build,
    custom_build,
    dashscope_build,
    gemini_image_build,
    imagen_build,
    minimax_build,
    openai_compatible_build,
    stability_build,
)

# --------------------------------------------------------------------------- #
# 数据结构
# --------------------------------------------------------------------------- #


def _unsupported_build(ctx: VendorContext) -> dict[str, Any]:
    raise NotImplementedError("该模式没有实现 build")


def _unsupported_extract(json: Any, ctx: VendorContext | None = None) -> list[ImageItem]:
    raise NotImplementedError("该模式没有实现 extract")


@dataclass(frozen=True)
class VendorMode:
    """一个厂商模式（对应一个端点 + 一套参数语义）。"""

    id: str
    label: str
    defaults: dict[str, Any]
    models: tuple[str, ...] = ()
    aspectOptions: tuple[tuple[str, str], ...] = ()
    aspectLabel: str = "画面比例"
    resolutions: tuple[tuple[str, str], ...] = ()
    resolutionNote: str = ""
    responseFormats: tuple[tuple[str, str], ...] = ()
    qualities: tuple[tuple[str, str], ...] = ()
    negativeModes: tuple[tuple[str, str], ...] = ()
    supports: Mapping[str, Any] = field(default_factory=dict)
    modelCaps: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    build: Callable[[VendorContext], dict[str, Any]] = field(default=_unsupported_build)
    extract: Callable[[Any, VendorContext | None], list[ImageItem]] = field(
        default=_unsupported_extract
    )


@dataclass(frozen=True)
class VendorProfile:
    """一个厂商（含若干模式）。"""

    id: str
    label: str
    note: str
    modes: tuple[VendorMode, ...] = ()


# --------------------------------------------------------------------------- #
# 比例选项
# --------------------------------------------------------------------------- #

# 各厂商可用的画面比例
ASPECTS: dict[str, tuple[tuple[str, str], ...]] = {
    "minimax": (
        ("1:1", "1:1"),
        ("16:9", "16:9"),
        ("4:3", "4:3"),
        ("3:2", "3:2"),
        ("2:3", "2:3"),
        ("3:4", "3:4"),
        ("9:16", "9:16"),
        ("21:9", "21:9"),
    ),
    "openai": (
        ("1:1 · 1024×1024", "1024x1024"),
        ("横图 3:2 · 1536×1024", "1536x1024"),
        ("竖图 2:3 · 1024×1536", "1024x1536"),
        ("自动", "auto"),
    ),
    "seedream": (
        ("1:1", "1:1"),
        ("4:3", "4:3"),
        ("3:4", "3:4"),
        ("16:9", "16:9"),
        ("9:16", "9:16"),
        ("3:2", "3:2"),
        ("2:3", "2:3"),
        ("21:9", "21:9"),
    ),
    "siliconflow": (
        ("1:1 · 1024×1024", "1024x1024"),
        ("1:1 · 768×768", "768x768"),
        ("1:1 · 512×512", "512x512"),
        ("横图 · 1024×768", "1024x768"),
        ("竖图 · 768×1024", "768x1024"),
    ),
    "cogview": (
        ("1:1 · 1024×1024", "1024x1024"),
        ("竖图 2:3 · 1024×1792", "1024x1792"),
        ("横图 3:2 · 1792×1024", "1792x1024"),
    ),
    "wanx": (
        ("1:1 · 1024×1024", "1024*1024"),
        ("竖图 2:3 · 1024×1792", "1024*1792"),
        ("横图 3:2 · 1792×1024", "1792*1024"),
    ),
    "stability": (
        ("1:1", "1:1"),
        ("3:2", "3:2"),
        ("2:3", "2:3"),
        ("16:9", "16:9"),
        ("21:9", "21:9"),
    ),
    "geminiImagen": (
        ("1:1", "1:1"),
        ("3:4", "3:4"),
        ("4:3", "4:3"),
        ("9:16", "9:16"),
        ("16:9", "16:9"),
    ),
    "geminiImage": (
        ("1:1", "1:1"),
        ("2:3", "2:3"),
        ("3:2", "3:2"),
        ("3:4", "3:4"),
        ("4:3", "4:3"),
        ("4:5", "4:5"),
        ("5:4", "5:4"),
        ("9:16", "9:16"),
        ("16:9", "16:9"),
        ("21:9", "21:9"),
    ),
}

# OpenAI 兼容模式的公共字段
_OPENAI_RESPONSE_FORMATS: tuple[tuple[str, str], ...] = (
    ("b64_json", "b64_json（内嵌数据）"),
    ("url", "url（图片直链）"),
)
_OPENAI_QUALITIES: tuple[tuple[str, str], ...] = (
    ("low", "low"),
    ("medium", "medium"),
    ("high", "high"),
    ("standard", "standard（DALL·E 3）"),
    ("hd", "hd（DALL·E 3）"),
)
_OPENAI_NEGATIVE_MODES: tuple[tuple[str, str], ...] = (
    ("inline", "拼接到提示词末尾"),
    ("off", "不使用"),
)
_OPENAI_SUPPORTS: dict[str, Any] = {
    "quality": True,
    "seed": True,
    "optimizer": False,
    "responseFormat": True,
    "reference": False,
}


# --------------------------------------------------------------------------- #
# 厂商档案
# --------------------------------------------------------------------------- #

PROFILES: dict[str, VendorProfile] = {
    "minimax": VendorProfile(
        id="minimax",
        label="MiniMax",
        note=(
            "端点 <code>POST {base}/v1/image_generation</code>；"
            "响应图片位于 <code>data.image_urls[]</code>（base64 模式下为 <code>data.images[]</code>）。"
        ),
        modes=(
            VendorMode(
                id="image_generation",
                label="image-01 / image-01-live",
                defaults={
                    "baseUrl": "https://api.minimaxi.com",
                    "path": "/v1/image_generation",
                    "authHeader": "Authorization",
                    "authPrefix": "Bearer ",
                    "model": "image-01",
                    "aspect": "1:1",
                    "responseFormat": "url",
                    "optimizer": True,
                },
                models=("image-01", "image-01-live"),
                aspectOptions=ASPECTS["minimax"],
                aspectLabel="画面比例 aspect_ratio",
                # 清晰度档位：换算成 width/height（image-01 支持，宽高范围 512–2048 且为 8 的倍数）
                resolutions=(("1K", "1K"), ("1.5K", "1.5K"), ("2K", "2K")),
                resolutionNote="换算为 width/height（512–2048、8 的倍数）；image-01-live 忽略宽高",
                responseFormats=(("url", "url（图片直链）"), ("base64", "base64（内嵌数据）")),
                qualities=(),
                negativeModes=(
                    ("inline", "拼接到提示词末尾（兼容性最好）"),
                    ("field", "以 negative_prompt 字段发送"),
                    ("off", "不使用"),
                ),
                supports={
                    "quality": False,
                    "seed": True,
                    "optimizer": True,
                    "responseFormat": True,
                    "reference": True,
                    "refType": "minimax",
                    "resolution": True,
                },
                build=minimax_build,
                extract=minimax_extract,
            ),
        ),
    ),
    "openai": VendorProfile(
        id="openai",
        label="OpenAI 兼容",
        note=(
            "端点 <code>POST {base}/v1/images/generations</code>，兼容 gpt-image-1 / DALL·E 3 "
            "及各类聚合网关；响应位于 <code>data[].url</code> 或 <code>data[].b64_json</code>。"
        ),
        modes=(
            VendorMode(
                id="images_generations",
                label="/v1/images/generations",
                defaults={
                    "baseUrl": "https://api.openai.com",
                    "path": "/v1/images/generations",
                    "authHeader": "Authorization",
                    "authPrefix": "Bearer ",
                    "model": "gpt-image-1",
                    "aspect": "1024x1024",
                    "responseFormat": "b64_json",
                    "optimizer": False,
                },
                models=("gpt-image-1", "dall-e-3", "dall-e-2"),
                aspectOptions=ASPECTS["openai"],
                aspectLabel="画面尺寸 size",
                responseFormats=_OPENAI_RESPONSE_FORMATS,
                qualities=_OPENAI_QUALITIES,
                negativeModes=_OPENAI_NEGATIVE_MODES,
                supports=dict(_OPENAI_SUPPORTS),
                # 模型级能力：同一厂商下不同模型支持的尺寸/质量并不一样
                modelCaps={
                    "gpt-image-1": {
                        "qualities": (("low", "low"), ("medium", "medium"), ("high", "high")),
                    },
                    "dall-e-3": {
                        "qualities": (("standard", "standard"), ("hd", "hd")),
                        "aspectOptions": (
                            ("1:1 · 1024×1024", "1024x1024"),
                            ("横图 3:2 · 1792×1024", "1792x1024"),
                            ("竖图 2:3 · 1024×1792", "1024x1792"),
                            ("自动", "auto"),
                        ),
                    },
                    "dall-e-2": {
                        "aspectOptions": (
                            ("1:1 · 1024×1024", "1024x1024"),
                            ("横图 3:2 · 1792×1024", "1792x1024"),
                            ("竖图 2:3 · 1024×1792", "1024x1792"),
                        ),
                    },
                },
                build=openai_compatible_build,
                extract=openai_compatible_extract,
            ),
        ),
    ),
    "ark": VendorProfile(
        id="ark",
        label="火山方舟（豆包 Seedream）",
        note=(
            "端点 <code>POST {base}/images/generations</code>，与 OpenAI 图像接口同构；"
            "响应位于 <code>data[].url</code>。模型名形如 <code>doubao-seedream-3-0-t2i-250415</code>。"
        ),
        modes=(
            VendorMode(
                id="images_generations",
                label="/api/v3/images/generations",
                defaults={
                    "baseUrl": "https://ark.cn-beijing.volces.com/api/v3",
                    "path": "/images/generations",
                    "authHeader": "Authorization",
                    "authPrefix": "Bearer ",
                    "model": "doubao-seedream-3-0-t2i-250415",
                    "aspect": "1024x1024",
                    "responseFormat": "url",
                    "optimizer": False,
                },
                models=(
                    "doubao-seedream-3-0-t2i-250415",
                    "doubao-seedream-4-0-250828",
                ),
                aspectOptions=ASPECTS["seedream"],
                aspectLabel="画面比例",
                # Seedream 的 size 支持分辨率档位（1K/2K/4K），或直接给宽高
                resolutions=(("1K", "1K"), ("2K", "2K"), ("4K", "4K")),
                resolutionNote="按「档位 × 比例」换算成具体宽高",
                responseFormats=_OPENAI_RESPONSE_FORMATS,
                qualities=_OPENAI_QUALITIES,
                negativeModes=_OPENAI_NEGATIVE_MODES,
                supports={**_OPENAI_SUPPORTS, "resolution": True},
                build=ark_build,
                extract=openai_compatible_extract,
            ),
        ),
    ),
    "siliconflow": VendorProfile(
        id="siliconflow",
        label="SiliconFlow 硅基流动",
        note=(
            "端点 <code>POST {base}/images/generations</code>，OpenAI 同构；"
            "模型如 <code>Kwai-Kolors/Kolors</code>、<code>black-forest-labs/FLUX.1-schnell</code>。"
        ),
        modes=(
            VendorMode(
                id="images_generations",
                label="/v1/images/generations",
                defaults={
                    "baseUrl": "https://api.siliconflow.cn/v1",
                    "path": "/images/generations",
                    "authHeader": "Authorization",
                    "authPrefix": "Bearer ",
                    "model": "Kwai-Kolors/Kolors",
                    "aspect": "1024x1024",
                    "responseFormat": "url",
                    "optimizer": False,
                },
                models=("Kwai-Kolors/Kolors", "black-forest-labs/FLUX.1-schnell"),
                aspectOptions=ASPECTS["siliconflow"],
                aspectLabel="画面尺寸 size",
                responseFormats=_OPENAI_RESPONSE_FORMATS,
                qualities=_OPENAI_QUALITIES,
                negativeModes=_OPENAI_NEGATIVE_MODES,
                supports=dict(_OPENAI_SUPPORTS),
                build=openai_compatible_build,
                extract=openai_compatible_extract,
            ),
        ),
    ),
    "zhipu": VendorProfile(
        id="zhipu",
        label="智谱 CogView",
        note=(
            "端点 <code>POST {base}/images/generations</code>，OpenAI 同构；"
            "模型如 <code>cogview-3-flash</code>、<code>cogview-4</code>。"
        ),
        modes=(
            VendorMode(
                id="images_generations",
                label="/api/paas/v4/images/generations",
                defaults={
                    "baseUrl": "https://open.bigmodel.cn/api/paas/v4",
                    "path": "/images/generations",
                    "authHeader": "Authorization",
                    "authPrefix": "Bearer ",
                    "model": "cogview-3-flash",
                    "aspect": "1024x1024",
                    "responseFormat": "url",
                    "optimizer": False,
                },
                models=("cogview-3-flash", "cogview-4"),
                aspectOptions=ASPECTS["cogview"],
                aspectLabel="画面尺寸 size",
                responseFormats=_OPENAI_RESPONSE_FORMATS,
                qualities=_OPENAI_QUALITIES,
                negativeModes=_OPENAI_NEGATIVE_MODES,
                supports=dict(_OPENAI_SUPPORTS),
                build=openai_compatible_build,
                extract=openai_compatible_extract,
            ),
        ),
    ),
    "dashscope": VendorProfile(
        id="dashscope",
        label="阿里百炼（通义万相）",
        note=(
            "端点 <code>POST {base}/services/aigc/text2image/image-synthesis</code>；"
            "尺寸形如 <code>1024*1024</code>，负向提示词走 <code>parameters.negative_prompt</code>；"
            "响应位于 <code>output.results[].url</code>。"
        ),
        modes=(
            VendorMode(
                id="image_synthesis",
                label="image-synthesis",
                defaults={
                    "baseUrl": "https://dashscope.aliyuncs.com/api/v1",
                    "path": "/services/aigc/text2image/image-synthesis",
                    "authHeader": "Authorization",
                    "authPrefix": "Bearer ",
                    "model": "wanx-v1",
                    "aspect": "1024*1024",
                    "responseFormat": "url",
                    "optimizer": False,
                },
                models=("wanx-v1", "wanx2.1-t2i-turbo", "wanx2.1-t2i-plus"),
                aspectOptions=ASPECTS["wanx"],
                aspectLabel="画面尺寸 size",
                responseFormats=(("url", "url（图片直链）"),),
                qualities=(),
                negativeModes=(
                    ("field", "写入 parameters.negative_prompt（原生支持）"),
                    ("inline", "拼接到提示词末尾"),
                    ("off", "不使用"),
                ),
                supports={
                    "quality": False,
                    "seed": True,
                    "optimizer": False,
                    "responseFormat": False,
                    "reference": False,
                },
                build=dashscope_build,
                extract=dashscope_extract,
            ),
        ),
    ),
    "stability": VendorProfile(
        id="stability",
        label="Stability AI",
        note=(
            "端点 <code>POST {base}/v2beta/stable-image/generate/{engine}</code>"
            "（<code>{model}</code> 填引擎名，如 <code>stable-image-core</code>）；"
            "比例用 <code>aspect_ratio</code>；图片为 base64，放在 <code>image</code> 字段。"
        ),
        modes=(
            VendorMode(
                id="stable_image",
                label="stable-image / sd3.5",
                defaults={
                    "baseUrl": "https://api.stability.ai",
                    "path": "/v2beta/stable-image/generate/{model}",
                    "authHeader": "Authorization",
                    "authPrefix": "Bearer ",
                    "model": "stable-image-core",
                    "aspect": "1:1",
                    "responseFormat": "base64",
                    "optimizer": False,
                },
                models=("stable-image-core", "stable-image-ultra", "sd3.5-large"),
                aspectOptions=ASPECTS["stability"],
                aspectLabel="画面比例 aspect_ratio",
                responseFormats=(("base64", "base64（内嵌数据）"),),
                qualities=(),
                negativeModes=(
                    ("field", "写入 negative_prompt（原生支持）"),
                    ("inline", "拼接到提示词末尾"),
                    ("off", "不使用"),
                ),
                supports={
                    "quality": False,
                    "seed": True,
                    "optimizer": False,
                    "responseFormat": False,
                    "reference": False,
                },
                build=stability_build,
                extract=stability_extract,
            ),
        ),
    ),
    "gemini": VendorProfile(
        id="gemini",
        label="Google Gemini / Imagen",
        note=(
            "鉴权走 <code>x-goog-api-key</code> 头。"
            "Imagen 走 <code>:predict</code>，Gemini 图像模型走 <code>:generateContent</code>。"
        ),
        modes=(
            VendorMode(
                id="imagen",
                label="Imagen（:predict）",
                defaults={
                    "baseUrl": "https://generativelanguage.googleapis.com",
                    "path": "/v1beta/models/{model}:predict",
                    "authHeader": "x-goog-api-key",
                    "authPrefix": "",
                    "model": "imagen-3.0-generate-002",
                    "aspect": "1:1",
                    "responseFormat": "",
                    "optimizer": False,
                },
                models=("imagen-3.0-generate-002", "imagen-3.0-capability-001"),
                aspectOptions=ASPECTS["geminiImagen"],
                aspectLabel="画面比例 aspectRatio",
                # Imagen 3 支持 1K / 2K 两档
                resolutions=(("1K", "1K"), ("2K", "2K")),
                resolutionNote="写入 parameters.sampleImageSize",
                responseFormats=(),
                qualities=(),
                negativeModes=(
                    ("field", "parameters.negativePrompt（原生支持）"),
                    ("inline", "拼接到提示词末尾"),
                    ("off", "不使用"),
                ),
                supports={
                    "quality": False,
                    "seed": False,
                    "optimizer": False,
                    "responseFormat": False,
                    "reference": False,
                    "resolution": True,
                },
                build=imagen_build,
                extract=imagen_extract,
            ),
            VendorMode(
                id="gemini-image",
                label="Gemini 图像模型（:generateContent）",
                defaults={
                    "baseUrl": "https://generativelanguage.googleapis.com",
                    "path": "/v1beta/models/{model}:generateContent",
                    "authHeader": "x-goog-api-key",
                    "authPrefix": "",
                    "model": "gemini-2.5-flash-image",
                    "aspect": "1:1",
                    "responseFormat": "",
                    "optimizer": False,
                },
                models=("gemini-2.5-flash-image", "gemini-3-pro-image-preview"),
                aspectOptions=ASPECTS["geminiImage"],
                aspectLabel="画面比例 aspectRatio",
                responseFormats=(),
                qualities=(),
                negativeModes=(
                    ("inline", "拼接到提示词末尾"),
                    ("off", "不使用"),
                ),
                supports={
                    "quality": False,
                    "seed": False,
                    "optimizer": False,
                    "responseFormat": False,
                    "reference": False,
                },
                build=gemini_image_build,
                extract=gemini_image_extract,
            ),
        ),
    ),
    "custom": VendorProfile(
        id="custom",
        label="自定义（模板）",
        note=(
            "用模板对接任意厂商。请求体占位符："
            "<code>{{model}} {{prompt}} {{negative}} {{aspect}} {{n}} {{seed}} {{quality}} {{refBase64}}</code>；"
            "响应路径支持 <code>a.b[]</code> 与 <code>a[].b</code>。"
        ),
        modes=(
            VendorMode(
                id="custom",
                label="自定义模板",
                defaults={
                    "baseUrl": "https://api.example.com",
                    "path": "/v1/images/generations",
                    "authHeader": "Authorization",
                    "authPrefix": "Bearer ",
                    "model": "",
                    "aspect": "1:1",
                    "responseFormat": "",
                    "optimizer": False,
                    "bodyTemplate": (
                        '{\n  "model": "{{model}}",\n  "prompt": "{{prompt}}",\n'
                        '  "size": "{{aspect}}",\n  "n": {{n}}\n}'
                    ),
                    "respPath": "data[].url",
                },
                models=(),
                aspectOptions=ASPECTS["minimax"],
                aspectLabel="比例（写入 {{aspect}}）",
                responseFormats=(),
                qualities=(),
                negativeModes=(
                    ("field", "写入 {{negative}}"),
                    ("inline", "拼接到提示词末尾"),
                    ("off", "不使用"),
                ),
                supports={
                    "quality": True,
                    "seed": True,
                    "optimizer": True,
                    "responseFormat": True,
                    "reference": True,
                    "refType": "custom",
                },
                build=custom_build,
                extract=custom_extract,
            ),
        ),
    ),
}


# --------------------------------------------------------------------------- #
# 查询辅助
# --------------------------------------------------------------------------- #


def get_mode(provider_id: str, mode_id: str | None = None) -> tuple[VendorProfile, VendorMode] | None:
    """取厂商 + 模式对象（模式不存在时回落到第一个模式）。"""
    profile = PROFILES.get(provider_id)
    if profile is None:
        return None
    mode = next((item for item in profile.modes if item.id == mode_id), None)
    mode = mode or (profile.modes[0] if profile.modes else None)
    return (profile, mode) if mode else None


def profile_meta() -> dict[str, Any]:
    """剥离函数，返回可 JSON 序列化的 profile 元数据。

    前端用它渲染厂商/模式/比例/参数控件，不需要知道请求怎么拼。
    """
    meta: dict[str, Any] = {}
    for provider_id, profile in PROFILES.items():
        meta[provider_id] = {
            "id": provider_id,
            "label": profile.label,
            "note": profile.note,
            "modes": [
                {
                    "id": mode.id,
                    "label": mode.label,
                    "defaults": dict(mode.defaults or {}),
                    "models": list(mode.models or ()),
                    "aspectOptions": [list(option) for option in mode.aspectOptions or ()],
                    "modelCaps": {
                        model: dict(caps) for model, caps in (mode.modelCaps or {}).items()
                    },
                    "aspectLabel": mode.aspectLabel or "画面比例",
                    "responseFormats": [list(option) for option in mode.responseFormats or ()],
                    "qualities": [list(option) for option in mode.qualities or ()],
                    "negativeModes": [list(option) for option in mode.negativeModes or ()],
                    "supports": dict(mode.supports or {}),
                }
                for mode in profile.modes
            ],
        }
    return meta
