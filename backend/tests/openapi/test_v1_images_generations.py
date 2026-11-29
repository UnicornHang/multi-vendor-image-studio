"""``POST /v1/images/generations``：OpenAI 兼容生图。"""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from productflow_backend.application.openapi import usage as usage_app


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
    assert "b64_json" in item
    assert item["url"] is None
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
