from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from productflow_backend.application.identity.auth import AuthError
from productflow_backend.application.openapi import (
    ERROR_TYPE_AUTHENTICATION,
    ERROR_TYPE_INVALID_REQUEST,
    ERROR_TYPE_PERMISSION,
    ERROR_TYPE_SERVER,
    OpenApiError,
)
from productflow_backend.config import get_settings
from productflow_backend.infrastructure.logging import (
    cleanup_old_logs,
    configure_logging,
    new_request_id,
    reset_request_id,
    set_request_id,
)
from productflow_backend.infrastructure.provider_config import (
    ensure_provider_config_bootstrapped,
    provider_config_tables_available,
)
from productflow_backend.infrastructure.queue import (
    recover_unfinished_image_session_generation_tasks,
    recover_unfinished_workflow_runs,
)
from productflow_backend.presentation.errors import (
    register_exception_handlers,
    request_validation_exception_handler,
)
from productflow_backend.presentation.routes.account import router as account_router
from productflow_backend.presentation.routes.auth import router as auth_router
from productflow_backend.presentation.routes.gallery import router as gallery_router
from productflow_backend.presentation.routes.generation_queue import router as generation_queue_router
from productflow_backend.presentation.routes.image_sessions import router as image_sessions_router
from productflow_backend.presentation.routes.product_workflows import router as product_workflows_router
from productflow_backend.presentation.routes.products import router as products_router
from productflow_backend.presentation.routes.settings import router as settings_router
from productflow_backend.presentation.routes.v1 import admin_router as openapi_keys_router
from productflow_backend.presentation.routes.v1 import router as v1_router
from productflow_backend.presentation.session import ClockStableSessionMiddleware

REQUEST_ID_HEADER = b"x-request-id"

#: 开放 API 的路径前缀：这些路径上的错误一律使用 OpenAI 信封。
OPENAPI_PATH_PREFIX = "/v1"


def create_app() -> FastAPI:
    """创建 FastAPI 应用，注册中间件和路由。"""
    settings = get_settings()
    configure_logging(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        cleanup_old_logs(settings)
        if provider_config_tables_available():
            ensure_provider_config_bootstrapped()
        recover_unfinished_workflow_runs()
        recover_unfinished_image_session_generation_tasks()
        yield

    app = FastAPI(title="ProductFlow API", version="0.1.0", lifespan=lifespan)
    register_exception_handlers(app)
    # 只注册**具体**异常类型：catch-all 的 Exception 处理器会改动全局兜底语义
    # （Starlette 的 ServerErrorMiddleware），本仓库刻意不注册。
    # - AuthError：身份任务的可公开失败（{"detail", "code"}）；
    # - OpenApiError：开放 API 的 OpenAI 信封（{"error": {...}}）；
    # - RequestValidationError / StarletteHTTPException：按路径分流，
    #   /v1 用 OpenAI 信封，其它路径沿用内部 {"detail": ...} 形状。
    app.add_exception_handler(AuthError, auth_error_exception_handler)
    app.add_exception_handler(OpenApiError, openapi_error_exception_handler)
    app.add_exception_handler(RequestValidationError, openapi_aware_validation_exception_handler)
    app.add_exception_handler(StarletteHTTPException, openapi_aware_http_exception_handler)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(
        ClockStableSessionMiddleware,
        secret_key=settings.session_secret,
        same_site="lax",
        https_only=settings.session_cookie_secure,
    )
    app.add_middleware(RequestIdMiddleware)

    @app.get("/healthz")
    def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(account_router)
    app.include_router(generation_queue_router)
    app.include_router(gallery_router)
    app.include_router(products_router)
    app.include_router(product_workflows_router)
    app.include_router(image_sessions_router)
    app.include_router(settings_router)
    app.include_router(v1_router)
    app.include_router(openapi_keys_router)
    return app


async def openapi_error_exception_handler(_: Request, exc: OpenApiError) -> JSONResponse:
    """开放 API 的错误信封：``{"error": {"message", "type", "code"}}``。"""

    return JSONResponse(status_code=exc.status_code, content=exc.to_body())


async def auth_error_exception_handler(_: Request, exc: AuthError) -> JSONResponse:
    """身份接口的公开错误。

    只回显固定文案与可选的机器可读 ``code``；绝不带上 secret、上游响应体、
    文件系统路径或 traceback。429 会带上 ``Retry-After``。
    """

    content: dict[str, object] = {"detail": str(exc)}
    if exc.code:
        content["code"] = exc.code
    headers: dict[str, str] = {}
    if exc.retry_after_seconds is not None:
        headers["Retry-After"] = str(max(1, int(exc.retry_after_seconds)))
    return JSONResponse(status_code=exc.status_code, content=content, headers=headers)


async def openapi_aware_validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """``/v1/*`` 上的请求体校验失败也要用 OpenAI 信封；其它路径沿用内部格式。"""

    if not request.url.path.startswith(OPENAPI_PATH_PREFIX):
        return await request_validation_exception_handler(request, exc)
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(part) for part in first.get("loc", ()) if part not in {"body", "query", "path"})
    message = str(first.get("msg", "请求参数不合法")).removeprefix("Value error, ")
    body = {
        "error": {
            "message": f"{field}：{message}" if field else message,
            "type": ERROR_TYPE_INVALID_REQUEST,
            "code": "invalid_request",
        }
    }
    return JSONResponse(status_code=400, content=body)


async def openapi_aware_http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """``/v1/*`` 上的 HTTP 异常也要用 OpenAI 信封；其它路径沿用内部格式。"""

    if not request.url.path.startswith(OPENAPI_PATH_PREFIX):
        return await http_exception_handler(request, exc)
    status_code = int(exc.status_code)
    if status_code == 401:
        error_type = ERROR_TYPE_AUTHENTICATION
        code = "invalid_api_key"
    elif status_code == 403:
        error_type = ERROR_TYPE_PERMISSION
        code = "permission_denied"
    elif status_code == 404:
        error_type = ERROR_TYPE_INVALID_REQUEST
        code = "not_found"
    elif status_code >= 500:
        error_type = ERROR_TYPE_SERVER
        code = "server_error"
    else:
        error_type = ERROR_TYPE_INVALID_REQUEST
        code = "invalid_request"
    message = str(exc.detail) if exc.detail else "请求无法处理"
    body = {"error": {"message": message, "type": error_type, "code": code}}
    return JSONResponse(status_code=status_code, content=body)


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _request_id_from_scope(scope) or new_request_id()
        token = set_request_id(request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = _headers_with_request_id(message.get("headers", []), request_id)
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            reset_request_id(token)


def _request_id_from_scope(scope: Scope) -> str | None:
    for header_name, header_value in scope.get("headers", []):
        if header_name.lower() == REQUEST_ID_HEADER:
            return header_value.decode("latin-1")
    return None


def _headers_with_request_id(headers: list[tuple[bytes, bytes]], request_id: str) -> list[tuple[bytes, bytes]]:
    response_headers = [(name, value) for name, value in headers if name.lower() != REQUEST_ID_HEADER]
    response_headers.append((REQUEST_ID_HEADER, request_id.encode("latin-1", errors="replace")))
    return response_headers
