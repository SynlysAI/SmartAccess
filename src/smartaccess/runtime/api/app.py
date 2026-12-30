"""SmartAccess 本地 API 应用装配。"""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

from smartaccess import __version__
from smartaccess.runtime.api import errors
from smartaccess.runtime.api.app_info import router as app_info_router
from smartaccess.runtime.api.auth import router as auth_router
from smartaccess.runtime.api.collection import router as collection_router
from smartaccess.runtime.api.dashboard import router as dashboard_router
from smartaccess.runtime.api.instruments import router as instruments_router
from smartaccess.runtime.api.paths import resolve_static_dir
from smartaccess.runtime.api.runs import router as runs_router
from smartaccess.runtime.api.settings_api import router as settings_router
from smartaccess.runtime.api.shell import router as shell_router
from smartaccess.runtime.api.templates import router as templates_router
from smartaccess.runtime.api.updates import router as updates_router
from smartaccess.runtime.api.windows import router as windows_router
from smartaccess.runtime.api.workflows import router as workflows_router
from smartaccess.runtime.api.ws import EventHub, register_ws_routes
from smartaccess.shared.events.bus import Subscriber

DEFAULT_TRUSTED_HOSTS = ("127.0.0.1", "localhost", "[::1]")
# 网页化登录前放行的接口：登录本身、启动信息、WebSocket 与原生壳能力（隐藏到托盘、文件对话框等）
_PRE_LOGIN_PATHS = frozenset(
    {
        "/api/auth/login",
        "/api/auth/plane-login",
        "/api/auth/logout",
        "/api/auth/status",
        "/api/bootstrap",
        "/api/ws",
    }
)
_PRE_LOGIN_PREFIXES = ("/api/shell/",)
_TOKEN_META = '<meta name="smartaccess-token" content="{token}">'
_MISSING_BUILD_HTML = (
    "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'></head>"
    "<body style='font-family: system-ui; padding: 40px; color: #18181b'>"
    "<h1>SmartAccess</h1>"
    "<p>前端尚未构建：请在 frontend/ 目录执行 <code>npm run build</code>。</p>"
    "</body></html>"
)


def create_app(
    *,
    token: str,
    dev: bool = False,
    static_dir: Path | None = None,
    trusted_hosts: tuple[str, ...] = DEFAULT_TRUSTED_HOSTS,
    subscribe: Callable[[Subscriber], Callable[[], None]] | None = None,
) -> FastAPI:
    """创建本地 API 应用。

    Args:
        token: 本地访问令牌。
        dev: 开发模式；为 True 时跳过令牌校验。
        static_dir: 前端静态目录；为空时自动解析。
        trusted_hosts: 允许的 Host 头主机名。
        subscribe: 事件总线订阅函数。

    Returns:
        FastAPI 应用。
    """

    static_dir = static_dir if static_dir is not None else resolve_static_dir()
    hub = EventHub()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = hub.start(subscribe)
        yield
        stop()

    app = FastAPI(
        title="SmartAccess",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.token = token
    app.state.dev = dev
    app.state.static_dir = static_dir
    app.state.hub = hub
    app.state.settings = None
    app.state.facade = None
    app.state.broker = None
    app.state.shell = None
    app.state.runtime_builder = None
    app.state.heartbeat = None
    app.state.resubscribe = hub.resubscribe

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable) -> Response:
        host = request.headers.get("host", "")
        if not _host_allowed(host, trusted_hosts):
            return JSONResponse(status_code=400, content={"detail": "请求来源不被允许"})
        if request.url.path.startswith("/api/") and not dev:
            if _bearer(request) != token:
                return JSONResponse(
                    status_code=401, content={"detail": "未授权的本地请求"}
                )
            # 网页化登录：运行时未装配时只放行认证、启动信息与壳能力，其余接口等登录后再开放
            if (
                app.state.facade is None
                and app.state.runtime_builder is not None
                and not _pre_login_allowed(request.url.path)
            ):
                return JSONResponse(status_code=503, content={"detail": "请先登录"})
        return await call_next(request)

    errors.register(app)
    app.include_router(auth_router)
    app.include_router(app_info_router)
    app.include_router(shell_router)
    app.include_router(updates_router)
    app.include_router(windows_router)
    app.include_router(instruments_router)
    app.include_router(workflows_router)
    app.include_router(runs_router)
    app.include_router(templates_router)
    app.include_router(dashboard_router)
    app.include_router(collection_router)
    app.include_router(settings_router)
    register_ws_routes(app)

    @app.get("/", include_in_schema=False)
    async def index() -> HTMLResponse:
        index_file = static_dir / "index.html"
        if not index_file.is_file():
            return HTMLResponse(
                _MISSING_BUILD_HTML, status_code=503, media_type="text/html"
            )
        html = index_file.read_text(encoding="utf-8").replace(
            "</head>", _TOKEN_META.format(token=token) + "</head>", 1
        )
        return HTMLResponse(html)

    if static_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(static_dir), html=False), name="static")
    return app


def new_token() -> str:
    """生成一次性本地访问令牌。"""

    return secrets.token_urlsafe(24)


def _pre_login_allowed(path: str) -> bool:
    """判断登录前是否放行该路径。"""

    return path in _PRE_LOGIN_PATHS or path.startswith(_PRE_LOGIN_PREFIXES)


def _bearer(request: Request) -> str:
    """读取 Authorization: Bearer 或 query 中的 token。"""

    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.query_params.get("token", "")


def _host_allowed(host: str, trusted: tuple[str, ...]) -> bool:
    """判断 Host 头是否为受信任的回环地址。"""

    name = host.strip().lower()
    if not name:
        return False
    if name.startswith("["):
        name = name[: name.find("]") + 1]
    else:
        name = name.split(":", 1)[0]
    return name in trusted
