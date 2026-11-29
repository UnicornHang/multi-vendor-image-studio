"""账号制认证的测试包。

这里放测试之间共用的常量与辅助函数，避免每个测试文件重复一遍引导流程。
"""

from __future__ import annotations

from typing import Any

ADMIN_ACCESS_KEY = "super-secret-admin-key"

OPERATOR_EMAIL = "operator@example.com"
OPERATOR_PASSWORD = "operator-password-1"
OPERATOR_MERCHANT_NAME = "测试商家"

MEMBER_EMAIL = "member@example.com"
MEMBER_PASSWORD = "member-password-1"
MEMBER_MERCHANT_NAME = "成员商家"

OTHER_EMAIL = "other@example.com"
OTHER_PASSWORD = "other-password-1"


def bootstrap_payload(
    *,
    admin_key: str = ADMIN_ACCESS_KEY,
    email: str = OPERATOR_EMAIL,
    password: str = OPERATOR_PASSWORD,
    merchant_name: str = OPERATOR_MERCHANT_NAME,
) -> dict[str, Any]:
    """``POST /api/auth/bootstrap`` 的请求体。"""

    return {
        "admin_key": admin_key,
        "email": email,
        "password": password,
        "merchant_name": merchant_name,
    }


def bootstrap(client: Any) -> dict[str, Any]:
    """创建部署管理员 + 开发商家，并返回响应体。"""

    response = client.post("/api/auth/bootstrap", json=bootstrap_payload())
    assert response.status_code == 200, response.text
    return response.json()


def login(client: Any, *, email: str = OPERATOR_EMAIL, password: str = OPERATOR_PASSWORD) -> Any:
    """邮箱密码登录。"""

    response = client.post("/api/auth/session", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response


def register_member(
    client: Any,
    mailer: Any,
    *,
    email: str = MEMBER_EMAIL,
    password: str = MEMBER_PASSWORD,
    merchant_name: str = MEMBER_MERCHANT_NAME,
    code: str | None = None,
) -> dict[str, Any]:
    """走完注册验证码流程，创建普通账号 + 自有商家。"""

    challenge = client.post("/api/auth/registration-code", json={"email": email})
    assert challenge.status_code == 200, challenge.text
    challenge_id = challenge.json()["challenge_id"]
    verification_code = code if code is not None else mailer.last_code(email)
    assert verification_code is not None, "邮件替身没有收到验证码"
    response = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "challenge_id": challenge_id,
            "code": verification_code,
            "password": password,
            "merchant_name": merchant_name,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


__all__ = [
    "ADMIN_ACCESS_KEY",
    "MEMBER_EMAIL",
    "MEMBER_MERCHANT_NAME",
    "MEMBER_PASSWORD",
    "OPERATOR_EMAIL",
    "OPERATOR_MERCHANT_NAME",
    "OPERATOR_PASSWORD",
    "OTHER_EMAIL",
    "OTHER_PASSWORD",
    "bootstrap",
    "bootstrap_payload",
    "login",
    "register_member",
]
