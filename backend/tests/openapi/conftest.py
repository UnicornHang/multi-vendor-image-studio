"""``/v1`` 开放 API 的测试夹具。

夹具只依赖根 ``conftest.py`` 已有的 ``configured_env`` / ``db_session``，
不改动根夹具。
"""

from __future__ import annotations

import base64
import json
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
from PIL import Image

from productflow_backend.application.identity.sessions import issue_session
from productflow_backend.application.openapi import ALL_SCOPES
from productflow_backend.application.openapi import keys as keys_app
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.db.identity_models import Merchant, MerchantStatus, User
from productflow_backend.presentation.api import create_app
from productflow_backend.presentation.session import SESSION_ID_KEY


def _demo_png_base64() -> str:
    buffer = BytesIO()
    Image.new("RGB", (16, 16), (10, 20, 30)).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@pytest.fixture()
def client(configured_env) -> TestClient:
    return TestClient(create_app())


@pytest.fixture()
def operator_client(client: TestClient, db_session) -> TestClient:
    """带有效平台管理员会话的客户端。

    直接签发会话行并写入签名 Cookie，不走登录流程 —— 登录流程归账号任务所有，
    本任务只关心「管理员会话能访问 API Key 管理端点」这一条契约。
    """

    user = User(
        email="ops@example.com",
        password_hash="not-used-in-this-test",
        display_name="平台管理员",
        is_operator=True,
    )
    db_session.add(user)
    db_session.commit()
    auth_session = issue_session(db_session, user.id)
    db_session.commit()

    signer = TimestampSigner(str(get_settings().session_secret))
    payload = base64.b64encode(json.dumps({SESSION_ID_KEY: auth_session.id}).encode("utf-8"))
    client.cookies.set("session", signer.sign(payload).decode("utf-8"))
    return client


def _create_merchant(db_session, name: str) -> Merchant:
    merchant = Merchant(name=name, status=MerchantStatus.ACTIVE.value)
    db_session.add(merchant)
    db_session.commit()
    return merchant


@pytest.fixture()
def merchant(db_session) -> Merchant:
    return _create_merchant(db_session, "商家甲")


@pytest.fixture()
def other_merchant(db_session) -> Merchant:
    return _create_merchant(db_session, "商家乙")


@pytest.fixture()
def issued_key(db_session, merchant) -> keys_app.IssuedApiKey:
    return keys_app.issue_api_key(
        db_session,
        merchant_id=merchant.id,
        name="测试密钥",
        scopes=list(ALL_SCOPES),
    )


@pytest.fixture()
def other_issued_key(db_session, other_merchant) -> keys_app.IssuedApiKey:
    return keys_app.issue_api_key(
        db_session,
        merchant_id=other_merchant.id,
        name="对方密钥",
        scopes=list(ALL_SCOPES),
    )


@pytest.fixture()
def auth_headers(issued_key) -> dict[str, str]:
    return {"Authorization": f"Bearer {issued_key.plaintext}"}


@pytest.fixture()
def other_auth_headers(other_issued_key) -> dict[str, str]:
    return {"Authorization": f"Bearer {other_issued_key.plaintext}"}


@pytest.fixture()
def demo_reference_base64() -> str:
    return _demo_png_base64()


@pytest.fixture()
def assert_openai_error():
    """断言响应体是 OpenAI 错误信封，且不含敏感信息。"""

    def _assert(payload: dict, *, status_code: int, error_type: str, code: str | None = None) -> None:
        assert set(payload) == {"error"}, payload
        error = payload["error"]
        assert set(error) == {"message", "type", "code"}, error
        assert error["type"] == error_type, error
        assert isinstance(error["message"], str) and error["message"], error
        if code is not None:
            assert error["code"] == code, error
        text = str(payload)
        for secret_marker in (
            "Traceback",
            "pf_live_",
            "key_hash",
            "sk-",
            "sqlalchemy",
            "SELECT ",
            "app_settings",
            "C:\\",
            "/src/",
        ):
            assert secret_marker not in text, f"错误体泄漏了敏感信息：{secret_marker} in {text}"

    return _assert
