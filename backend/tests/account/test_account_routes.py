"""账号资料、偏好、改密、会话管理与跨商家隔离。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from account import (
    OPERATOR_EMAIL,
    OPERATOR_PASSWORD,
    bootstrap,
    login,
    register_member,
)
from productflow_backend.application.identity.auth import hash_secret
from productflow_backend.application.identity.mailer import RecordingMailer
from productflow_backend.infrastructure.db.identity_models import AccountStatus, User
from productflow_backend.infrastructure.db.session import get_session_factory

NEW_PASSWORD = "another-new-password-1"
ORPHAN_PASSWORD = "orphan-password-1"


def test_account_profile_returns_user_merchant_and_preferences(client: TestClient) -> None:
    bootstrap(client)

    response = client.get("/api/account")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["user"]["email"] == OPERATOR_EMAIL
    assert body["user"]["is_operator"] is True
    assert body["merchant"]["id"]
    assert body["merchant"]["status"] == "active"
    assert body["preferences"] == {"locale": "zh-CN", "theme": "system"}


def test_account_profile_never_exposes_the_password_hash(client: TestClient) -> None:
    bootstrap(client)

    response = client.get("/api/account")

    assert "password_hash" not in response.text
    assert OPERATOR_PASSWORD not in response.text


def test_display_name_can_be_updated(client: TestClient) -> None:
    bootstrap(client)

    response = client.patch("/api/account", json={"display_name": "新的显示名"})

    assert response.status_code == 200, response.text
    assert response.json()["user"]["display_name"] == "新的显示名"
    assert client.get("/api/auth/session").json()["user"]["display_name"] == "新的显示名"


def test_empty_display_name_is_rejected(client: TestClient) -> None:
    bootstrap(client)

    response = client.patch("/api/account", json={"display_name": "   "})

    assert response.status_code == 400, response.text


def test_preferences_can_be_updated_partially(client: TestClient) -> None:
    bootstrap(client)

    response = client.patch("/api/account/preferences", json={"locale": "ja-JP"})

    assert response.status_code == 200, response.text
    assert response.json() == {"locale": "ja-JP", "theme": "system"}
    # 未提供的字段保持原值。
    state = client.get("/api/auth/session").json()
    assert state["preferences"] == {"locale": "ja-JP", "theme": "system"}


def test_preferences_are_persisted_across_sessions(client: TestClient, app) -> None:
    bootstrap(client)
    assert client.patch("/api/account/preferences", json={"theme": "dark"}).status_code == 200

    other_device = TestClient(app)
    assert login(other_device).status_code == 200

    assert other_device.get("/api/auth/session").json()["preferences"]["theme"] == "dark"
    assert other_device.get("/api/account").json()["preferences"]["theme"] == "dark"


def test_invalid_preference_values_are_rejected(client: TestClient) -> None:
    bootstrap(client)

    locale = client.patch("/api/account/preferences", json={"locale": "xx-XX"})
    theme = client.patch("/api/account/preferences", json={"theme": "neon"})

    assert locale.status_code == 400, locale.text
    assert theme.status_code == 400, theme.text


def test_empty_preference_patch_is_rejected(client: TestClient) -> None:
    bootstrap(client)

    response = client.patch("/api/account/preferences", json={})

    assert response.status_code == 400, response.text


def test_own_merchant_can_be_renamed(client: TestClient) -> None:
    bootstrap(client)

    response = client.patch("/api/account/merchant", json={"name": "新商家名"})

    assert response.status_code == 200, response.text
    assert response.json()["name"] == "新商家名"
    assert client.get("/api/account").json()["merchant"]["name"] == "新商家名"


def test_changing_password_requires_the_current_password(client: TestClient) -> None:
    bootstrap(client)

    response = client.post(
        "/api/account/password",
        json={"current_password": "wrong-current-password", "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 401, response.text
    assert response.json()["detail"] == "当前密码不正确"


def test_changing_password_invalidates_other_sessions(client: TestClient, app) -> None:
    bootstrap(client)
    other_device = TestClient(app)
    assert login(other_device).status_code == 200

    response = client.post(
        "/api/account/password",
        json={"current_password": OPERATOR_PASSWORD, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True}
    # 当前会话与其它会话一起失效。
    assert other_device.get("/api/auth/session").json()["authenticated"] is False
    assert other_device.get("/api/account").status_code == 401


def test_new_password_can_be_used_to_log_in(client: TestClient) -> None:
    bootstrap(client)
    client.post(
        "/api/account/password",
        json={"current_password": OPERATOR_PASSWORD, "new_password": NEW_PASSWORD},
    )

    stale = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD},
    )
    fresh = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": NEW_PASSWORD},
    )

    assert stale.status_code == 401
    assert fresh.status_code == 200, fresh.text


def test_account_sessions_are_listed_with_the_current_one_marked(client: TestClient, app) -> None:
    bootstrap(client)
    other_device = TestClient(app)
    assert login(other_device).status_code == 200

    response = client.get("/api/account/sessions")

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["items"]) == 2
    assert sum(1 for item in body["items"] if item["current"]) == 1
    current = next(item for item in body["items"] if item["current"])
    assert current["id"]
    assert current["created_at"]
    assert current["expires_at"]


def test_account_sessions_support_cursor_pagination(client: TestClient, app) -> None:
    bootstrap(client)
    for _ in range(2):
        assert login(TestClient(app)).status_code == 200

    first = client.get("/api/account/sessions", params={"limit": 2}).json()

    assert len(first["items"]) == 2
    assert first["next_cursor"]
    second = client.get(
        "/api/account/sessions",
        params={"limit": 2, "after": first["next_cursor"]},
    ).json()
    assert len(second["items"]) == 1
    assert second["next_cursor"] is None


def test_invalid_session_cursor_is_rejected(client: TestClient) -> None:
    bootstrap(client)

    response = client.get("/api/account/sessions", params={"after": "not-a-valid-cursor"})

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "会话列表游标无效"


def test_account_session_can_be_revoked(client: TestClient, app) -> None:
    bootstrap(client)
    other_device = TestClient(app)
    assert login(other_device).status_code == 200

    sessions = client.get("/api/account/sessions").json()["items"]
    other_session = next(item for item in sessions if not item["current"])

    response = client.delete(f"/api/account/sessions/{other_session['id']}")

    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True}
    assert other_device.get("/api/auth/session").json()["authenticated"] is False


def test_revoking_the_current_session_logs_the_browser_out(client: TestClient) -> None:
    bootstrap(client)
    current = next(
        item for item in client.get("/api/account/sessions").json()["items"] if item["current"]
    )

    response = client.delete(f"/api/account/sessions/{current['id']}")

    assert response.status_code == 200, response.text
    assert client.get("/api/auth/session").json()["authenticated"] is False


def test_revoking_a_session_of_another_account_returns_404(
    client: TestClient,
    app,
    mailer: RecordingMailer,
) -> None:
    """跨账号访问统一 404：与「资源不存在」无法区分。"""

    bootstrap(client)
    operator_sessions = client.get("/api/account/sessions").json()["items"]
    operator_session_id = next(item for item in operator_sessions if item["current"])["id"]

    member_device = TestClient(app)
    register_member(member_device, mailer)
    member_sessions = member_device.get("/api/account/sessions").json()["items"]
    member_session_id = next(item for item in member_sessions if item["current"])["id"]

    forbidden = member_device.delete(f"/api/account/sessions/{operator_session_id}")
    missing = member_device.delete("/api/account/sessions/00000000-0000-0000-0000-000000000000")

    assert forbidden.status_code == 404, forbidden.text
    assert missing.status_code == 404, missing.text
    assert forbidden.json() == missing.json()
    assert forbidden.json()["detail"] == "资源不存在"
    # 别人的会话不受影响。
    assert client.get("/api/auth/session").json()["authenticated"] is True
    assert member_session_id


def test_account_without_merchant_cannot_rename_a_merchant(client: TestClient) -> None:
    """没有自有商家的账号按跨商家访问处理：统一 404。"""

    bootstrap(client)
    session = get_session_factory()()
    try:
        orphan = User(
            email="orphan@example.com",
            password_hash=hash_secret(ORPHAN_PASSWORD),
            display_name="无商家账号",
            is_operator=False,
            status=AccountStatus.ACTIVE.value,
        )
        session.add(orphan)
        session.commit()
    finally:
        session.close()

    client.delete("/api/auth/session")
    signed_in = client.post(
        "/api/auth/session",
        json={"email": "orphan@example.com", "password": ORPHAN_PASSWORD},
    )
    assert signed_in.status_code == 200, signed_in.text

    response = client.patch("/api/account/merchant", json={"name": "改名"})

    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "资源不存在"
