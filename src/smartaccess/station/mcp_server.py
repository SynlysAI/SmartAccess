"""Unified MCP Server：把 ``StationToolset`` 暴露为 MCP Streamable-HTTP 端点。

运行形态（开发 PRD M1-3 / 架构方案 §4.4）：

- 由桌面进程在后台线程里启动，与 UI 共用同一个 ``RuntimeFacade``；
- 绑定 loopback（``127.0.0.1:7010``），拒绝配置成外网地址；
- 鉴权是本地静态 Bearer token：首次启动随机生成并写入
  ``<workspace>/station/mcp_token``（0600），ScienceDiscovery 配置时读取；
- ``SMARTACCESS_MCP_ENABLED=false``（默认）时本模块一行都不执行，零开销。

工具面没有坐标级操作；14 个工具分 instrument / workflow / data / evidence / evolution 五组；所有工具返回统一信封：

```json
{"ok": true,  "data": {...}, "trace_id": "mcp_..."}
{"ok": false, "error": {"code": "NOT_FOUND", "message": "...", "details": {}}, "trace_id": "mcp_..."}
```

业务错误不抛给 MCP 的 ``isError``——传输层把 ``StationToolError`` 转成信封，
让 ScienceDiscovery 只需处理一种形状。
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import logging
import os
import secrets
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.shared.config.settings import AppSettings
from smartaccess.station.mcp_call_log import McpCallLog
from smartaccess.station.mcp_tools import StationToolError, StationToolset

logger = logging.getLogger(__name__)

MCP_PATH = "/mcp"
HEALTH_PATH = "/healthz"
TOKEN_FILE = Path("station") / "mcp_token"
SERVER_NAME = "smartaccess-station"
SERVER_INSTRUCTIONS = (
    "SmartAccess station capabilities. Every tool returns an envelope "
    "{ok, data|error, trace_id}. There are no coordinate-level tools: the smallest "
    "executable unit is a workflow validated against the instrument capability and "
    "authorized by an execution_grant (prepare_run -> execute_approved_workflow)."
)


class ToolErrorBody(BaseModel):
    """信封里的错误体。"""

    code: str
    message: str
    details: dict[str, Any] = {}


class ToolResponse(BaseModel):
    """所有工具的统一响应。"""

    ok: bool
    data: dict[str, Any] | None = None
    error: ToolErrorBody | None = None
    trace_id: str


@dataclass(frozen=True, slots=True)
class McpServerConfig:
    """端点配置。"""

    token: str
    host: str = "127.0.0.1"
    port: int = 7010
    path: str = MCP_PATH


class BearerTokenMiddleware:
    """纯 ASGI 的静态 Bearer 鉴权；只放行 ``/healthz``。"""

    def __init__(self, app: Any, token: str, *, health_path: str = HEALTH_PATH) -> None:
        self.app = app
        self._expected = f"Bearer {token}".encode("utf-8")
        self._health_path = health_path

    async def __call__(self, scope: Mapping[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope.get("path") == self._health_path:
            await self.app(scope, receive, send)
            return
        presented = b""
        for key, value in scope.get("headers", []):
            if key.decode("latin-1").lower() == "authorization":
                presented = value
                break
        if not hmac.compare_digest(presented, self._expected):
            body = json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "UNAUTHORIZED",
                        "message": "missing or invalid bearer token",
                    },
                    "trace_id": "mcp_" + uuid.uuid4().hex[:12],
                }
            ).encode("utf-8")
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                        (b"www-authenticate", b"Bearer"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


def load_or_create_token(workspace_dir: Path) -> tuple[str, Path]:
    """读取或首次生成 MCP token。

    Args:
        workspace_dir: 工作区目录。

    Returns:
        ``(token, 路径)``。新文件权限设为 0600（Windows 上静默忽略）。
    """

    path = workspace_dir / TOKEN_FILE
    if path.exists():
        existing = path.read_text(encoding="utf-8").strip()
        if existing:
            return existing, path
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:  # noqa: PERF203 - Windows 不支持 POSIX 权限位
        pass
    return token, path


def is_loopback(host: str) -> bool:
    """判断主机名是否只指向本机。"""

    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _serve(server: Any) -> None:
    """在线程里跑 uvicorn；端口绑定失败时 uvicorn 会 ``sys.exit(1)``，这里接住并记日志。"""

    try:
        server.run()
    except SystemExit as exc:  # noqa: BLE001 - uvicorn 启动失败的退出方式
        logger.error("MCP 服务线程退出（退出码 %s）", getattr(exc, "code", None))


def mcp_preflight(settings: AppSettings) -> str | None:
    """启动前检查；返回不能启动的原因码，可启动时返回 None。

    Returns:
        ``disabled`` / ``dependency_missing`` / ``non_loopback`` 之一，或 None。
    """

    if not settings.mcp_enabled:
        return "disabled"
    try:
        import mcp  # noqa: F401
        import uvicorn  # noqa: F401
    except ImportError:
        return "dependency_missing"
    if not is_loopback(settings.mcp_host):
        return "non_loopback"
    return None


def _envelope(
    tool_name: str,
    invoke: Callable[[], dict[str, Any]],
    *,
    call_log: McpCallLog | None = None,
) -> ToolResponse:
    """执行工具并套上统一信封；有调用日志时只记元数据（不含参数与结果）。"""

    trace_id = "mcp_" + uuid.uuid4().hex[:12]
    started = time.perf_counter()
    try:
        response = ToolResponse(ok=True, data=invoke(), trace_id=trace_id)
    except StationToolError as exc:
        response = ToolResponse(
            ok=False,
            error=ToolErrorBody(code=exc.code, message=exc.message, details=exc.details),
            trace_id=trace_id,
        )
    except ValidationError as exc:
        response = ToolResponse(
            ok=False,
            error=ToolErrorBody(
                code="INVALID_ARGUMENT",
                message=f"{tool_name}: arguments failed validation",
                details={"errors": exc.errors(include_url=False)},
            ),
            trace_id=trace_id,
        )
    except Exception as exc:  # noqa: BLE001 - 传输层兜底，不能让异常穿透到 MCP
        logger.exception("MCP tool %s failed", tool_name)
        response = ToolResponse(
            ok=False,
            error=ToolErrorBody(
                code="INTERNAL",
                message=f"{tool_name}: internal error",
                details={"type": type(exc).__name__},
            ),
            trace_id=trace_id,
        )
    if call_log is not None:
        error_code = response.error.code if response.error is not None else None
        try:
            call_log.record(
                tool=tool_name,
                ok=response.ok,
                trace_id=trace_id,
                duration_ms=(time.perf_counter() - started) * 1000,
                error_code=error_code,
            )
        except Exception:  # noqa: BLE001 - 日志失败不影响工具返回
            logger.warning("MCP 调用日志记录失败: %s", tool_name, exc_info=True)
    return response


def register_tools(
    server: Any,
    toolset: StationToolset,
    *,
    call_log: McpCallLog | None = None,
) -> list[str]:
    """把 15 个工具注册到 FastMCP。

    每个工具都是显式签名的薄包装：FastMCP 据此生成 input schema，
    注解（``readOnlyHint`` / ``destructiveHint`` / ``idempotentHint``）
    让 ScienceDiscovery 的治理层无需定制代码即可套用权限策略。

    Args:
        server: ``FastMCP`` 实例。
        toolset: 工具面实现。
        call_log: 可选调用日志；提供时每次工具调用只记元数据。

    Returns:
        注册的工具名列表。
    """


    def _env(tool_name: str, invoke: Callable[[], dict[str, Any]]) -> ToolResponse:
        """套信封并把元数据写入调用日志（不记参数与结果）。"""

        return _envelope(tool_name, invoke, call_log=call_log)

    from mcp.types import ToolAnnotations

    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
    write_safe = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False)
    destructive = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False)

    # ---------------------------------------------------------- instrument
    def list_instruments() -> ToolResponse:
        """List every instrument configured on this station with its capability revision."""

        return _env("list_instruments", toolset.list_instruments)

    def get_instrument_capabilities(instrument_id: str) -> ToolResponse:
        """Return the full instrument capability (actions, parameters, risk classes, data products) and its revision."""

        return _env(
            "get_instrument_capabilities",
            lambda: toolset.get_instrument_capabilities(instrument_id),
        )

    def get_instrument_state(instrument_id: str) -> ToolResponse:
        """Return window presence, revisions, active session and lock state for an instrument."""

        return _env(
            "get_instrument_state", lambda: toolset.get_instrument_state(instrument_id)
        )

    def capture_screen(instrument_id: str, region: dict[str, float] | None = None) -> ToolResponse:
        """Capture the instrument window as PNG (base64). Optional normalized region {x,y,width,height}. Read-only regarding instrument state; on Windows it may bring the window to the foreground."""

        return _env(
            "capture_screen", lambda: toolset.capture_screen(instrument_id, region)
        )

    def resolve_anchor(instrument_id: str, anchor_id: str) -> ToolResponse:
        """Return anchor candidates (regions, confidence, reason) and the current OCR observation. Candidates only: this tool cannot click."""

        return _env(
            "resolve_anchor", lambda: toolset.resolve_anchor(instrument_id, anchor_id)
        )

    # ------------------------------------------------------------ workflow
    def validate_workflow(workflow: dict[str, Any], instrument_id: str) -> ToolResponse:
        """Statically validate a workflow (workflow.yaml as JSON) against anchors and capability. Returns {ok, issues[], revisions}."""

        return _env(
            "validate_workflow", lambda: toolset.validate_workflow(workflow, instrument_id)
        )

    def prepare_run(
        grant: dict[str, Any],
        workflow: dict[str, Any],
        parameters: dict[str, Any] | None = None,
        mode: str = "live",
    ) -> ToolResponse:
        """Verify the execution_grant, validate the workflow, bind parameters and precheck the instrument. Returns a run_id; does not touch the instrument. parameters: {step_id: value | {param: value}}. mode: live | shadow_dry_run."""

        return _env(
            "prepare_run",
            lambda: toolset.prepare_run(grant, workflow, parameters, mode),
        )

    def execute_approved_workflow(run_id: str) -> ToolResponse:
        """Execute a prepared run on the real instrument (destructive). Re-checks grant validity, revisions and the instrument lock; returns a session_id."""

        return _env(
            "execute_approved_workflow",
            lambda: toolset.execute_approved_workflow(run_id),
        )

    def cancel_run(run_id: str) -> ToolResponse:
        """Request cancellation of a run started via MCP (destructive: stops the instrument workflow)."""

        return _env("cancel_run", lambda: toolset.cancel_run(run_id))

    # ---------------------------------------------------------------- data
    def list_data_assets(
        instrument_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> ToolResponse:
        """List data assets (run artifacts plus ingested files) with stable asset_id, sha256, QC status and derived parsers; cursor-paginated. Read-only."""

        return _env(
            "list_data_assets",
            lambda: toolset.list_data_assets(instrument_id, limit, cursor),
        )

    def parse_data_asset(
        asset_id: str, parser_id: str | None = None, version: str | None = None
    ) -> ToolResponse:
        """Parse a data asset with a versioned parser (chosen by parser_id, capability data_products or file format); auto-ingests run artifacts; returns output, QC and provenance. UNAVAILABLE when no parser handles the format."""

        return _env(
            "parse_data_asset",
            lambda: toolset.parse_data_asset(asset_id, parser_id, version),
        )

    # ------------------------------------------------------------ evidence
    def get_run_trace(session_id: str, after_seq: int | None = None, limit: int = 200) -> ToolResponse:
        """Read run_trace.jsonl records by cursor (seq). Use after_seq to catch up after a disconnect."""

        return _env(
            "get_run_trace",
            lambda: toolset.get_run_trace(session_id, after_seq, limit),
        )

    def get_evidence_bundle(session_id: str) -> ToolResponse:
        """Pack a run into a content-addressed evidence bundle; returns bundle hash, path and manifest."""

        return _env(
            "get_evidence_bundle", lambda: toolset.get_evidence_bundle(session_id)
        )

    def submit_proposal(proposal: dict[str, Any]) -> ToolResponse:
        """Validate an AI Agent Improvement Proposal (declared mutation + traceable evidence) and persist it as candidate or rejected with 12 checks. Nothing is applied to any artifact."""

        return _env(
            "submit_proposal", lambda: toolset.submit_proposal(proposal)
        )

    def get_evaluation_result(proposal_id: str) -> ToolResponse:
        """Read the Edge Evaluation result (decision, metrics, safety gates, paired statistics, per-case facts) and lifecycle status of a proposal; evaluation is null until the station has finished the offline run."""

        return _env(
            "get_evaluation_result", lambda: toolset.get_evaluation_result(proposal_id)
        )

    tools: list[tuple[Any, Any, str]] = [
        (list_instruments, read_only, "instrument"),
        (get_instrument_capabilities, read_only, "instrument"),
        (get_instrument_state, read_only, "instrument"),
        (capture_screen, read_only, "instrument"),
        (resolve_anchor, read_only, "instrument"),
        (validate_workflow, read_only, "workflow"),
        (prepare_run, write_safe, "workflow"),
        (execute_approved_workflow, destructive, "workflow"),
        (cancel_run, destructive, "workflow"),
        (list_data_assets, read_only, "data"),
        (parse_data_asset, write_safe, "data"),
        (get_run_trace, read_only, "evidence"),
        (get_evidence_bundle, read_only, "evidence"),
        (submit_proposal, write_safe, "evolution"),
        (get_evaluation_result, read_only, "evolution"),
    ]
    names: list[str] = []
    for fn, tool_annotations, group in tools:
        server.add_tool(
            fn,
            name=fn.__name__,
            annotations=tool_annotations,
            description=f"[{group}] {fn.__doc__}",
        )
        names.append(fn.__name__)
    return names


def build_mcp_app(
    toolset: StationToolset,
    config: McpServerConfig,
    *,
    call_log: McpCallLog | None = None,
) -> Any:
    """构建带鉴权的 Streamable-HTTP ASGI 应用。

    Args:
        toolset: 工具面实现。
        config: 端点配置。
        call_log: 可选调用日志，透传给工具信封。

    Returns:
        ASGI 应用（需已安装 ``mcp``）。
    """

    from mcp.server.fastmcp import FastMCP
    from starlette.responses import JSONResponse

    server = FastMCP(
        SERVER_NAME,
        instructions=SERVER_INSTRUCTIONS,
        host=config.host,
        port=config.port,
        streamable_http_path=config.path,
        stateless_http=True,
        json_response=True,
        log_level="ERROR",
    )
    register_tools(server, toolset, call_log=call_log)

    @server.custom_route(HEALTH_PATH, methods=["GET"])
    async def _health(_request: Any) -> JSONResponse:
        return JSONResponse(
            {"ok": True, "service": SERVER_NAME, "schema_version": 1, "path": config.path}
        )

    return BearerTokenMiddleware(server.streamable_http_app(), config.token)


@dataclass(slots=True)
class McpServerHandle:
    """运行中的 MCP 服务句柄。"""

    config: McpServerConfig
    token_path: Path | None
    server: Any
    thread: threading.Thread
    call_log: McpCallLog | None = None

    @property
    def started(self) -> bool:
        """服务是否已完成启动（端口已绑定）。"""

        return bool(getattr(self.server, "started", False))

    @property
    def alive(self) -> bool:
        """服务线程是否仍在运行。"""

        return self.started and self.thread.is_alive()

    @property
    def port(self) -> int:
        """实际监听端口；``port=0`` 时由系统分配。"""

        servers = getattr(self.server, "servers", None) or []
        for srv in servers:
            for sock in getattr(srv, "sockets", []) or []:
                return int(sock.getsockname()[1])
        return self.config.port

    @property
    def url(self) -> str:
        """ScienceDiscovery 配置时使用的端点 URL。"""

        return f"http://{self.config.host}:{self.port}{self.config.path}"

    def stop(self, timeout: float = 5.0) -> None:
        """请求服务退出并等待线程结束。"""

        self.server.should_exit = True
        self.thread.join(timeout=timeout)
        if self.thread.is_alive():
            logger.warning("MCP 服务线程在 %.1fs 内未退出", timeout)


def start_mcp_server(
    settings: AppSettings,
    facade: RuntimeFacade,
    *,
    toolset: StationToolset | None = None,
    call_log: McpCallLog | None = None,
) -> McpServerHandle | None:
    """按配置在后台线程启动 MCP 服务。

    Args:
        settings: 应用配置。
        facade: 运行时门面。
        toolset: 可选的已构造工具面（测试用）；缺省按配置构造。
        call_log: 可选调用日志；缺省在工作区 ``station/`` 下新建一个。

    Returns:
        服务句柄（启动失败时 ``started`` 为 False）；未启用、依赖缺失或配置非法时返回 None。
    """

    reason = mcp_preflight(settings)
    if reason == "disabled":
        return None
    if reason == "dependency_missing":
        logger.warning("SMARTACCESS_MCP_ENABLED=true 但未安装 mcp/uvicorn，MCP 服务未启动")
        return None
    if reason == "non_loopback":
        logger.error(
            "MCP 服务拒绝绑定非 loopback 地址 %s；Unified MCP 只在本机暴露", settings.mcp_host
        )
        return None
    import uvicorn

    if call_log is None:
        call_log = McpCallLog(facade.workspace_dir())
    toolset = toolset or StationToolset(facade=facade, grant_secret=settings.grant_secret)
    token, token_path = (
        (settings.mcp_token, None)
        if settings.mcp_token
        else load_or_create_token(facade.workspace_dir())
    )
    config = McpServerConfig(
        token=token, host=settings.mcp_host, port=settings.mcp_port
    )
    app = build_mcp_app(toolset, config, call_log=call_log)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=config.host,
            port=config.port,
            log_level="warning",
            access_log=False,
        )
    )
    thread = threading.Thread(target=_serve, args=(server,), name="smartaccess-mcp", daemon=True)
    thread.start()
    deadline = time.monotonic() + 5.0
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    handle = McpServerHandle(
        config=config,
        token_path=token_path,
        server=server,
        thread=thread,
        call_log=call_log,
    )
    if not handle.started:
        # 端口被占用或启动超时：让残留线程退出，避免句柄被丢弃后留下僵尸服务。
        server.should_exit = True
        thread.join(timeout=1.0)
        logger.error("MCP 服务启动失败（端口 %s 被占用或启动超时）", settings.mcp_port)
        return handle
    logger.info(
        "Unified MCP 已启动: %s（token: %s）",
        handle.url,
        token_path if token_path is not None else "SMARTACCESS_MCP_TOKEN",
    )
    return handle
