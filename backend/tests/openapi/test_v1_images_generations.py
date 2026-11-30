"""``POST /v1/images/generations``：OpenAI 兼容生图。"""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from productflow_backend.application.openapi import usage as usage_app
from productflow_backend.infrastructure.db.models import ProviderBinding, ProviderProfile

_PNG_BYTES = b"\x89PNG\r\n\x1a\nfake-png-bytes"


def _post(client: TestClient, headers: dict[str, str], body: dict) -> object:
    return client.post("/v1/images/generations", headers=headers, json=body)


def test_generation_succeeds_with_mock_provider(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = _post(
        client,
        auth_headers,
        {"model": "gpt-image-1", "prompt": "一只戴帽子的小狗", "size": "1024x1024", "n": 1},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert isinstance(payload["created"], int)
    assert payload["model"] == "gpt-image-1"
    assert payload["provider"] == "openai"
    assert payload["usage"]["images"] == 1
    assert payload["usage"]["requests"] == 1
    assert payload["usage"]["latency_ms"] >= 0

    assert len(payload["data"]) == 1
    item = payload["data"][0]
    # OpenAI 形状：data 项只带 url 或 b64_json 其中之一，不同时出现另一个的 null。
    assert "b64_json" in item
    assert "url" not in item
    raw = base64.b64decode(item["b64_json"])
    assert raw.startswith(b"\x89PNG")


def test_generation_accepts_multimodal_prompt_array(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = _post(
        client,
        auth_headers,
        {
            "model": "gpt-image-1",
            "prompt": [{"type": "text", "text": "一只猫"}, {"type": "text", "text": "在屋顶上"}],
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"][0]["b64_json"]


def test_generation_caps_n_by_capability(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = _post(client, auth_headers, {"model": "gpt-image-1", "prompt": "猫", "n": 99})

    assert response.status_code == 200, response.text
    # 能力矩阵里 max_n = 9；mock 通道逐张生成，因此返回 9 张。
    assert len(response.json()["data"]) == 9
    assert response.json()["usage"]["images"] == 9


def test_generation_requires_model(client: TestClient, auth_headers: dict[str, str], assert_openai_error) -> None:
    response = _post(client, auth_headers, {"prompt": "猫"})

    assert response.status_code == 400
    assert_openai_error(response.json(), status_code=400, error_type="invalid_request_error", code="missing_model")


def test_generation_rejects_unsupported_size(
    client: TestClient,
    auth_headers: dict[str, str],
    assert_openai_error,
) -> None:
    response = _post(client, auth_headers, {"model": "gpt-image-1", "prompt": "猫", "size": "512x512"})

    assert response.status_code == 400
    assert_openai_error(
        response.json(),
        status_code=400,
        error_type="invalid_request_error",
        code="unsupported_size",
    )


def test_generation_rejects_unsupported_quality(
    client: TestClient,
    auth_headers: dict[str, str],
    assert_openai_error,
) -> None:
    response = _post(client, auth_headers, {"model": "gpt-image-1", "prompt": "猫", "quality": "ultra"})

    assert response.status_code == 400
    assert_openai_error(
        response.json(),
        status_code=400,
        error_type="invalid_request_error",
        code="unsupported_quality",
    )


def test_generation_rejects_unsupported_response_format(
    client: TestClient,
    auth_headers: dict[str, str],
    assert_openai_error,
) -> None:
    response = _post(client, auth_headers, {"model": "gpt-image-1", "prompt": "猫", "response_format": "png"})

    assert response.status_code == 400
    assert_openai_error(
        response.json(),
        status_code=400,
        error_type="invalid_request_error",
        code="unsupported_response_format",
    )


def test_generation_rejects_unsupported_reference_image(
    client: TestClient,
    auth_headers: dict[str, str],
    demo_reference_base64: str,
    assert_openai_error,
) -> None:
    response = _post(
        client,
        auth_headers,
        {"model": "gpt-image-1", "prompt": "猫", "reference_image": demo_reference_base64},
    )

    assert response.status_code == 400
    assert_openai_error(
        response.json(),
        status_code=400,
        error_type="invalid_request_error",
        code="reference_unsupported",
    )


def test_generation_accepts_reference_image_when_supported(
    client: TestClient,
    auth_headers: dict[str, str],
    demo_reference_base64: str,
) -> None:
    response = _post(
        client,
        auth_headers,
        {"model": "image-01", "prompt": "猫", "reference_image": demo_reference_base64, "reference_type": "character"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"][0]["b64_json"]
    assert response.json()["provider"] == "minimax"


def test_generation_unknown_model_returns_404(
    client: TestClient,
    auth_headers: dict[str, str],
    assert_openai_error,
) -> None:
    response = _post(client, auth_headers, {"model": "no-such-model", "prompt": "猫"})

    assert response.status_code == 404
    assert_openai_error(
        response.json(),
        status_code=404,
        error_type="invalid_request_error",
        code="model_not_found",
    )


def test_generation_unknown_provider_returns_400(
    client: TestClient,
    auth_headers: dict[str, str],
    assert_openai_error,
) -> None:
    response = _post(client, auth_headers, {"model": "gpt-image-1", "provider": "nope", "prompt": "猫"})

    assert response.status_code == 400
    assert_openai_error(
        response.json(),
        status_code=400,
        error_type="invalid_request_error",
        code="unknown_provider",
    )


def test_generation_accepts_explicit_provider_and_mode(
    client: TestClient,
    auth_headers: dict[str, str],
) -> None:
    response = _post(
        client,
        auth_headers,
        {"model": "gpt-image-1", "provider": "openai", "mode": "images_generations", "prompt": "猫"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["provider"] == "openai"


def test_generation_rejects_malformed_body(
    client: TestClient,
    auth_headers: dict[str, str],
    assert_openai_error,
) -> None:
    response = client.post(
        "/v1/images/generations",
        headers={**auth_headers, "content-type": "application/json"},
        content=b"[1, 2, 3]",
    )

    assert response.status_code == 400
    assert_openai_error(response.json(), status_code=400, error_type="invalid_request_error")


def test_generation_goes_through_vendor_channel(
    client: TestClient,
    auth_headers: dict[str, str],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``/v1`` 走共享通道里的九厂商运行时：请求体由适配层拼，上游响应被解析成图片。"""

    profile = ProviderProfile(
        name="OpenAI 兼容通道",
        provider_type="vendor",
        base_url="https://api.openai.com",
        api_key="sk-test-key",
        capabilities_json=["image_vendor"],
        config_json={"path": "/v1/images/generations", "auth_header": "Authorization", "auth_prefix": "Bearer "},
        enabled=True,
    )
    db_session.add(profile)
    db_session.commit()
    db_session.add(
        ProviderBinding(
            purpose="image",
            provider_kind="vendor",
            provider_profile_id=profile.id,
            model_settings_json={
                "vendor_provider_id": "openai",
                "vendor_mode_id": "images_generations",
                "model": "gpt-image-1",
            },
            config_json={"enabled": True, "priority": 10},
        )
    )
    db_session.commit()

    calls: list[dict] = []

    def fake_transport(url, headers, body, timeout):
        calls.append({"url": url, "headers": dict(headers), "body": dict(body)})
        return {"data": [{"b64_json": base64.b64encode(_PNG_BYTES).decode("ascii")}]}

    monkeypatch.setattr(
        "productflow_backend.infrastructure.image.vendor_provider.default_vendor_transport",
        fake_transport,
    )

    response = _post(
        client,
        auth_headers,
        {"model": "gpt-image-1", "prompt": "一只猫", "size": "1024x1024", "n": 1},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["provider"] == "openai"
    assert base64.b64decode(payload["data"][0]["b64_json"]) == _PNG_BYTES

    assert len(calls) == 1
    call = calls[0]
    assert call["url"] == "https://api.openai.com/v1/images/generations"
    assert call["headers"]["Authorization"] == "Bearer sk-test-key"
    assert call["body"]["model"] == "gpt-image-1"
    assert call["body"]["n"] == 1
    assert call["body"]["size"] == "1024x1024"


def test_generation_requires_api_key(client: TestClient, assert_openai_error) -> None:
    response = _post(client, {}, {"model": "gpt-image-1", "prompt": "猫"})

    assert response.status_code == 401
    assert_openai_error(response.json(), status_code=401, error_type="authentication_error")


def test_generation_returns_429_when_quota_insufficient(
    client: TestClient,
    auth_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    assert_openai_error,
) -> None:
    monkeypatch.setattr(
        usage_app,
        "read_merchant_quota",
        lambda session, merchant_id: usage_app.QuotaSnapshot(limit=0, used=0),
    )

    response = _post(client, auth_headers, {"model": "gpt-image-1", "prompt": "猫"})

    assert response.status_code == 429
    assert_openai_error(
        response.json(),
        status_code=429,
        error_type="insufficient_quota",
        code="insufficient_quota",
    )


def test_quota_seam_is_inactive_until_p5_lands(db_session: Session, merchant) -> None:
    """P5 的额度表还没落地：不扣减、不拦截，但接缝是明确的。"""

    assert usage_app.quota_table_available(db_session) is False
    assert usage_app.read_merchant_quota(db_session, merchant.id) is None
    assert usage_app.ensure_quota_available(db_session, merchant.id, images=3) is None
