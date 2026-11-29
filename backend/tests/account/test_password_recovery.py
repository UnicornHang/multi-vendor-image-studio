"""找回密码：申请验证码、错误码、重置后旧会话全部失效。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from account import OPERATOR_EMAIL, OPERATOR_PASSWORD, bootstrap, login
from productflow_backend.application.identity.mailer import RecordingMailer
from productflow_backend.infrastructure.db.identity_models import (
    AuthSession,
    PasswordRecoveryChallenge,
    User,
)

NEW_PASSWORD = "brand-new-password-1"


def _request_recovery(client: TestClient, email: str = OPERATOR_EMAIL):
    return client.post("/api/auth/password-recovery/request", json={"email": email})


def _confirm(client: TestClient, challenge_id: str, code: str, *, email: str = OPERATOR_EMAIL):
    return client.post(
        "/api/auth/password-recovery/confirm",
        json={
            "email": email,
            "challenge_id": challenge_id,
            "code": code,
            "new_password": NEW_PASSWORD,
        },
    )


def test_password_recovery_request_returns_a_challenge(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    bootstrap(client)

    response = _request_recovery(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["challenge_id"]
    assert body["expires_in_seconds"] == 600
    assert body["resend_after_seconds"] == 60
    assert mailer.last_code(OPERATOR_EMAIL) is not None


def test_password_recovery_for_an_unknown_email_looks_the_same(client: TestClient) -> None:
    """账号不存在时返回同样的形状，避免通过响应枚举账号。"""

    bootstrap(client)

    known = _request_recovery(client, OPERATOR_EMAIL)
    unknown = _request_recovery(client, "nobody@example.com")

    assert known.status_code == unknown.status_code == 200
    assert set(known.json()) == set(unknown.json())
    assert known.json()["expires_in_seconds"] == unknown.json()["expires_in_seconds"]
    assert unknown.json()["challenge_id"] != known.json()["challenge_id"]


def test_password_recovery_resend_is_rate_limited(client: TestClient) -> None:
    bootstrap(client)
    assert _request_recovery(client).status_code == 200

    again = _request_recovery(client)

    assert again.status_code == 429, again.text
    assert int(again.headers["Retry-After"]) >= 1


def test_wrong_recovery_code_is_rejected(client: TestClient, mailer: RecordingMailer) -> None:
    bootstrap(client)
    challenge_id = _request_recovery(client).json()["challenge_id"]

    response = _confirm(client, challenge_id, "000000")

    assert response.status_code == 400, response.text
    assert response.json()["code"] == "invalid_recovery_code"


def test_unknown_recovery_challenge_is_rejected(client: TestClient) -> None:
    bootstrap(client)

    response = _confirm(client, "00000000-0000-0000-0000-000000000000", "123456")

    assert response.status_code == 400, response.text
    assert response.json()["code"] == "invalid_recovery_code"


def test_expired_recovery_code_is_rejected(
    client: TestClient,
    mailer: RecordingMailer,
    db_session: Session,
) -> None:
    bootstrap(client)
    challenge_id = _request_recovery(client).json()["challenge_id"]
    code = mailer.last_code(OPERATOR_EMAIL)

    challenge = db_session.get(PasswordRecoveryChallenge, challenge_id)
    assert challenge is not None
    challenge.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()

    response = _confirm(client, challenge_id, code or "")

    assert response.status_code == 400, response.text
    assert response.json()["code"] == "invalid_recovery_code"


def test_recovery_code_stops_working_after_five_failures(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    bootstrap(client)
    challenge_id = _request_recovery(client).json()["challenge_id"]

    for _ in range(5):
        assert _confirm(client, challenge_id, "000000").status_code == 400

    exhausted = _confirm(client, challenge_id, mailer.last_code(OPERATOR_EMAIL) or "")
    assert exhausted.status_code == 400, exhausted.text
    assert exhausted.json()["code"] == "invalid_recovery_code"


def test_password_reset_revokes_every_session_of_the_account(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    bootstrap(client)
    challenge_id = _request_recovery(client).json()["challenge_id"]
    code = mailer.last_code(OPERATOR_EMAIL)

    response = _confirm(client, challenge_id, code or "")

    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True}
    # 重置后旧会话立刻失效。
    assert client.get("/api/auth/session").json()["authenticated"] is False
    assert client.get("/api/account").status_code == 401


def test_password_reset_allows_login_with_the_new_password(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    bootstrap(client)
    challenge_id = _request_recovery(client).json()["challenge_id"]
    code = mailer.last_code(OPERATOR_EMAIL)
    assert _confirm(client, challenge_id, code or "").status_code == 200

    stale = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": OPERATOR_PASSWORD},
    )
    assert stale.status_code == 401, stale.text

    fresh = client.post(
        "/api/auth/session",
        json={"email": OPERATOR_EMAIL, "password": NEW_PASSWORD},
    )
    assert fresh.status_code == 200, fresh.text


def test_password_reset_consumes_the_recovery_code(
    client: TestClient,
    mailer: RecordingMailer,
    db_session: Session,
) -> None:
    bootstrap(client)
    challenge_id = _request_recovery(client).json()["challenge_id"]
    code = mailer.last_code(OPERATOR_EMAIL)

    assert _confirm(client, challenge_id, code or "").status_code == 200

    challenge = db_session.get(PasswordRecoveryChallenge, challenge_id)
    assert challenge is not None
    assert challenge.consumed_at is not None


def test_password_reset_revokes_sessions_of_other_devices(
    client: TestClient,
    mailer: RecordingMailer,
    app,
) -> None:
    """另一台设备上的会话也会在重置密码后失效。"""

    from fastapi.testclient import TestClient as Client

    bootstrap(client)
    other_device = Client(app)
    assert login(other_device).status_code == 200

    challenge_id = _request_recovery(client).json()["challenge_id"]
    code = mailer.last_code(OPERATOR_EMAIL)
    assert _confirm(client, challenge_id, code or "").status_code == 200

    assert other_device.get("/api/auth/session").json()["authenticated"] is False
    assert other_device.get("/api/account").status_code == 401


def test_password_reset_keeps_the_old_hash_out_of_the_response(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    bootstrap(client)
    challenge_id = _request_recovery(client).json()["challenge_id"]
    code = mailer.last_code(OPERATOR_EMAIL)

    response = _confirm(client, challenge_id, code or "")

    assert "password_hash" not in response.text
    assert NEW_PASSWORD not in response.text


def test_sessions_are_marked_revoked_in_the_database(
    client: TestClient,
    mailer: RecordingMailer,
    db_session: Session,
) -> None:
    bootstrap(client)
    challenge_id = _request_recovery(client).json()["challenge_id"]
    code = mailer.last_code(OPERATOR_EMAIL)

    assert _confirm(client, challenge_id, code or "").status_code == 200

    user = db_session.query(User).filter(User.email == OPERATOR_EMAIL).one()
    rows = db_session.query(AuthSession).filter(AuthSession.user_id == user.id).all()
    assert rows
    assert all(row.revoked_at is not None for row in rows)
