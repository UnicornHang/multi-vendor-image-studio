"""``GET /v1/models``：跨厂商模型注册表。"""

from __future__ import annotations

import pytest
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


def test_models_method_not_allowed_uses_openai_envelope(
    client: TestClient,
    auth_headers: dict[str, str],
    assert_openai_error,
) -> None:
    response = client.post("/v1/models", headers=auth_headers)

    assert response.status_code == 405
    assert_openai_error(response.json(), status_code=405, error_type="invalid_request_error")


def test_unexpected_error_inside_v1_returns_openai_500(
    client: TestClient,
    auth_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    assert_openai_error,
) -> None:
    """端点内部兜底：意外异常收敛成 OpenAI 500 信封，且不注册全局 catch-all 处理器。"""

    def _boom() -> list[dict]:
        raise RuntimeError("内部实现炸了：不该出现在对外响应里")

    monkeypatch.setattr("productflow_backend.presentation.routes.v1.list_models", _boom)

    response = client.get("/v1/models", headers=auth_headers)

    assert response.status_code == 500
    assert_openai_error(response.json(), status_code=500, error_type="server_error", code="server_error")


def test_app_does_not_register_catch_all_exception_handler(client: TestClient) -> None:
    """仓库合同：不注册 catch-all 的 ``Exception`` 处理器（会改动全局兜底语义）。"""

    app = client.app
    assert Exception not in app.exception_handlers
    assert ValueError not in app.exception_handlers
