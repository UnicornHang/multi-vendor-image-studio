"""账号制认证测试的公共夹具。

邮件与限流都用可注入的替身：测试不真的发信，也不依赖本机 Redis。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from productflow_backend.application.identity.mailer import RecordingMailer, get_mailer
from productflow_backend.application.identity.ratelimit import (
    InMemoryAttemptLimiter,
    get_attempt_limiter,
)
from productflow_backend.presentation.api import create_app


@pytest.fixture(autouse=True)
def _fast_password_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """测试用低轮次口令派生。

    算法与哈希串格式不变，只是把迭代次数调低，避免整套测试被 PBKDF2 拖慢。
    """

    monkeypatch.setenv("AUTH_PASSWORD_HASH_ITERATIONS", "1000")


@pytest.fixture()
def mailer() -> RecordingMailer:
    """验证码邮件替身：只记录，不发信。"""

    return RecordingMailer()


@pytest.fixture()
def limiter() -> InMemoryAttemptLimiter:
    """进程内限流替身：避免测试依赖本机 Redis，也不会跨用例串额度。"""

    return InMemoryAttemptLimiter()


@pytest.fixture()
def app(configured_env: Path, mailer: RecordingMailer, limiter: InMemoryAttemptLimiter):
    """装配好替身的应用实例。"""

    application = create_app()
    application.dependency_overrides[get_mailer] = lambda: mailer
    application.dependency_overrides[get_attempt_limiter] = lambda: limiter
    return application


@pytest.fixture()
def client(app) -> TestClient:
    return TestClient(app)
