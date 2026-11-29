"""厂商适配层测试（请求体 / 响应取值）。

移植自 ``legacy/vue-node/server/test/adapters.test.js`` 与
``legacy/vue-node/server/test/providers.test.js``，断言值与 JS 版一致。
"""

from __future__ import annotations

import pytest

from productflow_backend.infrastructure.image.vendor import (
    PROFILES,
    VendorContext,
    VendorRef,
    build_context,
    build_headers,
    build_payload,
    build_url,
    extract_items,
    pick_error_message,
)


def _mode(provider_id: str, index: int = 0):
    return PROFILES[provider_id].modes[index]


def _dicts(items) -> list[dict[str, str]]:
    return [item.to_dict() for item in items]


def test_minimax_请求体与图片取值() -> None:
    mm = _mode("minimax")
    ctx = VendorContext(
        model="image-01",
        prompt="a girl",
        negative="blurry",
        aspect="16:9",
        n=2,
        quality="",
        responseFormat="url",
        optimizer=True,
        seed="42",
        ref=VendorRef(type="character", base64="BASE64DATA"),
    )
    assert mm.build(ctx) == {
        "model": "image-01",
        "prompt": "a girl",
        "aspect_ratio": "16:9",
        "response_format": "url",
        "n": 2,
        "prompt_optimizer": True,
        "seed": 42,
        "negative_prompt": "blurry",
        "subject_reference": [{"type": "character", "image_file": "BASE64DATA"}],
    }
    assert _dicts(extract_items(mm, {"data": {"image_urls": ["https://x/a.png"]}})) == [
        {"src": "https://x/a.png", "type": "url"}
    ]
    assert _dicts(extract_items(mm, {"data": {"images": ["QUJD"]}})) == [
        {"src": "data:image/png;base64,QUJD", "type": "base64"}
    ]


def test_openai_兼容_gpt_image_1_剔除_response_format() -> None:
    oa = _mode("openai")
    assert oa.build(
        VendorContext(
            model="gpt-image-1",
            prompt="cat",
            aspect="1024x1024",
            n=1,
            quality="high",
            responseFormat="b64_json",
            seed="",
        )
    ) == {"model": "gpt-image-1", "prompt": "cat", "n": 1, "size": "1024x1024", "quality": "high"}
    assert (
        oa.build(
            VendorContext(
                model="dall-e-3",
                prompt="cat",
                aspect="auto",
                n=1,
                quality="hd",
                responseFormat="url",
                seed="7",
            )
        )["response_format"]
        == "url"
    )
    assert _dicts(extract_items(oa, {"data": [{"url": "https://x/b.png"}]})) == [
        {"src": "https://x/b.png", "type": "url"}
    ]
    assert _dicts(extract_items(oa, {"data": [{"b64_json": "QUJD"}]})) == [
        {"src": "data:image/png;base64,QUJD", "type": "base64"}
    ]


def test_gemini_imagen_请求体与图片取值() -> None:
    im = _mode("gemini")
    assert im.build(
        VendorContext(
            model="imagen-3.0-generate-002",
            prompt="sunset",
            negative="text",
            aspect="1:1",
            n=1,
        )
    ) == {
        "instances": [{"prompt": "sunset"}],
        "parameters": {"sampleCount": 1, "aspectRatio": "1:1", "negativePrompt": "text"},
    }
    assert _dicts(
        extract_items(im, {"predictions": [{"mimeType": "image/png", "bytesBase64Encoded": "QUJD"}]})
    ) == [{"src": "data:image/png;base64,QUJD", "type": "base64"}]


def test_gemini_图像模型_请求体与图片取值() -> None:
    gi = _mode("gemini", 1)
    assert gi.build(
        VendorContext(model="gemini-2.5-flash-image", prompt="fox", aspect="3:2", n=1)
    ) == {
        "contents": [{"role": "user", "parts": [{"text": "fox"}]}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": "3:2"},
        },
    }
    assert _dicts(
        extract_items(
            gi,
            {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": "QUJD"}}]}}]},
        )
    ) == [{"src": "data:image/png;base64,QUJD", "type": "base64"}]


def test_自定义模板_占位符替换() -> None:
    cs = _mode("custom")
    body = cs.build(
        VendorContext(
            model="m1",
            prompt="p1",
            negative="n1",
            aspect="1:1",
            n=3,
            seed="",
            quality="q",
            bodyTemplate=(
                '{"m":"{{model}}","p":"{{prompt}}","n":{{n}},'
                '"neg":"{{negative}}","ref":"{{refBase64}}"}'
            ),
        )
    )
    assert body == {"m": "m1", "p": "p1", "n": 3, "neg": "n1", "ref": ""}


def test_自定义模板_解析失败给出可读错误() -> None:
    cs = _mode("custom")
    with pytest.raises(ValueError, match="请求体模板解析失败"):
        cs.build(VendorContext(model="m1", prompt="p", bodyTemplate="{oops}"))


def test_openai_同构厂商_siliconflow_与_智谱_请求体一致() -> None:
    for provider_id in ("siliconflow", "zhipu"):
        mode = _mode(provider_id)
        body = mode.build(
            VendorContext(
                model=mode.defaults["model"],
                prompt="a cat",
                aspect="1024x1024",
                n=1,
                quality="",
                responseFormat="url",
                seed="",
            )
        )
        assert body["model"] == mode.defaults["model"]
        assert body["prompt"] == "a cat"
        assert body["size"] == "1024x1024"
        assert body["n"] == 1
        assert _dicts(extract_items(mode, {"data": [{"url": "https://x/a.png"}]})) == [
            {"src": "https://x/a.png", "type": "url"}
        ]
        assert _dicts(extract_items(mode, {"data": [{"b64_json": "QUJD"}]})) == [
            {"src": "data:image/png;base64,QUJD", "type": "base64"}
        ]


def test_火山方舟_响应取值同_openai_但尺寸走_seedream_规则() -> None:
    mode = _mode("ark")
    body = mode.build(
        VendorContext(
            model="doubao-seedream-4-0-250828",
            prompt="a cat",
            aspect="1:1",
            n=1,
            quality="",
            responseFormat="url",
            seed="",
        )
    )
    assert body["size"] == "2048x2048"  # 未选清晰度时用厂商默认 2K
    assert "1024x1024" not in body["size"]
    assert _dicts(extract_items(mode, {"data": [{"url": "https://x/a.png"}]})) == [
        {"src": "https://x/a.png", "type": "url"}
    ]


def test_火山方舟_默认地址指向_ark_开放平台() -> None:
    defaults = _mode("ark").defaults
    assert defaults["baseUrl"] == "https://ark.cn-beijing.volces.com/api/v3"
    assert defaults["path"] == "/images/generations"


def test_阿里百炼_input_parameters_结构与_output_results_取图() -> None:
    mode = _mode("dashscope")
    body = mode.build(
        VendorContext(
            model="wanx-v1",
            prompt="山",
            negative="水",
            aspect="1024*1024",
            n=2,
            seed="",
        )
    )
    assert body == {
        "model": "wanx-v1",
        "input": {"prompt": "山"},
        "parameters": {"size": "1024*1024", "n": 2, "negative_prompt": "水"},
    }
    assert _dicts(extract_items(mode, {"output": {"results": [{"url": "https://x/wanx.png"}]}})) == [
        {"src": "https://x/wanx.png", "type": "url"}
    ]


def test_stability_aspect_ratio_与_image_字段_base64() -> None:
    mode = _mode("stability")
    body = mode.build(
        VendorContext(
            model="stable-image-core",
            prompt="cat",
            negative="dog",
            aspect="16:9",
            n=1,
            seed="7",
        )
    )
    assert body == {
        "prompt": "cat",
        "aspect_ratio": "16:9",
        "output_format": "png",
        "seed": 7,
        "negative_prompt": "dog",
    }
    assert _dicts(extract_items(mode, {"image": "QUJD", "output_format": "png"})) == [
        {"src": "data:image/png;base64,QUJD", "type": "base64"}
    ]


def test_厂商目录_已注册的厂商与默认地址() -> None:
    expected = {
        "minimax": "https://api.minimaxi.com",
        "openai": "https://api.openai.com",
        "ark": "https://ark.cn-beijing.volces.com/api/v3",
        "siliconflow": "https://api.siliconflow.cn/v1",
        "zhipu": "https://open.bigmodel.cn/api/paas/v4",
        "dashscope": "https://dashscope.aliyuncs.com/api/v1",
        "stability": "https://api.stability.ai",
        "gemini": "https://generativelanguage.googleapis.com",
        "custom": "https://api.example.com",
    }
    for provider_id, base_url in expected.items():
        assert provider_id in PROFILES, f"缺少厂商 {provider_id}"
        assert PROFILES[provider_id].modes[0].defaults["baseUrl"] == base_url
        assert PROFILES[provider_id].label, f"厂商 {provider_id} 缺少标题"
    # 每个厂商都必须有可用的 build / extract
    for provider_id, profile in PROFILES.items():
        for mode in profile.modes:
            assert callable(mode.build), f"{provider_id}/{mode.id} 缺少 build"
            assert callable(mode.extract), f"{provider_id}/{mode.id} 缺少 extract"


def test_build_context_负向提示词只在_field_模式下保留() -> None:
    mode = _mode("minimax")
    options = {
        "config": {"model": "image-01", "aspect": "1:1", "responseFormat": "url"},
        "prompt": "a girl",
        "negative": "blurry",
        "negativeMode": "field",
    }
    assert build_context(options, mode).negative == "blurry"
    options["negativeMode"] = "inline"
    assert build_context(options, mode).negative == ""
    options["negativeMode"] = ""
    assert build_context(options, mode).negative == ""


def test_build_context_仅在模式支持时带上参考图() -> None:
    minimax = _mode("minimax")
    openai = _mode("openai")
    options = {
        "config": {"model": "image-01", "aspect": "1:1", "responseFormat": "url"},
        "prompt": "a girl",
        "ref": {"type": "character", "base64": "BASE64DATA"},
    }
    assert build_context(options, minimax).ref is not None
    assert build_context(options, openai).ref is None


def test_build_context_生成张数被夹在_1_到_9() -> None:
    mode = _mode("minimax")
    base = {"config": {"model": "image-01", "aspect": "1:1"}}
    assert build_context({**base, "config": {**base["config"], "n": 0}}, mode).n == 1
    assert build_context({**base, "config": {**base["config"], "n": "3"}}, mode).n == 3
    assert build_context({**base, "config": {**base["config"], "n": 99}}, mode).n == 9
    assert build_context({**base, "config": {**base["config"], "n": "abc"}}, mode).n == 1
    assert build_context(base, mode).n == 1


def test_build_url_拼接地址并替换_model_占位符() -> None:
    assert (
        build_url(
            {
                "baseUrl": "https://api.openai.com",
                "path": "/v1/images/generations",
                "model": "gpt-image-1",
            }
        )
        == "https://api.openai.com/v1/images/generations"
    )
    # 结尾多余的斜杠会被去掉，路径缺少前导斜杠会补上
    assert (
        build_url({"baseUrl": "https://api.x.com///", "path": "v1/images", "model": "m"})
        == "https://api.x.com/v1/images"
    )
    # {model} 占位符替换成 URL 编码后的模型名
    assert (
        build_url(
            {
                "baseUrl": "https://api.x.com",
                "path": "/v1beta/models/{model}:predict",
                "model": "imagen 3.0",
            }
        )
        == "https://api.x.com/v1beta/models/imagen%203.0:predict"
    )


def test_build_headers_鉴权头加_json() -> None:
    headers = build_headers({"authHeader": "Authorization", "authPrefix": "Bearer "}, "sk-test-key")
    assert headers == {"Content-Type": "application/json", "Authorization": "Bearer sk-test-key"}
    # Gemini 用 x-goog-api-key，且没有前缀
    gemini_headers = build_headers({"authHeader": "x-goog-api-key", "authPrefix": ""}, "key-123")
    assert gemini_headers == {"Content-Type": "application/json", "x-goog-api-key": "key-123"}
    # 没有 authHeader 时只带 Content-Type
    assert build_headers({}, "key") == {"Content-Type": "application/json"}


def test_build_payload_合并附加参数() -> None:
    mode = _mode("openai")
    ctx = VendorContext(model="gpt-image-1", prompt="cat", aspect="1024x1024", n=1)
    payload = build_payload(mode, ctx, '{"size":"999x999","extra":1}')
    assert payload["size"] == "999x999"
    assert payload["extra"] == 1
    assert payload["model"] == "gpt-image-1"
    # 空字符串 / 非法 JSON
    assert build_payload(mode, ctx, "")["size"] == "1024x1024"
    with pytest.raises(ValueError, match="附加参数 JSON 解析失败"):
        build_payload(mode, ctx, "not json")


def test_pick_error_message_兼容各家错误结构() -> None:
    assert pick_error_message({"error": {"message": "bad key"}}, "") == "bad key"
    assert (
        pick_error_message({"base_resp": {"status_msg": "insufficient balance"}}, "")
        == "insufficient balance"
    )
    assert pick_error_message({"message": "boom"}, "") == "boom"
    assert pick_error_message({"error": {"error": {"message": "nested"}}}, "") == "nested"
    assert pick_error_message({}, "plain text") == "plain text"
    assert len(pick_error_message({}, "x" * 500)) == 400


def test_extract_遇到脏数据返回空列表而不是崩溃() -> None:
    mode = _mode("openai")
    # data 不是数组（JS 原版会抛 TypeError）
    assert extract_items(mode, {"data": {"image_urls": []}}, None) == []
    assert extract_items(mode, {}, None) == []
    assert extract_items(mode, None, None) == []
