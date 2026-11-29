"""``GET /v1/models``：跨厂商模型注册表。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from productflow_backend.infrastructure.image.vendor import list_model_entries


def test_models_returns_registry_entries(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/v1/models", headers=auth_headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["object"] == "list"
    assert isinstance(payload["data"], list)
    assert payload["data"], "模型注册表不应为空"

    expected = list_model_entries()
    assert len(payload["data"]) == len(expected)

    entry = payload["data"][0]
    assert set(entry) == {
        "id",
        "object",
        "created",
        "owned_by",
        "provider",
        "provider_label",
        "mode",
        "mode_label",
        "is_default",
        "capabilities",
    }
    assert entry["object"] == "model"
    assert isinstance(entry["created"], int)
    assert entry["owned_by"] == entry["provider"]
    assert isinstance(entry["capabilities"], dict)
    assert {
        "aspect",
        "quality",
        "response_format",
        "negative_mode",
        "seed",
        "optimizer",
        "reference",
        "max_n",
    } <= set(entry["capabilities"])


def test_models_contains_cross_vendor_entries(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/v1/models", headers=auth_headers)

    providers = {entry["provider"] for entry in response.json()["data"]}
    assert "openai" in providers
    assert "minimax" in providers
    assert len(providers) >= 2


def test_models_requires_api_key(client: TestClient, assert_openai_error) -> None:
    response = client.get("/v1/models")

    assert response.status_code == 401
    assert_openai_error(response.json(), status_code=401, error_type="authentication_error")


def test_models_unknown_path_uses_openai_envelope(client: TestClient, auth_headers: dict[str, str]) -> None:
    """``/v1`` 前缀下的未知路由也要用 OpenAI 信封，避免协议面出现两种错误格式。"""

    response = client.get("/v1/not-a-real-endpoint", headers=auth_headers)

    assert response.status_code == 404
    assert "error" in response.json()
