"""Unified MCP 全链路脚本化联调（M1-10 前置）。

用**真实 MCP transport** 按 ScienceDiscovery 的调用顺序打一遍站端，
把每一步的请求 / 响应录成 fixture，SD 侧的 client 测试直接拿录制的 fixture 回放，
联调当天只剩「换 token 跑一遍」。

两种运行方式：

```bash
# 1) 内嵌 stub 站点：自带 facade + MCP Server + 脚本化 OCR，录制 fixture（默认）
smartaccess-mcp-rehearsal --output docs/contracts/fixtures/mcp_rehearsal.json

# 2) 对着一台真实的、已开启 MCP 的 SmartAccess 桌面端跑同一套脚本
smartaccess-mcp-rehearsal --url http://127.0.0.1:7010/mcp \
    --token-file workspace/station/mcp_token --workflow path/to/workflow.yaml
# grant 密钥从 SMARTACCESS_GRANT_SECRET 读取
```

覆盖的路径：

- 正常链路：`list_instruments → get_instrument_capabilities → validate_workflow →
  prepare_run → execute_approved_workflow → get_run_trace（分页 + 断连重连补齐）→
  get_evidence_bundle`；
- 异常链路：重复 execute（CONFLICT）、未知 run / session（NOT_FOUND）、
  cancel_run 的两种语义（未执行则丢弃 / 执行中则请求取消）、草稿能力被
  `prepare_run` 拒绝（PRECONDITION_FAILED，仅内嵌模式）、MCP 层参数校验错误（isError）；
- HTTP 层：`/healthz` 免鉴权、无 token 访问 `/mcp` 得 401 信封。

fixture 里**不含** token 与 grant 密钥；grant 签名用的是一次性随机密钥。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import inspect
import json
import os
import secrets
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from smartaccess import __version__
from smartaccess.shared.contracts import ExecutionGrant, WorkflowContract, load_yaml_contract
from smartaccess.station.grant import issue_grant

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_FIXTURE = REPO_ROOT / "docs/contracts/fixtures/mcp_rehearsal.json"
DEFAULT_INSTRUMENT = "通用-演示环境-Windows计算器-01"
DEFAULT_WORKFLOW = REPO_ROOT / "docs/contracts/examples/windows_calculator/workflow.yaml"
TERMINAL_SESSION_STATUSES = frozenset({"completed", "failed", "cancelled"})
POLL_INTERVAL_SECONDS = 0.5
POLL_TIMEOUT_SECONDS = 60.0


class RehearsalFailure(AssertionError):
    """某一步的结果与预期不符。"""


# ------------------------------------------------------------------ recording
@dataclass(slots=True)
class Step:
    """一次工具调用的记录。"""

    name: str
    tool: str
    arguments: dict[str, Any]
    structured: dict[str, Any] | None
    text: str | None
    is_error: bool
    expect: str
    elapsed_ms: int

    @property
    def error_code(self) -> str | None:
        if self.structured and isinstance(self.structured.get("error"), Mapping):
            code = self.structured["error"].get("code")
            return str(code) if code else None
        return "MCP_IS_ERROR" if self.is_error else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "request": {"tool": self.tool, "arguments": self.arguments},
            # 文本内容就是 structuredContent 的 JSON 序列化，不重复记录。
            "response": {"structuredContent": self.structured, "isError": self.is_error},
            "expect": self.expect,
            "error_code": self.error_code,
            "elapsed_ms": self.elapsed_ms,
        }


@dataclass(slots=True)
class RehearsalReport:
    """整次联调的记录。"""

    meta: dict[str, Any]
    http: list[dict[str, Any]] = field(default_factory=list)
    server: dict[str, Any] = field(default_factory=dict)
    tools: list[dict[str, Any]] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def step(self, name: str) -> Step:
        """按名字取某一步。"""

        return next(item for item in self.steps if item.name == name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "kind": "smartaccess_mcp_rehearsal",
            "meta": self.meta,
            "http": self.http,
            "server": self.server,
            "tools": self.tools,
            "steps": [step.to_dict() for step in self.steps],
            "skipped": self.skipped,
            "volatile_fields": [
                "meta.recorded_at",
                "steps[*].elapsed_ms",
                "steps[*].response.structuredContent.trace_id",
                "steps[*].request.arguments.grant.signature",
                "steps[*].request.arguments.run_id",
                "steps[*].response.structuredContent.data.run_id",
                "steps[*].response.structuredContent.data.session_id",
                "steps[*].response.structuredContent.data.records[*].timestamp",
                "steps[*].response.structuredContent.data.bundle_hash",
            ],
        }

    def write(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return path


# -------------------------------------------------------------------- client
def _connect(url: str, token: str):
    """兼容 mcp SDK 两代 Streamable-HTTP client（1.30 起改为传 httpx.AsyncClient）。"""

    module = importlib.import_module("mcp.client.streamable_http")
    headers = {"Authorization": f"Bearer {token}"}
    new = getattr(module, "streamable_http_client", None)
    if new is not None and "http_client" in inspect.signature(new).parameters:
        return new(url, http_client=httpx.AsyncClient(headers=headers))
    return module.streamablehttp_client(url, headers=headers)


class _Client:
    """把一次 MCP 会话包装成「调用 + 记录 + 断言」。"""

    def __init__(self, session: Any, report: RehearsalReport) -> None:
        self._session = session
        self._report = report

    async def call(
        self,
        name: str,
        tool: str,
        arguments: dict[str, Any],
        *,
        expect_error: str | None = None,
        expect_mcp_error: bool = False,
    ) -> dict[str, Any]:
        """调用工具并记录；``expect_error`` 断言业务信封错误码，``expect_mcp_error`` 断言 isError。"""

        started = time.monotonic()
        result = await self._session.call_tool(tool, arguments)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        structured = result.structuredContent
        structured = dict(structured) if isinstance(structured, Mapping) else None
        text = result.content[0].text if result.content else None
        expect = (
            f"error {expect_error}"
            if expect_error
            else ("isError" if expect_mcp_error else "ok")
        )
        step = Step(
            name=name,
            tool=tool,
            arguments=arguments,
            structured=structured,
            text=text,
            is_error=bool(result.isError),
            expect=expect,
            elapsed_ms=elapsed_ms,
        )
        self._report.steps.append(step)
        if expect_error is not None and step.error_code != expect_error:
            raise RehearsalFailure(
                f"[{name}] expected error {expect_error}, got {step.error_code}: {text}"
            )
        if expect_mcp_error and not step.is_error:
            raise RehearsalFailure(f"[{name}] expected MCP-level isError, got: {text}")
        if expect_error is None and not expect_mcp_error:
            if step.is_error or not structured or not structured.get("ok"):
                raise RehearsalFailure(f"[{name}] expected ok envelope, got: {text}")
        return structured or {}

    async def poll_trace(
        self,
        session_id: str,
        *,
        after_seq: int,
        prefix: str,
        expect_status: str,
    ) -> dict[str, Any]:
        """按 ``after_seq`` 增量拉取直到终态且无更多记录；每一轮都记录。"""

        deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
        next_seq = after_seq
        round_index = 0
        while time.monotonic() < deadline:
            round_index += 1
            data = (
                await self.call(
                    f"{prefix}_trace_catch_up_{round_index}",
                    "get_run_trace",
                    {"session_id": session_id, "after_seq": next_seq, "limit": 3},
                )
            )["data"]
            next_seq = data["next_after_seq"]
            status = (data.get("session") or {}).get("status")
            if status == expect_status and not data["has_more"]:
                return data
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
        raise RehearsalFailure(f"session {session_id} did not reach '{expect_status}' in time")

    async def wait_for_records(self, session_id: str, *, minimum: int) -> None:
        """等待后台运行写出足够多的轨迹记录；这些探测调用不计入录制。"""

        deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            result = await self._session.call_tool(
                "get_run_trace", {"session_id": session_id, "limit": 1}
            )
            data = (result.structuredContent or {}).get("data") or {}
            if int(data.get("total") or 0) >= minimum:
                return
            await asyncio.sleep(POLL_INTERVAL_SECONDS)
        raise RehearsalFailure(f"session {session_id} produced fewer than {minimum} records")


# ----------------------------------------------------------------- rehearsal
async def rehearse(
    url: str,
    token: str,
    *,
    workflow: WorkflowContract,
    instrument_id: str,
    grant_secret: str,
    subject: str = "user:rehearsal",
    approver: str = "user:rehearsal-approver",
    before_draft_gate: Callable[[], None] | None = None,
    after_draft_gate: Callable[[], None] | None = None,
) -> RehearsalReport:
    """对一个 MCP 端点跑完整套联调步骤并返回记录。

    Args:
        url: Streamable-HTTP 端点（``.../mcp``）。
        token: Bearer token。
        workflow: 要执行的工作流（SD 会把它作为 JSON 内联传入）。
        instrument_id: 目标仪器。
        grant_secret: 本地签发 grant 的密钥（模拟 SpecLabOS）。
        subject: grant 的 subject。
        approver: grant 的 approver。
        before_draft_gate: 站端回调：把能力切到 draft（仅内嵌模式提供）。
        after_draft_gate: 站端回调：把能力激活回 active。

    Returns:
        联调记录。

    Raises:
        RehearsalFailure: 任一步与预期不符。
    """

    from mcp.client.session import ClientSession

    report = RehearsalReport(
        meta={
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "smartaccess_version": __version__,
            "mcp_sdk_version": _sdk_version("mcp"),
            "transport": "streamable-http",
            "instrument_id": instrument_id,
            "workflow_id": workflow.metadata.workflow_id,
            "secrets": "ephemeral; token and grant secret are never recorded",
        }
    )
    raw_workflow = json.loads(workflow.model_dump_json(exclude_none=True))
    split_at = url.rfind("/")
    base_url, mcp_path = url[:split_at], url[split_at:]

    # ---- HTTP 层：健康检查免鉴权，无 token 访问 /mcp 得 401 信封
    async with httpx.AsyncClient() as http:
        health = await http.get(f"{base_url}/healthz")
        report.http.append(
            {
                "name": "healthz_without_token",
                "request": {"method": "GET", "path": "/healthz"},
                "status": health.status_code,
                "body": health.json(),
            }
        )
        if health.status_code != 200:
            raise RehearsalFailure("healthz must be open without a token")
        anonymous = await http.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        report.http.append(
            {
                "name": "initialize_without_token",
                "request": {"method": "POST", "path": mcp_path, "authorization": None},
                "status": anonymous.status_code,
                "body": anonymous.json(),
            }
        )
        if anonymous.status_code != 401 or anonymous.json()["error"]["code"] != "UNAUTHORIZED":
            raise RehearsalFailure("POST /mcp without token must return 401 UNAUTHORIZED")

    def issue(workflow_revision: str) -> dict[str, Any]:
        """本地扮演 SpecLabOS：用共享密钥签一张 grant。"""

        now = datetime.now(timezone.utc)
        grant = ExecutionGrant.model_validate(
            {
                "grant_id": f"grant_rehearsal_{secrets.token_hex(3)}",
                "subject": subject,
                "instrument_id": instrument_id,
                "workflow_revision": workflow_revision,
                "parameters": {},
                "scope": ["execute"],
                "issued_at": now.isoformat(),
                "expires_at": (now + timedelta(hours=1)).isoformat(),
                "approver": approver,
            }
        )
        return issue_grant(grant, secret=grant_secret).model_dump(mode="json")

    # ---- 会话 1：发现 → 校验 → 准备 → 执行 → 第一页轨迹，然后「断开」
    async with _connect(url, token) as (read, write, _):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            report.server = {
                "name": init.serverInfo.name,
                "protocol_version": init.protocolVersion,
                "instructions": init.instructions,
            }
            tools_result = await session.list_tools()
            report.tools = [
                tool.model_dump(mode="json", exclude_none=True) for tool in tools_result.tools
            ]
            client = _Client(session, report)
            await client.call("list_instruments", "list_instruments", {})
            await client.call(
                "get_instrument_capabilities",
                "get_instrument_capabilities",
                {"instrument_id": instrument_id},
            )
            await client.call(
                "get_instrument_state_idle",
                "get_instrument_state",
                {"instrument_id": instrument_id},
            )
            validated = await client.call(
                "validate_workflow",
                "validate_workflow",
                {"workflow": raw_workflow, "instrument_id": instrument_id},
            )
            if not validated["data"]["ok"]:
                raise RehearsalFailure(
                    f"validate_workflow reported issues: {validated['data']['issues']}"
                )
            workflow_revision = validated["data"]["workflow_revision"]
            prepared = await client.call(
                "prepare_run",
                "prepare_run",
                {"grant": issue(workflow_revision), "workflow": raw_workflow},
            )
            run_id = prepared["data"]["run_id"]
            executed = await client.call(
                "execute_approved_workflow", "execute_approved_workflow", {"run_id": run_id}
            )
            session_id = executed["data"]["session_id"]
            await client.call(
                "execute_again_same_run",
                "execute_approved_workflow",
                {"run_id": run_id},
                expect_error="CONFLICT",
            )
            await client.call(
                "get_instrument_state_busy",
                "get_instrument_state",
                {"instrument_id": instrument_id},
            )
            # 第一页只取 2 条，制造分页；随后关闭会话模拟断连。
            await client.wait_for_records(session_id, minimum=3)
            first = await client.call(
                "run_trace_page_1", "get_run_trace", {"session_id": session_id, "limit": 2}
            )
            if not first["data"]["has_more"]:
                raise RehearsalFailure("expected the trace to be paginated with limit=2")
            next_seq = first["data"]["next_after_seq"]

    # ---- 会话 2：重连后用 after_seq 补齐，再取证与异常路径
    async with _connect(url, token) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            client = _Client(session, report)
            final = await client.poll_trace(
                session_id, after_seq=next_seq, prefix="reconnect", expect_status="completed"
            )
            if len(final["records"]) == 0:
                raise RehearsalFailure("catch-up returned no records")
            await client.call("get_evidence_bundle", "get_evidence_bundle", {"session_id": session_id})
            await client.call(
                "get_run_trace_unknown_session",
                "get_run_trace",
                {"session_id": "run_does_not_exist"},
                expect_error="NOT_FOUND",
            )
            await client.call(
                "cancel_unknown_run",
                "cancel_run",
                {"run_id": "run_does_not_exist"},
                expect_error="NOT_FOUND",
            )
            # evolution 组：形状错误 → INVALID_ARGUMENT；未知提案 → NOT_FOUND
            await client.call(
                "submit_proposal_invalid_shape",
                "submit_proposal",
                {"proposal": {"proposal_id": "prop_rehearsal"}},
                expect_error="INVALID_ARGUMENT",
            )
            await client.call(
                "get_evaluation_result_unknown_proposal",
                "get_evaluation_result",
                {"proposal_id": "prop_does_not_exist"},
                expect_error="NOT_FOUND",
            )
            # MCP 层参数校验：缺必填参数 → isError，不是业务信封
            await client.call(
                "missing_required_argument", "get_run_trace", {}, expect_mcp_error=True
            )

            # cancel_run 语义 1：已准备、未执行 → 丢弃准备结果，之后 execute 得 NOT_FOUND
            prepared2 = await client.call(
                "prepare_run_for_cancel",
                "prepare_run",
                {"grant": issue(workflow_revision), "workflow": raw_workflow},
            )
            await client.call(
                "cancel_prepared_run", "cancel_run", {"run_id": prepared2["data"]["run_id"]}
            )
            await client.call(
                "execute_cancelled_prepared_run",
                "execute_approved_workflow",
                {"run_id": prepared2["data"]["run_id"]},
                expect_error="NOT_FOUND",
            )

            # cancel_run 语义 2：执行中 → 请求取消，轨迹终态为 cancelled
            prepared3 = await client.call(
                "prepare_run_for_cancel_while_running",
                "prepare_run",
                {"grant": issue(workflow_revision), "workflow": raw_workflow},
            )
            executed3 = await client.call(
                "execute_then_cancel",
                "execute_approved_workflow",
                {"run_id": prepared3["data"]["run_id"]},
            )
            session3 = executed3["data"]["session_id"]
            await client.call(
                "cancel_running_run", "cancel_run", {"run_id": prepared3["data"]["run_id"]}
            )
            await client.poll_trace(
                session3, after_seq=0, prefix="cancel", expect_status="cancelled"
            )

            # 草稿门禁：只有内嵌模式能在站端切换 lifecycle
            if before_draft_gate is None or after_draft_gate is None:
                report.skipped.append("draft_gate (needs station-side lifecycle control)")
            else:
                before_draft_gate()
                try:
                    draft_check = await client.call(
                        "validate_workflow_draft_capability",
                        "validate_workflow",
                        {"workflow": raw_workflow, "instrument_id": instrument_id},
                    )
                    if not draft_check["data"]["warnings"]:
                        raise RehearsalFailure("draft capability must produce a warning")
                    await client.call(
                        "prepare_run_draft_refused",
                        "prepare_run",
                        {"grant": issue(workflow_revision), "workflow": raw_workflow},
                        expect_error="PRECONDITION_FAILED",
                    )
                finally:
                    after_draft_gate()
                activated = await client.call(
                    "prepare_run_after_activation",
                    "prepare_run",
                    {"grant": issue(workflow_revision), "workflow": raw_workflow},
                )
                await client.call(
                    "cancel_after_activation",
                    "cancel_run",
                    {"run_id": activated["data"]["run_id"]},
                )
    return report


def _sdk_version(name: str) -> str | None:
    try:
        import importlib.metadata as metadata

        return metadata.version(name)
    except Exception:  # noqa: BLE001 - 元数据缺失不致命
        return None


# ------------------------------------------------------------------ embedded
def build_embedded_station(workspace_dir: Path, *, token: str, grant_secret: str):
    """用 stub 自动化 + 脚本化 OCR 装一台「计算器」站点，并启动 MCP Server。

    Returns:
        ``(handle, facade, workflow)``。
    """

    from smartaccess.bootstrap import build_runtime_facade
    from smartaccess.runtime.application.ports import OcrReading
    from smartaccess.shared.config.settings import AppSettings
    from smartaccess.shared.contracts import AnchorsContract
    from smartaccess.station.mcp_server import start_mcp_server

    example = REPO_ROOT / "docs/contracts/examples/windows_calculator"
    facade = build_runtime_facade(AppSettings(workspace_dir=workspace_dir, ocr_mode="stub"))
    facade.save_instrument(load_yaml_contract(example / "anchors.yaml", AnchorsContract))
    capability_dir = workspace_dir / "anchors" / DEFAULT_INSTRUMENT
    capability_dir.mkdir(parents=True, exist_ok=True)
    (capability_dir / "instrument_capability.yaml").write_bytes(
        (example / "instrument_capability.yaml").read_bytes()
    )
    facade.providers()["automation"]._window_title = "Calculator"
    facade._orchestrator._observer._vision.read_roi_text = lambda *, screenshot, anchor, roi=None: OcrReading(
        roi=anchor.id, text="46", confidence=0.95
    )
    if facade.capabilities is not None:
        facade.capabilities.load_all()
    workflow = load_yaml_contract(example / "workflow.yaml", WorkflowContract)
    handle = start_mcp_server(
        AppSettings(
            workspace_dir=workspace_dir,
            ocr_mode="stub",
            mcp_enabled=True,
            mcp_port=0,
            mcp_token=token,
            grant_secret=grant_secret,
        ),
        facade,
    )
    if handle is None or not handle.started:
        raise RuntimeError("embedded MCP server failed to start")
    return handle, facade, workflow


def run_embedded(*, output: Path | None = DEFAULT_FIXTURE) -> RehearsalReport:
    """在内嵌 stub 站点上跑完整套联调并写 fixture。"""

    from smartaccess.station.capability import capability_path

    token = secrets.token_urlsafe(24)
    grant_secret = secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory(prefix="sa-mcp-rehearsal-") as tmp:
        handle, facade, workflow = build_embedded_station(
            Path(tmp), token=token, grant_secret=grant_secret
        )
        try:
            path = capability_path(Path(tmp), DEFAULT_INSTRUMENT)
            active_yaml = path.read_text(encoding="utf-8")
            draft_yaml = active_yaml.replace("lifecycle: active", "lifecycle: draft")
            assert draft_yaml != active_yaml, "example capability must declare lifecycle: active"

            def set_draft() -> None:
                path.write_text(draft_yaml, encoding="utf-8")
                facade.capabilities.load_all()  # type: ignore[union-attr]

            def set_active() -> None:
                path.write_text(active_yaml, encoding="utf-8")
                facade.capabilities.load_all()  # type: ignore[union-attr]

            report = asyncio.run(
                rehearse(
                    handle.url,
                    token,
                    workflow=workflow,
                    instrument_id=DEFAULT_INSTRUMENT,
                    grant_secret=grant_secret,
                    before_draft_gate=set_draft,
                    after_draft_gate=set_active,
                )
            )
        finally:
            handle.stop()
    if output is not None:
        report.write(output)
    return report


# ----------------------------------------------------------------------- cli
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="smartaccess-mcp-rehearsal",
        description="用真实 MCP transport 对 SmartAccess 站点跑全链路联调并录制 fixture。",
    )
    parser.add_argument("--url", default=None, help="外部端点；省略时启动内嵌 stub 站点")
    parser.add_argument("--token", default=None, help="Bearer token（外部模式）")
    parser.add_argument("--token-file", default=None, help="从文件读 token（外部模式）")
    parser.add_argument(
        "--grant-secret",
        default=None,
        help="签发 grant 的密钥；缺省读 SMARTACCESS_GRANT_SECRET",
    )
    parser.add_argument("--instrument-id", default=DEFAULT_INSTRUMENT, help="目标仪器")
    parser.add_argument("--workflow", default=str(DEFAULT_WORKFLOW), help="工作流 YAML 路径")
    parser.add_argument("--output", default=str(DEFAULT_FIXTURE), help="fixture 输出路径")
    parser.add_argument("--json", action="store_true", help="把完整记录打印为 JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    workflow = load_yaml_contract(Path(args.workflow), WorkflowContract)
    try:
        if args.url:
            token = args.token or (
                Path(args.token_file).read_text(encoding="utf-8").strip()
                if args.token_file
                else None
            )
            secret = args.grant_secret or os.getenv("SMARTACCESS_GRANT_SECRET")
            if not token or not secret:
                print(
                    "外部模式需要 --token/--token-file 与 --grant-secret（或 SMARTACCESS_GRANT_SECRET）",
                    file=sys.stderr,
                )
                return 2
            report = asyncio.run(
                rehearse(
                    args.url,
                    token,
                    workflow=workflow,
                    instrument_id=args.instrument_id,
                    grant_secret=secret,
                )
            )
            if args.output:
                report.write(Path(args.output))
        else:
            report = run_embedded(output=Path(args.output))
    except RehearsalFailure as exc:
        print(f"REHEARSAL FAILED: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        for step in report.steps:
            mark = step.error_code or "ok"
            print(f"{mark:>22}  {step.name:<44} {step.elapsed_ms:>5} ms")
        for name in report.skipped:
            print(f"{'skipped':>22}  {name}")
        print(f"\n{len(report.steps)} steps recorded -> {args.output}")
    return 0


def entrypoint() -> None:
    sys.exit(main())


if __name__ == "__main__":  # pragma: no cover
    entrypoint()
