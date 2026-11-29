"""模型注册表与响应路径解析测试。

移植自 ``legacy/vue-node/server/test/adapters.test.js`` 的「响应路径解析」用例，
以及 ``legacy/vue-node/server/test/v1.test.js`` 的模型注册表用例。
"""

from __future__ import annotations

from productflow_backend.infrastructure.image.vendor import (
    BASE_CREATED,
    PROFILES,
    find_model_entries,
    list_model_entries,
    resolve_model_entry,
    resolve_path,
    size_to_ratio,
)


def test_响应路径解析() -> None:
    assert resolve_path({"a": {"b": ["x"]}}, "a.b") == [["x"]]
    assert resolve_path({"a": [{"b": "x"}, {"b": "y"}]}, "a[].b") == ["x", "y"]
    assert resolve_path({"a": [{"b": ["x"]}]}, "a[].b[]") == ["x"]
    assert resolve_path({"a": [{"b": "x"}, {"b": "y"}]}, "a[0].b") == ["x"]
    assert resolve_path({"predictions": [{"bytesBase64Encoded": "Q"}]}, "predictions[].bytesBase64Encoded") == [
        "Q"
    ]


def test_响应路径解析_缺失或越界返回空列表() -> None:
    assert resolve_path({"a": {"b": ["x"]}}, "a.c") == []
    assert resolve_path({"a": [{"b": "x"}]}, "a[5].b") == []
    # 空路径不拆分任何段，直接返回原始对象（与 JS 版一致）
    assert resolve_path({}, "") == [{}]
    assert resolve_path({"a": 1}, "a.b") == []


def test_模型注册表_条目数与固定时间戳() -> None:
    entries = list_model_entries()
    assert len(entries) == 21
    assert len(PROFILES) == 9
    assert sum(len(profile.modes) for profile in PROFILES.values()) == 10
    for entry in entries:
        assert entry["object"] == "model"
        assert entry["created"] == BASE_CREATED == 1735689600
        assert entry["provider"] == entry["owned_by"]
        assert entry["provider_label"]
        assert entry["mode_label"]


def test_模型注册表_关键条目() -> None:
    entries = list_model_entries()
    gpt = next(entry for entry in entries if entry["id"] == "gpt-image-1")
    assert gpt["provider"] == "openai"
    assert gpt["provider_label"] == "OpenAI 兼容"
    assert gpt["mode"] == "images_generations"
    assert gpt["mode_label"] == "/v1/images/generations"
    assert gpt["is_default"] is True

    image = next(entry for entry in entries if entry["id"] == "image-01")
    assert image["provider"] == "minimax"
    assert image["mode"] == "image_generation"
    assert image["is_default"] is True

    # 非默认模型 is_default 为 False
    live = next(entry for entry in entries if entry["id"] == "image-01-live")
    assert live["is_default"] is False

    # 自定义厂商没有预置模型
    assert all(entry["provider"] != "custom" for entry in entries)


def test_模型查找() -> None:
    assert len(find_model_entries("image-01")) == 1
    assert len(find_model_entries("不存在的模型")) == 0
    assert find_model_entries("") == []
    assert resolve_model_entry("image-01") is not None
    assert resolve_model_entry("image-01")["provider"] == "minimax"
    assert resolve_model_entry("不存在的模型") is None


def test_尺寸换算_宽高_转_比例() -> None:
    assert size_to_ratio("1024x1024") == "1:1"
    assert size_to_ratio("1536x1024") == "3:2"
    assert size_to_ratio("1024x1536") == "2:3"
    assert size_to_ratio("1792x1024") == "7:4"
    assert size_to_ratio("不是尺寸") == ""
