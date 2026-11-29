"""能力矩阵测试。

移植自 ``legacy/vue-node/server/test/v1.test.js`` 的纯函数部分（模型注册表 / 能力矩阵）。
"""

from __future__ import annotations

from productflow_backend.infrastructure.image.vendor import (
    PROFILES,
    list_model_entries,
    mode_capabilities,
)


def test_模型注册表_跨厂商聚合_加_能力矩阵() -> None:
    all_entries = list_model_entries()
    ids = [entry["id"] for entry in all_entries]
    assert "gpt-image-1" in ids
    assert "image-01" in ids
    assert "gemini-2.5-flash-image" in ids

    gpt = next(entry for entry in all_entries if entry["id"] == "gpt-image-1")
    assert gpt["provider"] == "openai"
    assert gpt["mode"] == "images_generations"
    assert gpt["object"] == "model"
    assert "1024x1024" in gpt["capabilities"]["aspect"]
    assert gpt["capabilities"]["seed"] is True
    assert gpt["capabilities"]["reference"] is False

    # 模型级能力覆盖：dall-e-3 只有 1792×1024，没有 1536×1024
    dalle = next(entry for entry in all_entries if entry["id"] == "dall-e-3")
    assert "1792x1024" in dalle["capabilities"]["aspect"]
    assert "1536x1024" not in dalle["capabilities"]["aspect"]

    # 同一模式下模型能力可覆盖
    caps = mode_capabilities(PROFILES["openai"].modes[0], "dall-e-3")
    assert "1024x1792" in caps["aspect"]


def test_能力矩阵_模型级覆盖_quality() -> None:
    openai_mode = PROFILES["openai"].modes[0]
    # gpt-image-1 只支持 low/medium/high
    assert mode_capabilities(openai_mode, "gpt-image-1")["quality"] == ["low", "medium", "high"]
    # dall-e-3 只支持 standard/hd
    assert mode_capabilities(openai_mode, "dall-e-3")["quality"] == ["standard", "hd"]
    # 未指定模型时用 mode 级默认值
    assert mode_capabilities(openai_mode)["quality"] == [
        "low",
        "medium",
        "high",
        "standard",
        "hd",
    ]


def test_能力矩阵_返回取值而不是文案() -> None:
    openai_mode = PROFILES["openai"].modes[0]
    caps = mode_capabilities(openai_mode)
    assert caps["response_format"] == ["b64_json", "url"]
    assert caps["negative_mode"] == ["inline", "off"]
    # aspect 是 [文案, 取值]，所以取值在下标 1
    assert caps["aspect_detail"][0] == {"value": "1024x1024", "label": "1:1 · 1024×1024"}


def test_能力矩阵_能力开关与_max_n() -> None:
    minimax_caps = mode_capabilities(PROFILES["minimax"].modes[0])
    assert minimax_caps["seed"] is True
    assert minimax_caps["optimizer"] is True
    assert minimax_caps["reference"] is True
    assert minimax_caps["max_n"] == 9

    gemini_caps = mode_capabilities(PROFILES["gemini"].modes[0])
    assert gemini_caps["seed"] is False
    assert gemini_caps["optimizer"] is False
    assert gemini_caps["reference"] is False
    assert gemini_caps["max_n"] == 9


def test_能力矩阵_各厂商负向提示词模式() -> None:
    assert mode_capabilities(PROFILES["minimax"].modes[0])["negative_mode"] == [
        "inline",
        "field",
        "off",
    ]
    assert mode_capabilities(PROFILES["gemini"].modes[1])["negative_mode"] == ["inline", "off"]
    assert mode_capabilities(PROFILES["dashscope"].modes[0])["negative_mode"] == [
        "field",
        "inline",
        "off",
    ]


def test_选项数组下标约定() -> None:
    """aspectOptions 是 [文案, 取值]；其余选项数组是 [取值, 文案]。"""
    mode = PROFILES["openai"].modes[0]
    # aspectOptions：下标 0 是文案，下标 1 是取值
    assert mode.aspectOptions[0] == ("1:1 · 1024×1024", "1024x1024")
    assert mode.aspectOptions[-1] == ("自动", "auto")
    # 其余选项数组：下标 0 是取值，下标 1 是文案
    assert mode.responseFormats[0] == ("b64_json", "b64_json（内嵌数据）")
    assert mode.qualities[0] == ("low", "low")
    assert mode.negativeModes[0] == ("inline", "拼接到提示词末尾")
    # 清晰度档位同理
    assert PROFILES["ark"].modes[0].resolutions[0] == ("1K", "1K")
    assert PROFILES["minimax"].modes[0].resolutions[1] == ("1.5K", "1.5K")


def test_能力矩阵_比例取值来自_aspect_options_的下标_1() -> None:
    caps = mode_capabilities(PROFILES["openai"].modes[0])
    assert caps["aspect"] == ["1024x1024", "1536x1024", "1024x1536", "auto"]
    assert caps["aspect_detail"][1] == {"value": "1536x1024", "label": "横图 3:2 · 1536×1024"}
