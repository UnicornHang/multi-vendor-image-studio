"""认证路由契约：引导初始化、登录、会话状态、限流。"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import itsdangerous
import pytest
from fastapi.testclient import TestClient

from account import (
    ADMIN_ACCESS_KEY,
    OPERATOR_EMAIL,
    OPERATOR_PASSWORD,
    bootstrap,
    bootstrap_payload,
    login,
)
from productflow_backend.application.identity.ratelimit import (
    InMemoryAttemptLimiter,
    RateLimiterUnavailableError,
    get_attempt_limiter,
)
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.identity_models import Merchant, MerchantMember, User
from productflow_backend.infrastructure.db.session import get_session_factory
from productflow_backend.presentation.api import create_app
from productflow_backend.presentation.session import SESSION_ID_KEY

# ---------------------------------------------------------------------------
# 引导初始化
# ---------------------------------------------------------------------------


def test_bootstrap_creates_operator_and_development_merchant(client: TestClient) -> None:
    response = client.post("/api/auth/bootstrap", json=bootstrap_payload())

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["user_id"]
    assert body["merchant_id"]

    session = get_session_factory()()
    try:
        user = session.get(User, body["user_id"])
        assert user is not None
        assert user.email == OPERATOR_EMAIL
        assert user.is_operator is True
        # 密码哈希落库，绝不存明文。
        assert user.password_hash != OPERATOR_PASSWORD
        assert "pbkdf2" in user.password_hash

        merchant = session.get(Merchant, body["merchant_id"])
        assert merchant is not None
        membership = session.get(MerchantMember, (merchant.id, user.id))
        assert membership is not None
        assert membership.role == "owner"
    finally:
        session.close()


def test_bootstrap_is_rejected_when_an_operator_already_exists(client: TestClient) -> None:
    bootstrap(client)

    response = client.post(
        "/api/auth/bootstrap",
        json=bootstrap_payload(email="second-operator@example.com"),
    )

    assert response.status_code == 409, response.text


def test_bootstrap_rejects_wrong_admin_key(client: TestClient) -> None:
    response = client.post(
        "/api/auth/bootstrap",
        json=bootstrap_payload(admin_key="wrong-admin-key"),
    )

    assert response.status_code == 401, response.text
    assert response.json()["detail"] == "管理员密钥不正确"


def test_bootstrap_does_not_leak_the_expected_admin_key(client: TestClient) -> None:
    response = client.post(
        "/api/auth/bootstrap",
        json=bootstrap_payload(admin_key="wrong-admin-key"),
    )

    assert response.status_code == 401
    assert ADMIN_ACCESS_KEY not in response.text


# ---------------------------------------------------------------------------
# 登录
# ---------------------------------------------------------------------------


def test_login_with_email_and_password_succeeds(client: TestClient) -> None:
    bootstrap(client)
    client.delete("/api/auth/session")

    response = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True}
    state = client.get("/api/auth/session")
    assert state.json()["authenticated"] is True


def test_login_with_wrong_password_is_unauthorized(client: TestClient) -> None:
    bootstrap(client)

    response = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": "totally-wrong-password"},
    )

    assert response.status_code == 401, response.text
    assert response.json()["detail"] == "邮箱或密码不正确"


def test_login_with_unknown_email_uses_the_same_message(client: TestClient) -> None:
    bootstrap(client)

    response = client.post(
        "/api/auth/session",
        json={"email": "nobody@example.com", "password": "totally-wrong-password"},
    )

    assert response.status_code == 401, response.text
    assert response.json()["detail"] == "邮箱或密码不正确"


def test_login_failure_messages_are_indistinguishable(client: TestClient) -> None:
    bootstrap(client)

    unknown = client.post(
        "/api/auth/session",
        json={"email": "nobody@example.com", "password": "totally-wrong-password"},
    )
    wrong_password = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": "totally-wrong-password"},
    )

    assert unknown.status_code == wrong_password.status_code
    assert unknown.json() == wrong_password.json()


def test_protected_routes_require_a_login(client: TestClient) -> None:
    bootstrap(client)
    client.delete("/api/auth/session")

    response = client.get("/api/products")

    assert response.status_code == 401, response.text


# ---------------------------------------------------------------------------
# 会话状态
# ---------------------------------------------------------------------------


def test_anonymous_session_state_omits_identity_fields(client: TestClient) -> None:
    response = client.get("/api/auth/session")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["authenticated"] is False
    assert "user" not in body
    assert "merchant" not in body
    assert "preferences" not in body
    assert body["needs_bootstrap"] is True


def test_authenticated_session_state_carries_identity(client: TestClient) -> None:
    bootstrap(client)

    body = client.get("/api/auth/session").json()

    assert body["authenticated"] is True
    assert body["needs_bootstrap"] is False
    assert body["user"]["email"] == OPERATOR_EMAIL
    assert body["user"]["is_operator"] is True
    assert body["merchant"]["id"]
    assert body["preferences"] == {"locale": "zh-CN", "theme": "system"}


def test_logout_revokes_the_session_row(client: TestClient) -> None:
    bootstrap(client)
    assert client.cookies.get("session")

    response = client.delete("/api/auth/session")

    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True}
    assert client.get("/api/auth/session").json()["authenticated"] is False
    assert client.get("/api/products").status_code == 401


def test_session_cookie_only_carries_the_session_id(client: TestClient) -> None:
    """Cookie 载荷是签名后的 JSON，只允许出现会话 id。"""

    bootstrap(client)

    raw_cookie = client.cookies.get("session")
    assert raw_cookie

    signer = itsdangerous.TimestampSigner(get_settings().session_secret)
    payload = signer.unsign(raw_cookie.encode("utf-8"))
    decoded = json.loads(base64.b64decode(payload))
    assert set(decoded) == {SESSION_ID_KEY}
    assert decoded[SESSION_ID_KEY]


# ---------------------------------------------------------------------------
# 限流
# ---------------------------------------------------------------------------


class _UnavailableLimiter:
    def allow(self, ip: str, subject: str):
        raise RateLimiterUnavailableError("限流后端不可用")


def test_credential_exchange_fails_closed_when_redis_is_unavailable(
    configured_env: Path,
) -> None:
    app = create_app()
    app.dependency_overrides[get_attempt_limiter] = lambda: _UnavailableLimiter()
    client = TestClient(app)

    response = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD},
    )

    assert response.status_code == 503, response.text


def test_rate_limited_login_returns_429_with_retry_after(configured_env: Path) -> None:
    app = create_app()
    limiter = InMemoryAttemptLimiter(ip_max=100, subject_max=2)
    app.dependency_overrides[get_attempt_limiter] = lambda: limiter
    client = TestClient(app)

    # 用一个与引导初始化不同的账号，避免两者共用同一份额度。
    payload = {"email": "nobody@example.com", "password": "totally-wrong-password"}
    assert client.post("/api/auth/session", json=payload).status_code == 401
    assert client.post("/api/auth/session", json=payload).status_code == 401
    limited = client.post("/api/auth/session", json=payload)

    assert limited.status_code == 429, limited.text
    assert int(limited.headers["Retry-After"]) >= 1


def test_reads_stay_available_when_the_rate_limiter_is_down(configured_env: Path) -> None:
    """限流后端故障只影响凭据交换，已登录的读取继续可用。"""

    app = create_app()
    limiter = InMemoryAttemptLimiter()
    app.dependency_overrides[get_attempt_limiter] = lambda: limiter
    client = TestClient(app)
    bootstrap(client)

    # 限流后端在登录之后故障。
    app.dependency_overrides[get_attempt_limiter] = lambda: _UnavailableLimiter()

    state = client.get("/api/auth/session")
    assert state.status_code == 200, state.text
    assert state.json()["authenticated"] is True

    exchange = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD},
    )
    assert exchange.status_code == 503, exchange.text


@pytest.mark.parametrize("path", ["/api/account", "/api/account/sessions"])
def test_account_routes_require_a_login(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 401, response.text


def test_login_helper_establishes_a_session(client: TestClient) -> None:
    bootstrap(client)
    client.delete("/api/auth/session")

    login(client)

    assert client.get("/api/auth/session").json()["authenticated"] is True
