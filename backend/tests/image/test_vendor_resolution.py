"""清晰度（分辨率档位）测试。

移植自 ``legacy/vue-node/server/test/resolution.test.js``，断言值与 JS 版一致。
"""

from __future__ import annotations

from productflow_backend.infrastructure.image.vendor import (
    PROFILES,
    VendorContext,
    ratio_to_size,
    seedream_size,
    tier_to_long_side,
)


def test_档位_转_长边像素() -> None:
    assert tier_to_long_side("1K") == 1024
    assert tier_to_long_side("1.5K") == 1536
    assert tier_to_long_side("2K") == 2048
    assert tier_to_long_side("") == 0


def test_比例_加_档位_转_宽高() -> None:
    assert ratio_to_size("1:1", 1024) == {"width": 1024, "height": 1024}
    assert ratio_to_size("16:9", 1024) == {"width": 1024, "height": 576}
    assert ratio_to_size("4:3", 1536) == {"width": 1536, "height": 1152}
    assert ratio_to_size("9:16", 2048) == {"width": 1152, "height": 2048}
    # 21:9 在 2K 时短边取 8 的倍数
    size = ratio_to_size("21:9", 2048)
    assert size is not None
    assert size["width"] == 2048
    assert size["height"] % 8 == 0
    assert 512 <= size["height"] <= 2048
    # 解析不了比例 / 长边为 0 时返回 None
    assert ratio_to_size("不是比例", 1024) is None
    assert ratio_to_size("1:1", 0) is None


def test_minimax_默认发_aspect_ratio_选清晰度后改发宽高() -> None:
    mode = PROFILES["minimax"].modes[0]
    base = {
        "model": "image-01",
        "prompt": "cat",
        "aspect": "16:9",
        "n": 1,
        "optimizer": False,
        "responseFormat": "url",
    }

    default_body = mode.build(VendorContext(**base, resolution=""))
    assert default_body["aspect_ratio"] == "16:9"
    assert "width" not in default_body
    assert "height" not in default_body

    sized_body = mode.build(VendorContext(**base, resolution="2K"))
    # aspect_ratio 与 width/height 不能同时传（官方文档：aspect_ratio 优先，会覆盖宽高）
    assert "aspect_ratio" not in sized_body
    assert sized_body["width"] == 2048
    assert sized_body["height"] == 1152


def test_豆包_seedream_档位_乘_比例_转_具体宽高() -> None:
    mode = PROFILES["ark"].modes[0]
    base = {
        "model": "doubao-seedream-4-0-250828",
        "prompt": "cat",
        "aspect": "1:1",
        "n": 1,
        "responseFormat": "url",
    }

    assert mode.build(VendorContext(**base, resolution=""))["size"] == "2048x2048"  # 厂商默认
    assert mode.build(VendorContext(**base, resolution="1K"))["size"] == "1024x1024"
    assert mode.build(VendorContext(**base, resolution="4K"))["size"] == "4096x4096"

    wide = mode.build(VendorContext(**{**base, "aspect": "16:9"}, resolution="2K"))
    assert wide["size"] == "2848x1600"


def test_seedream_换算表_比例不在表内时回落到档位字符串() -> None:
    assert seedream_size("1:1", "2K") == "2048x2048"
    assert seedream_size("5:7", "2K") == "2K"
    assert seedream_size("1:1", "") == "2048x2048"


def test_imagen_清晰度写入_parameters_sample_image_size() -> None:
    mode = PROFILES["gemini"].modes[0]
    base = {"model": "imagen-3.0-generate-002", "prompt": "cat", "aspect": "1:1", "n": 1}
    assert "sampleImageSize" not in mode.build(VendorContext(**base, resolution=""))["parameters"]
    assert (
        mode.build(VendorContext(**base, resolution="2K"))["parameters"]["sampleImageSize"] == "2K"
    )


def test_只有声明了_resolutions_的厂商才暴露清晰度能力() -> None:
    with_resolution = ["minimax", "ark", "gemini"]
    for provider_id, profile in PROFILES.items():
        mode = profile.modes[0]
        expect = provider_id in with_resolution
        assert bool((mode.supports or {}).get("resolution")) is expect, (
            f"{provider_id} 的清晰度能力标记不对"
        )
        if expect:
            assert mode.resolutions, f"{provider_id} 缺少 resolutions 列表"
