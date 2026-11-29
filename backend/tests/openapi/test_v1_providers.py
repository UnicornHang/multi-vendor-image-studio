"""``GET /v1/providers``：渠道列表（不含密钥）。"""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from productflow_backend.infrastructure.db.models import ProviderProfile

SECRET = "sk-super-secret-provider-key"


def _create_profile(db_session: Session) -> ProviderProfile:
    profile = ProviderProfile(
        name="OpenAI 兼容供应商",
        provider_type="openai_compatible",
        base_url="https://api.example.com",
        api_key=SECRET,
        capabilities_json=["image_images"],
        default_models_json={"model": "gpt-image-1"},
        config_json={"vendor": "openai", "mode": "images_generations", "priority": 10},
        enabled=True,
    )
    db_session.add(profile)
    db_session.commit()
    return profile


def test_providers_lists_channels_without_secrets(
    client: TestClient,
    auth_headers: dict[str, str],
    db_session: Session,
) -> None:
    _create_profile(db_session)

    response = client.get("/v1/providers", headers=auth_headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["object"] == "list"
    assert payload["data"], "至少要能看到已配置的供应商档案"

    entry = payload["data"][0]
    assert entry["provider"] == "openai"
    assert entry["mode"] == "images_generations"
    assert entry["priority"] == 10
    assert entry["has_key"] is True
    assert entry["models"] == ["gpt-image-1"]
    assert entry["base_url"] == "https://api.example.com"

    text = response.text
    assert SECRET not in text
    assert "api_key" not in text
    assert "key_hash" not in text


def test_providers_entries_have_stable_shape(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get("/v1/providers", headers=auth_headers)

    assert response.status_code == 200
    for entry in response.json()["data"]:
        assert {
            "id",
            "name",
            "provider",
            "provider_label",
            "mode",
            "mode_label",
            "purpose",
            "provider_kind",
            "provider_type",
            "capabilities",
            "models",
            "base_url",
            "enabled",
            "priority",
            "has_key",
        } == set(entry)


def test_providers_requires_api_key(client: TestClient, assert_openai_error) -> None:
    response = client.get("/v1/providers")

    assert response.status_code == 401
    assert_openai_error(response.json(), status_code=401, error_type="authentication_error")
