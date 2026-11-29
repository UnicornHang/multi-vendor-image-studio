"""API Key 的签发与校验。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from productflow_backend.application.openapi import ALL_SCOPES, SCOPE_IMAGES_GENERATE
from productflow_backend.application.openapi import keys as keys_app
from productflow_backend.infrastructure.db.identity_models import ApiKey, Merchant


def test_issue_api_key_returns_plaintext_once_and_stores_only_hash(db_session: Session, merchant: Merchant) -> None:
    issued = keys_app.issue_api_key(
        db_session,
        merchant_id=merchant.id,
        name="生产密钥",
        scopes=list(ALL_SCOPES),
    )

    assert issued.plaintext.startswith("pf_live_")
    assert issued.record.key_prefix == issued.plaintext[: keys_app.API_KEY_LOOKUP_PREFIX_LENGTH]
    assert issued.record.key_hash != issued.plaintext
    assert issued.record.key_hash == keys_app.hash_api_key(issued.plaintext)
    assert issued.record.merchant_id == merchant.id
    assert list(issued.record.scopes) == list(ALL_SCOPES)
    assert issued.record.revoked_at is None

    stored = db_session.query(ApiKey).filter(ApiKey.id == issued.record.id).one()
    assert stored.key_hash != issued.plaintext
    assert issued.plaintext not in stored.key_hash


def test_issue_api_key_rejects_unknown_merchant(db_session: Session) -> None:
    with pytest.raises(ValueError):
        keys_app.issue_api_key(db_session, merchant_id="merchant-does-not-exist", name="无效", scopes=[])


def test_issue_api_key_rejects_unknown_scope(db_session: Session, merchant: Merchant) -> None:
    with pytest.raises(ValueError):
        keys_app.issue_api_key(
            db_session,
            merchant_id=merchant.id,
            name="越权",
            scopes=["images:generate", "root:all"],
        )


def test_authenticate_accepts_valid_key(db_session: Session, issued_key: keys_app.IssuedApiKey) -> None:
    principal = keys_app.authenticate_api_key(db_session, issued_key.plaintext)

    assert principal.merchant_id == issued_key.record.merchant_id
    assert principal.key_id == issued_key.record.id
    assert SCOPE_IMAGES_GENERATE in principal.scopes

    db_session.refresh(issued_key.record)
    assert issued_key.record.last_used_at is not None


def test_authenticate_rejects_unknown_key(db_session: Session) -> None:
    with pytest.raises(keys_app.OpenApiError) as excinfo:
        keys_app.authenticate_api_key(db_session, "pf_live_not-a-real-key")
    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "invalid_api_key"


def test_authenticate_rejects_revoked_key(db_session: Session, issued_key: keys_app.IssuedApiKey) -> None:
    keys_app.revoke_api_key(db_session, issued_key.record.id)

    with pytest.raises(keys_app.OpenApiError) as excinfo:
        keys_app.authenticate_api_key(db_session, issued_key.plaintext)
    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "invalid_api_key"


def test_v1_requires_bearer_token(client: TestClient) -> None:
    response = client.get("/v1/models")
    assert response.status_code == 401
    assert response.json()["error"]["type"] == "authentication_error"


def test_v1_rejects_malformed_authorization_header(client: TestClient) -> None:
    response = client.get("/v1/models", headers={"Authorization": "pf_live_abc"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_api_key"


def test_v1_rejects_wrong_key(client: TestClient) -> None:
    response = client.get("/v1/models", headers={"Authorization": "Bearer pf_live_wrong-key-value"})
    assert response.status_code == 401
    assert response.json()["error"]["type"] == "authentication_error"


def test_v1_ignores_browser_session_cookie(operator_client: TestClient) -> None:
    """``/v1/*`` 不走浏览器 Cookie 会话：带着有效会话也拿不到开放 API 的数据。"""

    assert "session" in operator_client.cookies

    response = operator_client.get("/v1/models")
    assert response.status_code == 401
    assert response.json()["error"]["type"] == "authentication_error"


def test_v1_returns_403_when_scope_missing(
    client: TestClient,
    db_session: Session,
    merchant: Merchant,
    assert_openai_error,
) -> None:
    limited = keys_app.issue_api_key(
        db_session,
        merchant_id=merchant.id,
        name="只读密钥",
        scopes=["models:read"],
    )

    response = client.post(
        "/v1/images/generations",
        headers={"Authorization": f"Bearer {limited.plaintext}"},
        json={"model": "gpt-image-1", "prompt": "一只猫"},
    )
    assert response.status_code == 403
    assert_openai_error(response.json(), status_code=403, error_type="permission_error", code="insufficient_scope")

    allowed = client.get("/v1/models", headers={"Authorization": f"Bearer {limited.plaintext}"})
    assert allowed.status_code == 200


def test_api_key_management_endpoints(
    operator_client: TestClient,
    db_session: Session,
    merchant: Merchant,
) -> None:
    created = operator_client.post(
        "/api/openapi-keys",
        json={"merchant_id": merchant.id, "name": "运维密钥", "scopes": ["models:read"]},
    )
    assert created.status_code == 201
    payload = created.json()
    assert payload["key"].startswith("pf_live_")
    assert payload["merchant_id"] == merchant.id
    assert payload["scopes"] == ["models:read"]
    assert "key_hash" not in payload

    listed = operator_client.get("/api/openapi-keys", params={"merchant_id": merchant.id})
    assert listed.status_code == 200
    entries = listed.json()["data"]
    assert len(entries) == 1
    assert "key" not in entries[0]
    assert entries[0]["key_prefix"] == payload["key_prefix"]

    revoked = operator_client.delete(f"/api/openapi-keys/{payload['id']}")
    assert revoked.status_code == 200
    assert revoked.json()["revoked"] is True

    denied = operator_client.get("/v1/models", headers={"Authorization": f"Bearer {payload['key']}"})
    assert denied.status_code == 401
    assert denied.json()["error"]["type"] == "authentication_error"
