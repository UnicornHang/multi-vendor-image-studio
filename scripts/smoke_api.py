"""End-to-end smoke test against a running ProductFlow stack.

Exercises the routes the Python backend actually serves today, over HTTP, against the
deployed containers. It is a P0 acceptance probe: it proves the merged stack answers real
requests, not that the migration reached the target route set.

Usage:
    python scripts/smoke_api.py [--base http://127.0.0.1:29280] [--admin-key ...]
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any

PASS = "PASS"
FAIL = "FAIL"


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.cookie = ""
        self.api_key = ""

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        raw: bytes | None = None,
        content_type: str = "application/json",
    ) -> tuple[int, Any]:
        url = f"{self.base}{path}"
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", content_type)
        if self.cookie:
            request.add_header("Cookie", self.cookie)
        if self.api_key:
            request.add_header("Authorization", f"Bearer {self.api_key}")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = response.read()
                self._absorb_cookie(response.headers)
                return response.status, self._decode(payload)
        except urllib.error.HTTPError as error:
            payload = error.read()
            self._absorb_cookie(error.headers)
            return error.code, self._decode(payload)

    def _absorb_cookie(self, headers: Any) -> None:
        for key, value in headers.items():
            if key.lower() == "set-cookie" and "session=" in value:
                self.cookie = value.split(";", 1)[0]

    @staticmethod
    def _decode(payload: bytes) -> Any:
        if not payload:
            return None
        try:
            return json.loads(payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return f"<binary {len(payload)} bytes>"


def png_bytes(size: int = 512) -> bytes:
    """Minimal RGB PNG without third-party dependencies."""
    import struct
    import zlib

    width = height = size
    raw = b"".join(b"\x00" + bytes([120, 150, 180]) * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def multipart(fields: dict[str, str], files: dict[str, tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = "----productflow-smoke-boundary"
    buffer = io.BytesIO()
    for name, value in fields.items():
        buffer.write(f"--{boundary}\r\n".encode())
        buffer.write(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        buffer.write(value.encode())
        buffer.write(b"\r\n")
    for name, (filename, payload, mime) in files.items():
        buffer.write(f"--{boundary}\r\n".encode())
        buffer.write(f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode())
        buffer.write(f"Content-Type: {mime}\r\n\r\n".encode())
        buffer.write(payload)
        buffer.write(b"\r\n")
    buffer.write(f"--{boundary}--\r\n".encode())
    return buffer.getvalue(), f"multipart/form-data; boundary={boundary}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:29280")
    parser.add_argument("--admin-key", default="local-dev-admin-key-change-me-please")
    parser.add_argument("--email", default="smoke-operator@example.com")
    parser.add_argument("--password", default="smoke-operator-password-1")
    parser.add_argument("--merchant-name", default="冒烟测试商家")
    args = parser.parse_args()

    client = Client(args.base)
    checks: list[tuple[str, str, str]] = []

    def record(name: str, ok: bool, detail: str = "") -> None:
        checks.append((PASS if ok else FAIL, name, detail))

    status, payload = client.request("GET", "/healthz")
    record("GET /healthz", status == 200 and isinstance(payload, dict) and payload.get("status") == "ok", str(payload))

    status, payload = client.request("GET", "/api/auth/session")
    record("GET /api/auth/session (anonymous)", status == 200 and isinstance(payload, dict), str(payload))

    # 引导：部署管理员 + 开发商家。已存在时返回 409，改走邮箱密码登录。
    status, payload = client.request(
        "POST",
        "/api/auth/bootstrap",
        body={
            "admin_key": args.admin_key,
            "email": args.email,
            "password": args.password,
            "merchant_name": args.merchant_name,
        },
    )
    record(
        "POST /api/auth/bootstrap",
        status in (201, 200, 409),
        f"status={status} {str(payload)[:100]}",
    )

    status, payload = client.request("POST", "/api/auth/session", body={"email": args.email, "password": args.password})
    record("POST /api/auth/session (login)", status == 200 and bool(client.cookie), str(payload)[:100])

    status, payload = client.request("GET", "/api/auth/session")
    authenticated = isinstance(payload, dict) and payload.get("authenticated") is True
    record("GET /api/auth/session (authenticated)", status == 200 and authenticated, str(payload)[:160])

    status, payload = client.request("GET", "/api/account")
    profile_ok = isinstance(payload, dict) and "user" in payload and "preferences" in payload
    record("GET /api/account", status == 200 and profile_ok, str(payload)[:120])

    merchant_id = ""
    if isinstance(payload, dict):
        merchant = payload.get("merchant") or {}
        merchant_id = str(merchant.get("id") or "")
    record("session carries a merchant", bool(merchant_id), merchant_id)

    status, payload = client.request("GET", "/api/products")
    record("GET /api/products", status == 200 and isinstance(payload, (list, dict)), str(payload)[:120])

    body, content_type = multipart(
        {"name": "smoke-product", "category": "smoke", "source_note": "p0 smoke test"},
        {"image": ("smoke.png", png_bytes(), "image/png")},
    )
    status, payload = client.request("POST", "/api/products", raw=body, content_type=content_type)
    product_id = payload.get("id") if isinstance(payload, dict) else None
    record("POST /api/products (multipart upload)", status in (200, 201) and bool(product_id), str(payload)[:160])

    if product_id:
        status, payload = client.request("GET", f"/api/products/{product_id}")
        record("GET /api/products/{id}", status == 200 and isinstance(payload, dict), str(payload)[:120])

        status, payload = client.request("GET", f"/api/products/{product_id}/history")
        record("GET /api/products/{id}/history", status == 200, str(payload)[:120])

    status, payload = client.request("POST", "/api/image-sessions", body={"title": "smoke session"})
    session_id = payload.get("id") if isinstance(payload, dict) else None
    record("POST /api/image-sessions", status == 201 and bool(session_id), str(payload)[:160])

    if session_id:
        status, payload = client.request(
            "POST",
            f"/api/image-sessions/{session_id}/generate",
            body={"prompt": "a plain grey product photo on white", "size": "1024x1024"},
        )
        record("POST /api/image-sessions/{id}/generate", status == 202, str(payload)[:160])

        deadline = time.time() + 60
        final = None
        while time.time() < deadline:
            status, payload = client.request("GET", f"/api/image-sessions/{session_id}/status")
            if isinstance(payload, dict):
                tasks = payload.get("generation_tasks") or []
                if tasks and all(task.get("status") in {"succeeded", "failed", "cancelled"} for task in tasks):
                    final = payload
                    break
            time.sleep(1)
        tasks = (final or {}).get("generation_tasks") or [] if isinstance(final, dict) else []
        succeeded = any(task.get("status") == "succeeded" for task in tasks)
        record("image generation reaches a terminal state", succeeded, str(tasks)[:200])

        if succeeded:
            status, payload = client.request("GET", f"/api/image-sessions/{session_id}")
            rounds = payload.get("rounds") or [] if isinstance(payload, dict) else []
            thumbnail = rounds[0]["generated_asset"]["thumbnail_url"] if rounds else None
            if thumbnail:
                status, _ = client.request("GET", thumbnail)
                record("GET generated asset thumbnail", status == 200, thumbnail)

    status, payload = client.request("GET", "/api/generation-queue")
    record("GET /api/generation-queue", status == 200, str(payload)[:120])

    status, payload = client.request("GET", "/api/settings/runtime")
    record("GET /api/settings/runtime", status in (200, 401, 403), str(payload)[:120])

    # ---- 开放 API（/v1） ----
    api_key = ""
    if merchant_id:
        status, payload = client.request(
            "POST",
            "/api/openapi-keys",
            body={
                "merchant_id": merchant_id,
                "name": "smoke key",
                "scopes": ["images:generate", "models:read", "providers:read", "usage:read"],
            },
        )
        api_key = str(payload.get("key") or "") if isinstance(payload, dict) else ""
        record("POST /api/openapi-keys", status == 201 and bool(api_key), str(payload)[:120])

    status, payload = client.request("GET", "/v1/models")
    record("GET /v1/models without key", status == 401, str(payload)[:120])

    if api_key:
        v1 = Client(args.base)
        v1.api_key = api_key

        status, payload = v1.request("GET", "/v1/models")
        entries = payload.get("data") if isinstance(payload, dict) else None
        record("GET /v1/models", status == 200 and isinstance(entries, list), str(payload)[:120])

        model_id = ""
        if isinstance(entries, list) and entries:
            model_id = str(entries[0].get("id") or "")
        record("model registry exposes a model", bool(model_id), model_id)

        status, payload = v1.request("GET", "/v1/providers")
        providers = payload.get("data") if isinstance(payload, dict) else None
        leaked = "api_key" in json.dumps(payload, ensure_ascii=False) if payload else False
        record(
            "GET /v1/providers (no secret leak)",
            status == 200 and isinstance(providers, list) and not leaked,
            str(payload)[:120],
        )

        status, payload = v1.request("GET", "/v1/usage")
        usage_ok = isinstance(payload, dict) and payload.get("merchant_id") == merchant_id
        record("GET /v1/usage", status == 200 and usage_ok, str(payload)[:120])

        status, payload = v1.request(
            "POST",
            "/v1/images/generations",
            body={"model": model_id, "prompt": "a plain grey product photo", "n": 1},
        )
        images = payload.get("data") if isinstance(payload, dict) else None
        record(
            "POST /v1/images/generations",
            status == 200 and isinstance(images, list) and len(images) >= 1,
            str(payload)[:160],
        )

        status, payload = v1.request("POST", "/v1/images/generations", body={"prompt": "missing model"})
        error_shape = isinstance(payload, dict) and "error" in payload
        record("POST /v1/images/generations error envelope", status == 400 and error_shape, str(payload)[:120])

    width = max(len(name) for _, name, _ in checks)
    failures = 0
    for outcome, name, detail in checks:
        if outcome == FAIL:
            failures += 1
        print(f"[{outcome}] {name.ljust(width)}  {detail[:90]}")

    print(f"\n{len(checks) - failures}/{len(checks)} checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
