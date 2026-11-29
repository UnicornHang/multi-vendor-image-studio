"""九厂商适配层接入既有 ImageProvider 契约的测试。

覆盖：请求构造（URL / headers / body）、响应解析、base64 与 URL 两条取字节路径、
SSRF 防护、模型级能力覆盖、上游错误文案映射。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from productflow_backend.application.contracts import PosterGenerationInput, ReferenceImageInput
from productflow_backend.domain.enums import PosterKind
from productflow_backend.infrastructure.image.vendor_provider import (
    VENDOR_MISSING_OUTPUT_MESSAGE,
    VENDOR_REQUEST_FAILURE_MESSAGE,
    VendorImageFetchError,
    VendorImageProvider,
    VendorUpstreamError,
    aspect_ratio_of,
    assert_public_url,
    decode_base64_image,
    is_public_ip,
    resolve_aspect_value,
    resolve_resolution_value,
)
from productflow_backend.infrastructure.provider_config import (
    ResolvedImageProviderConfig,
    create_provider_profile,
    resolve_image_provider_config,
    update_provider_binding,
)

PNG_BYTES = b"\x89PNG\r\n\x1a\nfake-png-bytes"


class RecordingTransport:
    """假传输层：记录请求并返回预置响应。"""

    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        url: str,
        headers: Any,
        body: Any,
        timeout: float,
    ) -> Any:
        self.calls.append(
            {"url": url, "headers": dict(headers), "body": dict(body), "timeout": timeout}
        )
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _config(**overrides: Any) -> ResolvedImageProviderConfig:
    values: dict[str, Any] = {
        "provider_kind": "vendor",
        "model": "image-01",
        "api_key": "sk-test-key",
        "base_url": "https://api.minimaxi.com",
        "vendor_provider_id": "minimax",
        "vendor_mode_id": "image_generation",
    }
    values.update(overrides)
    return ResolvedImageProviderConfig(**values)


def _poster(**overrides: Any) -> PosterGenerationInput:
    values: dict[str, Any] = {
        "product_name": "猫",
        "instruction": "a cat on a desk",
        "image_size": "1024x1024",
    }
    values.update(overrides)
    return PosterGenerationInput(**values)


def _provider(
    config: ResolvedImageProviderConfig,
    transport: RecordingTransport,
    *,
    image_fetcher: Any = None,
    resolver: Any = None,
) -> VendorImageProvider:
    return VendorImageProvider(
        config,
        transport=transport,
        image_fetcher=image_fetcher,
        resolver=resolver or (lambda host, port: ["93.184.216.34"]),
    )


def _fake_fetcher() -> Any:
    return lambda url: (PNG_BYTES, "image/png")


def test_vendor_请求构造符合厂商契约(configured_env: Path) -> None:
    transport = RecordingTransport({"data": {"image_urls": ["https://cdn.example.com/a.png"]}})
    provider = _provider(_config(), transport, image_fetcher=_fake_fetcher())

    payload, model = provider.generate_poster_image(_poster(), PosterKind.MAIN_IMAGE)

    assert model == "image-01"
    assert payload.bytes_data == PNG_BYTES
    assert payload.mime_type == "image/png"
    assert payload.kind == PosterKind.MAIN_IMAGE

    call = transport.calls[0]
    assert call["url"] == "https://api.minimaxi.com/v1/image_generation"
    assert call["headers"] == {
        "Content-Type": "application/json",
        "Authorization": "Bearer sk-test-key",
    }
    body = call["body"]
    assert body["model"] == "image-01"
    assert body["response_format"] == "url"
    assert body["n"] == 1
    assert body["prompt_optimizer"] is True
    # MiniMax 无清晰度时发 aspect_ratio
    assert body["aspect_ratio"] == "1:1"
    assert "width" not in body
    assert "a cat on a desk" in body["prompt"]


def test_vendor_鉴权头与前缀可被通道配置覆盖(configured_env: Path) -> None:
    transport = RecordingTransport({"data": {"image_urls": ["https://cdn.example.com/a.png"]}})
    config = _config(
        vendor_path="/v1/custom-generation",
        vendor_auth_header="x-api-key",
        vendor_auth_prefix="Token ",
    )
    _provider(config, transport, image_fetcher=_fake_fetcher()).generate_poster_image(
        _poster(), PosterKind.MAIN_IMAGE
    )

    call = transport.calls[0]
    assert call["url"] == "https://api.minimaxi.com/v1/custom-generation"
    assert call["headers"]["x-api-key"] == "Token sk-test-key"
    assert "Authorization" not in call["headers"]


def test_vendor_base64_响应直接解码成字节(configured_env: Path) -> None:
    transport = RecordingTransport({"data": {"images": ["QUJD"]}})
    provider = _provider(_config(), transport, image_fetcher=_fake_fetcher())

    payload, _ = provider.generate_poster_image(_poster(), PosterKind.MAIN_IMAGE)

    assert payload.bytes_data == b"ABC"
    assert payload.mime_type == "image/png"


def test_vendor_url_响应走二次下载(configured_env: Path) -> None:
    transport = RecordingTransport({"data": {"image_urls": ["https://cdn.example.com/a.png"]}})
    fetched: list[str] = []

    def fetcher(url: str) -> tuple[bytes, str]:
        fetched.append(url)
        return PNG_BYTES, "image/webp"

    provider = _provider(_config(), transport, image_fetcher=fetcher)
    payload, _ = provider.generate_poster_image(_poster(), PosterKind.MAIN_IMAGE)

    assert fetched == ["https://cdn.example.com/a.png"]
    assert payload.bytes_data == PNG_BYTES
    assert payload.mime_type == "image/webp"


def test_vendor_参考图进入_subject_reference(configured_env: Path, tmp_path: Path) -> None:
    reference_path = tmp_path / "ref.png"
    reference_path.write_bytes(PNG_BYTES)
    transport = RecordingTransport({"data": {"image_urls": ["https://cdn.example.com/a.png"]}})
    provider = _provider(_config(), transport, image_fetcher=_fake_fetcher())

    poster = _poster(
        reference_images=[
            ReferenceImageInput(
                path=reference_path,
                mime_type="image/png",
                filename="ref.png",
                role="character",
            )
        ]
    )
    provider.generate_poster_image(poster, PosterKind.MAIN_IMAGE)

    subject_reference = transport.calls[0]["body"]["subject_reference"]
    assert len(subject_reference) == 1
    assert subject_reference[0]["type"] == "character"
    assert subject_reference[0]["image_file"]


def test_vendor_上游错误映射为通用文案(configured_env: Path) -> None:
    transport = RecordingTransport(VendorUpstreamError("上游余额不足"))
    provider = _provider(_config(), transport, image_fetcher=_fake_fetcher())

    with pytest.raises(RuntimeError) as excinfo:
        provider.generate_poster_image(_poster(), PosterKind.MAIN_IMAGE)

    assert str(excinfo.value) == VENDOR_REQUEST_FAILURE_MESSAGE
    # 上游原文不透给用户
    assert "上游余额不足" not in str(excinfo.value)


def test_vendor_没有图片时报错(configured_env: Path) -> None:
    transport = RecordingTransport({})
    provider = _provider(_config(), transport, image_fetcher=_fake_fetcher())

    with pytest.raises(RuntimeError) as excinfo:
        provider.generate_poster_image(_poster(), PosterKind.MAIN_IMAGE)

    assert str(excinfo.value) == VENDOR_MISSING_OUTPUT_MESSAGE


def test_vendor_附加参数被合并进请求体(configured_env: Path) -> None:
    transport = RecordingTransport({"data": {"image_urls": ["https://cdn.example.com/a.png"]}})
    provider = _provider(
        _config(vendor_extra_json='{"watermark":false}'), transport, image_fetcher=_fake_fetcher()
    )

    provider.generate_poster_image(_poster(), PosterKind.MAIN_IMAGE)

    assert transport.calls[0]["body"]["watermark"] is False


def test_vendor_模型级能力覆盖生效(configured_env: Path) -> None:
    """dall-e-3 不支持 1024x1536，请求体里的 size 必须落在它自己的能力集合内。"""
    transport = RecordingTransport({"data": [{"url": "https://cdn.example.com/a.png"}]})
    provider = _provider(
        _config(
            provider_kind="vendor",
            model="dall-e-3",
            base_url="https://api.openai.com",
            vendor_provider_id="openai",
            vendor_mode_id="images_generations",
        ),
        transport,
        image_fetcher=_fake_fetcher(),
    )

    provider.generate_poster_image(_poster(image_size="1024x1536"), PosterKind.MAIN_IMAGE)

    size = transport.calls[0]["body"]["size"]
    assert size in {"1024x1024", "1792x1024", "1024x1792", "auto"}
    assert size != "1024x1536"


def test_vendor_质量取值受能力矩阵约束(configured_env: Path) -> None:
    transport = RecordingTransport({"data": [{"url": "https://cdn.example.com/a.png"}]})
    provider = _provider(
        _config(
            model="gpt-image-1",
            base_url="https://api.openai.com",
            vendor_provider_id="openai",
            vendor_mode_id="images_generations",
        ),
        transport,
        image_fetcher=_fake_fetcher(),
    )

    provider.generate_poster_image(_poster(tool_options={"quality": "hd"}), PosterKind.MAIN_IMAGE)
    # gpt-image-1 只支持 low/medium/high，hd 会被丢弃而不是发给上游
    assert "quality" not in transport.calls[0]["body"]

    provider.generate_poster_image(_poster(tool_options={"quality": "high"}), PosterKind.MAIN_IMAGE)
    assert transport.calls[1]["body"]["quality"] == "high"


def test_vendor_生成张数不超过_max_n(configured_env: Path) -> None:
    transport = RecordingTransport(
        {"data": {"image_urls": [f"https://cdn.example.com/{i}.png" for i in range(12)]}}
    )
    provider = _provider(_config(), transport, image_fetcher=_fake_fetcher())

    results = provider.generate_poster_images(_poster(), PosterKind.MAIN_IMAGE, 12)

    assert transport.calls[0]["body"]["n"] == 9
    assert len(results) == 9


def test_vendor_通道张数上限生效(configured_env: Path) -> None:
    transport = RecordingTransport(
        {"data": {"image_urls": [f"https://cdn.example.com/{i}.png" for i in range(5)]}}
    )
    provider = _provider(_config(vendor_count=2), transport, image_fetcher=_fake_fetcher())

    results = provider.generate_poster_images(_poster(), PosterKind.MAIN_IMAGE, 5)

    assert transport.calls[0]["body"]["n"] == 2
    assert len(results) == 2


def test_vendor_自定义模板模式(configured_env: Path) -> None:
    transport = RecordingTransport({"data": [{"url": "https://cdn.example.com/a.png"}]})
    config = _config(
        model="my-model",
        base_url="https://api.example.com",
        vendor_provider_id="custom",
        vendor_mode_id="custom",
        vendor_body_template='{"m":"{{model}}","p":"{{prompt}}","n":{{n}}}',
        vendor_resp_path="data[].url",
    )
    provider = _provider(config, transport, image_fetcher=_fake_fetcher())

    provider.generate_poster_image(_poster(), PosterKind.MAIN_IMAGE)

    body = transport.calls[0]["body"]
    assert body["m"] == "my-model"
    assert body["n"] == 1
    assert transport.calls[0]["url"] == "https://api.example.com/v1/images/generations"


def test_ssrf_私网与保留地址被拒绝() -> None:
    for url in (
        "http://127.0.0.1/a.png",
        "http://10.0.0.1/a.png",
        "http://192.168.1.1/a.png",
        "http://172.16.0.1/a.png",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/a.png",
        "file:///etc/passwd",
        "http://localhost/a.png",
        "http://printer.local/a.png",
    ):
        with pytest.raises(VendorImageFetchError):
            assert_public_url(url)


def test_ssrf_域名解析到私网同样被拒绝() -> None:
    with pytest.raises(VendorImageFetchError):
        assert_public_url("https://evil.example.com/a.png", resolver=lambda host, port: ["10.1.2.3"])

    with pytest.raises(VendorImageFetchError):
        assert_public_url("https://evil.example.com/a.png", resolver=lambda host, port: [])

    # 解析到公网地址则放行
    assert_public_url("https://cdn.example.com/a.png", resolver=lambda host, port: ["93.184.216.34"])


def test_ssrf_ip_判定() -> None:
    assert is_public_ip("93.184.216.34") is True
    assert is_public_ip("127.0.0.1") is False
    assert is_public_ip("10.1.2.3") is False
    assert is_public_ip("::1") is False
    assert is_public_ip("::ffff:127.0.0.1") is False
    assert is_public_ip("not-an-ip") is False


def test_vendor_私网图片地址被拦截(configured_env: Path) -> None:
    transport = RecordingTransport({"data": {"image_urls": ["http://127.0.0.1/internal.png"]}})
    # 不注入假 fetcher：走真实防护路径（拦截发生在发起请求之前）
    provider = _provider(_config(), transport)

    with pytest.raises(RuntimeError) as excinfo:
        provider.generate_poster_image(_poster(), PosterKind.MAIN_IMAGE)

    assert str(excinfo.value) == VENDOR_REQUEST_FAILURE_MESSAGE


def test_base64_解码兼容_data_url_前缀() -> None:
    assert decode_base64_image("QUJD") == (b"ABC", "image/png")
    assert decode_base64_image("data:image/jpeg;base64,QUJD") == (b"ABC", "image/jpeg")


def test_比例映射覆盖三种厂商写法() -> None:
    assert resolve_aspect_value(["1:1", "16:9"], "1024x1024") == "1:1"
    assert resolve_aspect_value(["1:1", "16:9", "2:3"], "1024x1536") == "2:3"
    assert resolve_aspect_value(["1024x1024", "1536x1024", "1024x1536", "auto"], "1024x1536") == (
        "1024x1536"
    )
    assert resolve_aspect_value(["1024*1024", "1024*1792", "1792*1024"], "1024x1024") == "1024*1024"
    # 比例对不上时回落到第一个可选值
    assert resolve_aspect_value(["1024*1024", "1024*1792"], "1024x1536") == "1024*1024"
    assert resolve_aspect_value(["1:1", "16:9"], "1024x1536") == "1:1"
    # 厂商没有可选比例时原样返回
    assert resolve_aspect_value([], "1024x1024") == "1024x1024"


def test_比例归一() -> None:
    assert aspect_ratio_of("1024x1536") == "2:3"
    assert aspect_ratio_of("1024*1536") == "2:3"
    assert aspect_ratio_of("2:3") == "2:3"
    assert aspect_ratio_of("16:9") == "16:9"
    assert aspect_ratio_of("") == ""


def test_清晰度档位映射() -> None:
    assert resolve_resolution_value(["1K", "1.5K", "2K"], "1024x1024") == "1K"
    assert resolve_resolution_value(["1K", "1.5K", "2K"], "1024x1536") == "1.5K"
    assert resolve_resolution_value(["1K", "2K", "4K"], "2048x2048") == "2K"
    # 厂商没有档位时返回空串
    assert resolve_resolution_value([], "1024x1024") == ""
    assert resolve_resolution_value(["1K"], "1:1") == ""


def test_vendor_通道配置落库并解析(db_session: Any) -> None:
    """档案级配置 + 绑定级配置 → 解析后的图片供应商配置。"""
    profile = create_provider_profile(
        db_session,
        name="MiniMax 通道",
        base_url="https://api.minimaxi.com",
        api_key="sk-test-key",
        capabilities=["image_vendor"],
        provider_type="vendor",
        config={
            "path": "/v1/image_generation",
            "auth_header": "Authorization",
            "auth_prefix": "Bearer ",
            "body_template": '{"model":"{{model}}"}',
            "resp_path": "data[].url",
        },
    )
    update_provider_binding(
        db_session,
        purpose="image",
        provider_kind="vendor",
        provider_profile_id=profile.id,
        model_settings={
            "model": "image-01",
            "vendor_provider_id": "minimax",
            "vendor_mode_id": "image_generation",
            "aspect": "1:1",
            "quality": "",
            "seed": "42",
            "n": 2,
        },
        config={"extra_json": '{"watermark":false}', "enabled": True, "priority": 5},
    )

    resolved = resolve_image_provider_config()

    assert resolved.provider_kind == "vendor"
    assert resolved.vendor_provider_id == "minimax"
    assert resolved.vendor_mode_id == "image_generation"
    assert resolved.model == "image-01"
    assert resolved.base_url == "https://api.minimaxi.com"
    assert resolved.api_key == "sk-test-key"
    assert resolved.vendor_path == "/v1/image_generation"
    assert resolved.vendor_auth_header == "Authorization"
    assert resolved.vendor_auth_prefix == "Bearer "
    assert resolved.vendor_body_template == '{"model":"{{model}}"}'
    assert resolved.vendor_resp_path == "data[].url"
    assert resolved.vendor_extra_json == '{"watermark":false}'
    assert resolved.vendor_aspect == "1:1"
    assert resolved.vendor_seed == "42"
    assert resolved.vendor_count == 2
    assert resolved.vendor_channel_enabled is True
    assert resolved.vendor_channel_priority == 5


def test_vendor_通道绑定拒绝未知模式(db_session: Any) -> None:
    profile = create_provider_profile(
        db_session,
        name="未知模式通道",
        base_url="https://api.example.com",
        api_key="sk-test-key",
        capabilities=["image_vendor"],
        provider_type="vendor",
    )
    with pytest.raises(ValueError, match="未知的九厂商图片模式"):
        update_provider_binding(
            db_session,
            purpose="image",
            provider_kind="vendor",
            provider_profile_id=profile.id,
            model_settings={
                "model": "m",
                "vendor_provider_id": "minimax",
                "vendor_mode_id": "不存在的模式",
            },
            config={},
        )


def test_vendor_档案类型与能力必须匹配(db_session: Any) -> None:
    with pytest.raises(ValueError, match="只支持九厂商图片能力"):
        create_provider_profile(
            db_session,
            name="错误能力",
            base_url="https://api.example.com",
            api_key="sk-test-key",
            capabilities=["image_google_gemini"],
            provider_type="vendor",
        )
    with pytest.raises(ValueError, match="不支持九厂商图片能力"):
        create_provider_profile(
            db_session,
            name="错误能力",
            base_url="https://api.example.com",
            api_key="sk-test-key",
            capabilities=["image_vendor"],
            provider_type="openai_compatible",
        )


def test_vendor_档案请求体模板必须是合法_json(db_session: Any) -> None:
    with pytest.raises(ValueError, match="请求体模板不是合法 JSON"):
        create_provider_profile(
            db_session,
            name="坏模板",
            base_url="https://api.example.com",
            api_key="sk-test-key",
            capabilities=["image_vendor"],
            provider_type="vendor",
            config={"body_template": "{oops"},
        )
