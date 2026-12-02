"""M1-3：MCP Streamable-HTTP 骨架——鉴权、健康检查、工具面形状。"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import os
import stat
from pathlib import Path

import httpx
import pytest

pytest.importorskip("mcp", reason="smartaccess[mcp] 未安装")

from mcp.client.session import ClientSession  # noqa: E402

from smartaccess.bootstrap import build_runtime_facade  # noqa: E402
from smartaccess.shared.config.settings import AppSettings  # noqa: E402
from smartaccess.shared.contracts import AnchorsContract, load_yaml_contract  # noqa: E402
from smartaccess.station.mcp_server import (  # noqa: E402
    HEALTH_PATH,
    MCP_PATH,
    is_loopback,
    load_or_create_token,
    start_mcp_server,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "docs/contracts/examples/windows_calculator"
EXPECTED_TOOLS = {
    "list_instruments",
    "get_instrument_capabilities",
    "get_instrument_state",
    "capture_screen",
    "resolve_anchor",
    "validate_workflow",
    "prepare_run",
    "execute_approved_workflow",
    "cancel_run",
    "list_data_assets",
    "parse_data_asset",
    "get_run_trace",
    "get_evidence_bundle",
    "submit_proposal",
    "get_evaluation_result",
}


@pytest.fixture
def server(tmp_path: Path):
    facade = build_runtime_facade(
        AppSettings(workspace_dir=tmp_path, ocr_mode="stub")
    )
    facade.save_instrument(load_yaml_contract(EXAMPLE / "anchors.yaml", AnchorsContract))
    handle = start_mcp_server(
        AppSettings(
            workspace_dir=tmp_path,
            ocr_mode="stub",
            mcp_enabled=True,
            mcp_port=0,
            grant_secret="secret",
        ),
        facade,
    )
    assert handle is not None and handle.started, "MCP 服务未启动"
    yield handle
    handle.stop()


def _url(handle, path: str) -> str:
    return f"http://{handle.config.host}:{handle.port}{path}"


def _headers(handle) -> dict[str, str]:
    return {"Authorization": f"Bearer {handle.config.token}"}


def _mcp_client(url: str, headers: dict[str, str]):
    """兼容 mcp SDK 两代 Streamable-HTTP client（1.30 起改为传 httpx.AsyncClient）。"""

    module = importlib.import_module("mcp.client.streamable_http")
    new = getattr(module, "streamable_http_client", None)
    if new is not None and "http_client" in inspect.signature(new).parameters:
        return new(url, http_client=httpx.AsyncClient(headers=headers))
    return module.streamablehttp_client(url, headers=headers)


def test_health_is_open_and_mcp_requires_token(server) -> None:
    async def run() -> None:
        async with httpx.AsyncClient() as client:
            health = await client.get(_url(server, HEALTH_PATH))
            assert health.status_code == 200
            assert health.json()["service"] == "smartaccess-station"

            anonymous = await client.post(
                _url(server, MCP_PATH), json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}
            )
            assert anonymous.status_code == 401
            assert anonymous.json()["error"]["code"] == "UNAUTHORIZED"

            wrong = await client.post(
                _url(server, MCP_PATH),
                headers={"Authorization": "Bearer nope"},
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            )
            assert wrong.status_code == 401

    asyncio.run(run())


def test_tool_surface_has_no_coordinate_level_tools(server) -> None:
    async def run() -> None:
        async with _mcp_client(_url(server, MCP_PATH), _headers(server)) as (read, write, _):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                assert init.serverInfo.name == "smartaccess-station"
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                assert set(tools) == EXPECTED_TOOLS
                forbidden = {"click", "double_click", "type", "hotkey", "press_enter"}
                assert not (set(tools) & forbidden)
                assert not any(
                    "coordinate" in (tool.description or "").lower() for tool in tools.values()
                )
                assert tools["list_instruments"].annotations.readOnlyHint is True
                assert tools["execute_approved_workflow"].annotations.destructiveHint is True
                assert tools["prepare_run"].annotations.readOnlyHint is False
                assert tools["prepare_run"].annotations.destructiveHint is False
                assert "[workflow]" in tools["prepare_run"].description
                # 参数 schema 由显式签名生成
                properties = tools["prepare_run"].inputSchema["properties"]
                assert set(properties) == {"grant", "workflow", "parameters", "mode"}

    asyncio.run(run())


def test_tools_return_the_unified_envelope(server) -> None:
    async def run() -> None:
        async with _mcp_client(_url(server, MCP_PATH), _headers(server)) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.call_tool("list_instruments", {})
                assert listed.isError is False
                payload = listed.structuredContent
                assert payload["ok"] is True
                assert payload["trace_id"].startswith("mcp_")
                assert payload["data"]["instruments"][0]["instrument_id"] == (
                    "通用-演示环境-Windows计算器-01"
                )
                # 文本内容也是同一份 JSON，便于只读文本的客户端
                assert json.loads(listed.content[0].text)["ok"] is True

                denied = await session.call_tool(
                    "execute_approved_workflow", {"run_id": "run_nope"}
                )
                assert denied.isError is False
                assert denied.structuredContent["ok"] is False
                assert denied.structuredContent["error"]["code"] == "NOT_FOUND"
                assert denied.structuredContent["data"] is None

    asyncio.run(run())


def test_disabled_flag_means_zero_footprint(tmp_path: Path) -> None:
    facade = build_runtime_facade(
        AppSettings(workspace_dir=tmp_path, ocr_mode="stub")
    )
    assert start_mcp_server(AppSettings(workspace_dir=tmp_path), facade) is None
    assert not (tmp_path / "station" / "mcp_token").exists()


def test_tool_calls_are_logged_as_metadata_only(server) -> None:
    """M-UI：每次工具调用只记元数据；请求体与结果不进日志。"""

    async def run() -> None:
        async with _mcp_client(_url(server, MCP_PATH), _headers(server)) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await session.call_tool("list_instruments", {})
                await session.call_tool("get_instrument_state", {"instrument_id": "missing"})

    asyncio.run(run())

    recent = {item.tool: item for item in server.call_log.recent(10)}
    assert recent["list_instruments"].ok is True
    assert recent["list_instruments"].error_code is None
    assert recent["get_instrument_state"].ok is False
    assert recent["get_instrument_state"].error_code == "NOT_FOUND"
    assert recent["list_instruments"].trace_id.startswith("mcp_")
    assert server.call_log.path.parent.name == "station"
    raw = server.call_log.path.read_text(encoding="utf-8")
    assert server.config.token not in raw
    assert "grant" not in raw.lower()
    assert "instrument_id" not in raw  # 响应体不落盘


def test_refuses_non_loopback_host(tmp_path: Path) -> None:
    facade = build_runtime_facade(
        AppSettings(workspace_dir=tmp_path, ocr_mode="stub")
    )
    assert (
        start_mcp_server(
            AppSettings(
                workspace_dir=tmp_path, ocr_mode="stub", mcp_enabled=True, mcp_host="0.0.0.0"
            ),
            facade,
        )
        is None
    )
    assert is_loopback("127.0.0.1") and is_loopback("localhost") and is_loopback("::1")
    assert not is_loopback("192.168.1.10")


def test_token_file_is_created_once_with_owner_only_permissions(tmp_path: Path) -> None:
    token, path = load_or_create_token(tmp_path)
    assert path == tmp_path / "station" / "mcp_token"
    assert token and path.read_text(encoding="utf-8").strip() == token
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    again, same_path = load_or_create_token(tmp_path)
    assert again == token and same_path == path
