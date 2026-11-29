"""验证码邮件发送。

SMTP 配置**只从环境变量读取**，不落库、不进设置页：

``SMTP_HOST`` / ``SMTP_PORT`` / ``SMTP_SECURITY`` / ``SMTP_USERNAME`` /
``SMTP_PASSWORD`` / ``SMTP_FROM_ADDRESS`` / ``SMTP_FROM_NAME``

没有配置 ``SMTP_HOST`` 时邮件通道不可用，注册与找回密码会明确返回 503，
而不是静默失败。

测试用 :class:`RecordingMailer` 替身：它只记录验证码，不会真的发信。
生产与测试都通过 ``get_mailer`` 这个依赖注入点拿到实现。
"""

from __future__ import annotations

import os
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Protocol

SMTP_HOST_ENV = "SMTP_HOST"
SMTP_PORT_ENV = "SMTP_PORT"
SMTP_SECURITY_ENV = "SMTP_SECURITY"
SMTP_USERNAME_ENV = "SMTP_USERNAME"
SMTP_PASSWORD_ENV = "SMTP_PASSWORD"
SMTP_FROM_ADDRESS_ENV = "SMTP_FROM_ADDRESS"
SMTP_FROM_NAME_ENV = "SMTP_FROM_NAME"

DEFAULT_SMTP_PORT = 587
SUPPORTED_SMTP_SECURITY = ("none", "starttls", "ssl")

REGISTRATION_PURPOSE = "registration"
PASSWORD_RECOVERY_PURPOSE = "password_recovery"


class MailerUnavailableError(RuntimeError):
    """邮件通道不可用。

    异常本身只用于内部控制流；对外只暴露统一的 503 文案，
    不会把 SMTP 主机、账号或响应体带给调用方。
    """


@dataclass(frozen=True)
class SmtpConfig:
    """从环境变量解析出来的 SMTP 配置。"""

    host: str
    port: int
    security: str
    username: str | None = None
    password: str | None = None
    from_address: str = ""
    from_name: str | None = None


@dataclass(frozen=True)
class SentVerificationCode:
    """一次已发送（或已记录）的验证码。"""

    recipient: str
    code: str
    purpose: str


def smtp_config_from_env() -> SmtpConfig | None:
    """解析 SMTP 配置；缺少必要项时返回 ``None``（邮件不可用）。"""

    host = os.environ.get(SMTP_HOST_ENV, "").strip()
    if not host:
        return None
    port_text = os.environ.get(SMTP_PORT_ENV, "").strip()
    try:
        port = int(port_text) if port_text else DEFAULT_SMTP_PORT
    except ValueError:
        return None
    security = os.environ.get(SMTP_SECURITY_ENV, "").strip().lower() or "starttls"
    if security not in SUPPORTED_SMTP_SECURITY:
        return None
    username = os.environ.get(SMTP_USERNAME_ENV, "").strip() or None
    password = os.environ.get(SMTP_PASSWORD_ENV, "").strip() or None
    from_address = (
        os.environ.get(SMTP_FROM_ADDRESS_ENV, "").strip()
        or (username or "")
    )
    if not from_address:
        return None
    from_name = os.environ.get(SMTP_FROM_NAME_ENV, "").strip() or None
    return SmtpConfig(
        host=host,
        port=port,
        security=security,
        username=username,
        password=password,
        from_address=from_address,
        from_name=from_name,
    )


class Mailer(Protocol):
    """验证码邮件发送通道。"""

    def available(self) -> bool:
        """邮件通道是否可用（前端据此决定是否展示注册入口）。"""

    def send_verification_code(self, recipient: str, code: str, *, purpose: str) -> None:
        """发送验证码；失败时抛 :class:`MailerUnavailableError`。"""


class UnavailableMailer:
    """未配置 SMTP 时的占位实现。"""

    def available(self) -> bool:
        return False

    def send_verification_code(self, recipient: str, code: str, *, purpose: str) -> None:
        raise MailerUnavailableError("邮件服务未配置")


def _subject(purpose: str) -> str:
    if purpose == PASSWORD_RECOVERY_PURPOSE:
        return "ProductFlow 密码重置验证码"
    return "ProductFlow 注册验证码"


def _body(purpose: str, code: str) -> str:
    if purpose == PASSWORD_RECOVERY_PURPOSE:
        return (
            "你正在重置 ProductFlow 账号密码。\n"
            f"验证码：{code}\n"
            "验证码 10 分钟内有效；如果不是本人操作，请忽略这封邮件。\n"
        )
    return (
        "你正在注册 ProductFlow 账号。\n"
        f"验证码：{code}\n"
        "验证码 10 分钟内有效；如果不是本人操作，请忽略这封邮件。\n"
    )


def _from_header(config: SmtpConfig) -> str:
    if config.from_name:
        return f"{config.from_name} <{config.from_address}>"
    return config.from_address


class SmtpMailer:
    """真实 SMTP 发送器。"""

    def __init__(self, config: SmtpConfig) -> None:
        self._config = config

    def available(self) -> bool:
        return True

    def _connect(self) -> smtplib.SMTP:
        config = self._config
        if config.security == "ssl":
            client: smtplib.SMTP = smtplib.SMTP_SSL(config.host, config.port, timeout=15)
        else:
            client = smtplib.SMTP(config.host, config.port, timeout=15)
        try:
            client.ehlo()
            if config.security == "starttls":
                client.starttls()
                client.ehlo()
            if config.username:
                client.login(config.username, config.password or "")
        except Exception:
            client.close()
            raise
        return client

    def send_verification_code(self, recipient: str, code: str, *, purpose: str) -> None:
        message = EmailMessage()
        message["Subject"] = _subject(purpose)
        message["From"] = _from_header(self._config)
        message["To"] = recipient
        message.set_content(_body(purpose, code))
        try:
            with self._connect() as client:
                client.send_message(message)
        except MailerUnavailableError:
            raise
        except (smtplib.SMTPException, OSError) as exc:
            raise MailerUnavailableError("验证码邮件发送失败") from exc


class RecordingMailer:
    """测试替身：把验证码记在内存里，不真的发信。"""

    def __init__(self) -> None:
        self.messages: list[SentVerificationCode] = []

    def available(self) -> bool:
        return True

    def send_verification_code(self, recipient: str, code: str, *, purpose: str) -> None:
        self.messages.append(
            SentVerificationCode(recipient=recipient, code=code, purpose=purpose)
        )

    def codes_for(self, recipient: str) -> list[str]:
        """返回某个收件人收到的所有验证码（按发送顺序）。"""

        return [message.code for message in self.messages if message.recipient == recipient]

    def last_code(self, recipient: str | None = None) -> str | None:
        """返回最后一次发送的验证码。"""

        for message in reversed(self.messages):
            if recipient is None or message.recipient == recipient:
                return message.code
        return None


def get_mailer() -> Mailer:
    """FastAPI 依赖：按环境变量解析邮件发送器。"""

    config = smtp_config_from_env()
    if config is None:
        return UnavailableMailer()
    return SmtpMailer(config)


__all__ = [
    "DEFAULT_SMTP_PORT",
    "PASSWORD_RECOVERY_PURPOSE",
    "REGISTRATION_PURPOSE",
    "Mailer",
    "MailerUnavailableError",
    "RecordingMailer",
    "SentVerificationCode",
    "SmtpConfig",
    "SmtpMailer",
    "UnavailableMailer",
    "get_mailer",
    "smtp_config_from_env",
]
