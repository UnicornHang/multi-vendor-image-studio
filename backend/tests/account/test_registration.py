"""注册流程：邮箱验证码、重发间隔、过期、错误次数上限与注册结果。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from account import (
    MEMBER_EMAIL,
    MEMBER_MERCHANT_NAME,
    MEMBER_PASSWORD,
    bootstrap,
)
from productflow_backend.application.identity.mailer import RecordingMailer
from productflow_backend.infrastructure.db.identity_models import (
    Merchant,
    MerchantMember,
    RegistrationChallenge,
    User,
)


def _bootstrap_anonymous(client: TestClient) -> None:
    """完成引导初始化后退出登录，回到匿名状态。

    注册接口只对匿名访客开放，所以必须先登出。
    """

    bootstrap(client)
    assert client.delete("/api/auth/session").status_code == 200


def _request_code(client: TestClient, email: str = MEMBER_EMAIL):
    return client.post("/api/auth/registration-code", json={"email": email})


def _register(client: TestClient, challenge_id: str, code: str, *, email: str = MEMBER_EMAIL):
    return client.post(
        "/api/auth/register",
        json={
            "email": email,
            "challenge_id": challenge_id,
            "code": code,
            "password": MEMBER_PASSWORD,
            "merchant_name": MEMBER_MERCHANT_NAME,
        },
    )


def test_registration_code_is_sent_by_mail(client: TestClient, mailer: RecordingMailer) -> None:
    _bootstrap_anonymous(client)

    response = _request_code(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["challenge_id"]
    assert body["retry_after_seconds"] == 60
    assert mailer.last_code(MEMBER_EMAIL) is not None


def test_registration_code_is_not_revealed_in_the_response(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    """验证码明文只能出现在邮件里，不能出现在接口响应里。"""

    _bootstrap_anonymous(client)

    response = _request_code(client)

    code = mailer.last_code(MEMBER_EMAIL)
    assert code is not None
    assert code not in response.text


def test_registration_code_resend_is_rate_limited(client: TestClient) -> None:
    _bootstrap_anonymous(client)
    assert _request_code(client).status_code == 200

    again = _request_code(client)

    assert again.status_code == 429, again.text
    assert int(again.headers["Retry-After"]) >= 1


def test_expired_registration_code_is_rejected(
    client: TestClient,
    mailer: RecordingMailer,
    db_session: Session,
) -> None:
    _bootstrap_anonymous(client)
    challenge_id = _request_code(client).json()["challenge_id"]
    code = mailer.last_code(MEMBER_EMAIL)

    challenge = db_session.get(RegistrationChallenge, challenge_id)
    assert challenge is not None
    challenge.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db_session.commit()

    response = _register(client, challenge_id, code or "")

    assert response.status_code == 400, response.text
    assert "失效" in response.json()["detail"]


def test_wrong_registration_code_is_rejected(client: TestClient, mailer: RecordingMailer) -> None:
    _bootstrap_anonymous(client)
    challenge_id = _request_code(client).json()["challenge_id"]

    response = _register(client, challenge_id, "000000")

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "验证码不正确"
    assert mailer.last_code(MEMBER_EMAIL) is not None


def test_registration_code_stops_working_after_five_failures(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    _bootstrap_anonymous(client)
    challenge_id = _request_code(client).json()["challenge_id"]

    for _ in range(5):
        response = _register(client, challenge_id, "000000")
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == "验证码不正确"

    exhausted = _register(client, challenge_id, "000000")
    assert exhausted.status_code == 400, exhausted.text
    assert "失效" in exhausted.json()["detail"]


def test_successful_registration_creates_user_merchant_and_owner_membership(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    _bootstrap_anonymous(client)
    challenge_id = _request_code(client).json()["challenge_id"]
    code = mailer.last_code(MEMBER_EMAIL)

    response = _register(client, challenge_id, code or "")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert body["user_id"]
    assert body["merchant_id"]

    from productflow_backend.infrastructure.db.session import get_session_factory

    db = get_session_factory()()
    try:
        user = db.get(User, body["user_id"])
        assert user is not None
        assert user.email == MEMBER_EMAIL
        assert user.is_operator is False
        assert user.password_hash != MEMBER_PASSWORD

        merchant = db.get(Merchant, body["merchant_id"])
        assert merchant is not None
        assert merchant.name == MEMBER_MERCHANT_NAME

        membership = db.get(MerchantMember, (merchant.id, user.id))
        assert membership is not None
        assert membership.role == "owner"
        assert membership.status == "active"
    finally:
        db.close()


def test_registration_logs_the_new_account_in(client: TestClient, mailer: RecordingMailer) -> None:
    _bootstrap_anonymous(client)
    challenge_id = _request_code(client).json()["challenge_id"]
    code = mailer.last_code(MEMBER_EMAIL)

    _register(client, challenge_id, code or "")

    state = client.get("/api/auth/session").json()
    assert state["authenticated"] is True
    assert state["user"]["email"] == MEMBER_EMAIL
    assert state["merchant"]["id"]


def test_registering_the_same_email_twice_is_a_conflict(
    client: TestClient,
    mailer: RecordingMailer,
) -> None:
    _bootstrap_anonymous(client)
    challenge_id = _request_code(client).json()["challenge_id"]
    code = mailer.last_code(MEMBER_EMAIL)
    assert _register(client, challenge_id, code or "").status_code == 200

    # 退出登录后重新申请同一个邮箱的验证码，再尝试重复注册。
    client.delete("/api/auth/session")
    again = _request_code(client)
    assert again.status_code == 200, again.text

    conflict = _register(client, again.json()["challenge_id"], mailer.last_code(MEMBER_EMAIL) or "")

    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["detail"] == "该邮箱已注册"


def test_registration_requires_a_bootstrapped_instance(client: TestClient) -> None:
    response = _request_code(client)

    assert response.status_code == 200, response.text
    challenge_id = response.json()["challenge_id"]
    register = _register(client, challenge_id, "123456")

    assert register.status_code == 409, register.text


def test_registration_is_rejected_for_logged_in_accounts(client: TestClient) -> None:
    bootstrap(client)

    response = _request_code(client)

    assert response.status_code == 409, response.text
