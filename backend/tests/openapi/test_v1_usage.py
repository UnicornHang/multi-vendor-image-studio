"""``GET /v1/usage``：按商家聚合的用量统计。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from productflow_backend.application.openapi import usage as usage_app


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def test_usage_is_isolated_between_merchants(
    client: TestClient,
    auth_headers: dict[str, str],
    other_auth_headers: dict[str, str],
    db_session: Session,
    merchant,
    other_merchant,
) -> None:
    usage_app.record_usage(
        db_session,
        merchant.id,
        model="gpt-image-1",
        provider="openai",
        images=2,
        ok=True,
        latency_ms=1200,
    )

    mine = client.get("/v1/usage", headers=auth_headers)
    assert mine.status_code == 200
    mine_payload = mine.json()
    assert mine_payload["merchant_id"] == merchant.id
    assert mine_payload["total_requests"] == 1
    assert mine_payload["total_images"] == 2
    assert mine_payload["by_model"]["gpt-image-1"]["requests"] == 1
    assert mine_payload["by_provider"]["openai"]["images"] == 2
    assert mine_payload["by_day"][_today()]["requests"] == 1

    theirs = client.get("/v1/usage", headers=other_auth_headers)
    assert theirs.status_code == 200
    theirs_payload = theirs.json()
    assert theirs_payload["merchant_id"] == other_merchant.id
    assert theirs_payload["total_requests"] == 0
    assert theirs_payload["total_images"] == 0
    assert theirs_payload["by_model"] == {}
    assert theirs_payload["by_day"] == {}


def test_usage_reflects_openapi_generations(
    client: TestClient,
    auth_headers: dict[str, str],
    other_auth_headers: dict[str, str],
) -> None:
    generated = client.post(
        "/v1/images/generations",
        headers=auth_headers,
        json={"model": "gpt-image-1", "prompt": "一只戴帽子的小狗"},
    )
    assert generated.status_code == 200

    usage = client.get("/v1/usage", headers=auth_headers)
    assert usage.status_code == 200
    payload = usage.json()
    assert payload["total_requests"] == 1
    assert payload["total_images"] == 1
    assert payload["total_errors"] == 0
    assert payload["by_model"]["gpt-image-1"]["requests"] == 1
    assert payload["by_provider"]["openai"]["requests"] == 1
    assert payload["by_day"][_today()]["images"] == 1

    other = client.get("/v1/usage", headers=other_auth_headers)
    assert other.status_code == 200
    assert other.json()["total_requests"] == 0


def test_usage_reports_quota_seam(client: TestClient, auth_headers: dict[str, str]) -> None:
    usage = client.get("/v1/usage", headers=auth_headers)

    assert usage.status_code == 200
    quota = usage.json()["quota"]
    assert quota["enforced"] is False
    assert quota["limit"] is None
    assert quota["remaining"] is None


def test_usage_counts_failed_generations(
    client: TestClient,
    auth_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    assert_openai_error,
) -> None:
    def _boom() -> object:
        raise RuntimeError("上游炸了：不该出现在对外响应里")

    monkeypatch.setattr(
        "productflow_backend.infrastructure.image.factory.get_image_provider",
        _boom,
    )

    response = client.post(
        "/v1/images/generations",
        headers=auth_headers,
        json={"model": "gpt-image-1", "prompt": "猫"},
    )

    assert response.status_code == 502
    assert_openai_error(response.json(), status_code=502, error_type="upstream_error")

    usage = client.get("/v1/usage", headers=auth_headers)
    payload = usage.json()
    assert payload["total_requests"] == 1
    assert payload["total_errors"] == 1
    assert payload["total_images"] == 0
    assert payload["by_error_type"]["upstream_error"] == 1


def test_usage_requires_api_key(client: TestClient, assert_openai_error) -> None:
    response = client.get("/v1/usage")

    assert response.status_code == 401
    assert_openai_error(response.json(), status_code=401, error_type="authentication_error")
