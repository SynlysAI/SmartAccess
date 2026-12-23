"""统一错误响应。"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from smartaccess.desktop.shell.updater import UpdateError
from smartaccess.runtime.api.shell_bridge import ShellUnavailable
from smartaccess.runtime.application.ports import (
    PlatformOffline,
    PlatformUnauthorized,
    TemplateVersionExists,
    TemplateVersionMissing,
)
from smartaccess.shared.logging import get_logger
from smartaccess.shared.platform_auth import (
    PLATFORM_UNAUTHORIZED_CODE,
    unauthorized_message,
)


def register(app: FastAPI) -> None:
    """为应用注册业务异常到 HTTP 状态码的映射。

    Args:
        app: FastAPI 应用。
    """

    @app.exception_handler(ShellUnavailable)
    async def _shell_unavailable(request: Request, exc: ShellUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(UpdateError)
    async def _update_error(request: Request, exc: UpdateError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def _value_error(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(RuntimeError)
    async def _runtime_error(request: Request, exc: RuntimeError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(FileNotFoundError)
    async def _not_found(request: Request, exc: FileNotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(TemplateVersionMissing)
    async def _version_missing(request: Request, exc: TemplateVersionMissing) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(TemplateVersionExists)
    async def _version_exists(request: Request, exc: TemplateVersionExists) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(PlatformUnauthorized)
    async def _unauthorized(request: Request, exc: PlatformUnauthorized) -> JSONResponse:
        get_logger().warning(
            "平台拒绝认证（HTTP 401），需要重新登录: %s %s | %s",
            request.method,
            request.url.path,
            exc,
        )
        return JSONResponse(
            status_code=401,
            content={
                "detail": unauthorized_message(exc.authenticated),
                "code": PLATFORM_UNAUTHORIZED_CODE,
            },
        )

    @app.exception_handler(PlatformOffline)
    async def _offline(request: Request, exc: PlatformOffline) -> JSONResponse:
        get_logger().warning(
            "平台请求失败: %s %s | %s", request.method, request.url.path, exc
        )
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        get_logger().exception("API 处理失败: %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500, content={"detail": f"服务器内部错误：{exc}"}
        )
