"""M-UI UI-0：门面持有 MCP 句柄，启停 / 重启 / token 轮换 / 环境变量覆盖都有真实语义。"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import socket
from pathlib import Path

import httpx
import pytest

pytest.importorskip("mcp", reason="smartaccess[mcp] 未安装")

from mcp.client.session import ClientSession  # noqa: E402

from smartaccess.bootstrap import build_runtime_facade  # noqa: E402
from smartaccess.shared.config.settings import AppSettings  # noqa: E402
from smartaccess.station.mcp_call_log import McpCallLog  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _facade(tmp_path: Path, **overrides):
    values = {"workspace_dir": tmp_path, "ocr_mode": "stub"}
    values.update(overrides)
    return build_runtime_facade(AppSettings(**values))


def _mcp_client(url: str, headers: dict[str, str]):
    module = importlib.import_module("mcp.client.streamable_http")
    new = getattr(module, "streamable_http_client", None)
    if new is not None and "http_client" in inspect.signature(new).parameters:
        return new(url, http_client=httpx.AsyncClient(headers=headers))
    return module.streamablehttp_client(url, headers=headers)


def _list_tools(url: str, token: str) -> int:
    async def run() -> int:
        async with _mcp_client(url, {"Authorization": f"Bearer {token}"}) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return len((await session.list_tools()).tools)

    return asyncio.run(run())


def test_disabled_by_default_and_zero_footprint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("SMARTACCESS_MCP_ENABLED", raising=False)
    facade = _facade(tmp_path)

    status = facade.start_mcp_server()

    assert status.state == "stopped"
    assert status.reason == "未启用"
    assert facade._mcp is None
    assert not (tmp_path / "station").exists()


def test_apply_settings_starts_stops_and_restarts_immediately(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("SMARTACCESS_MCP_ENABLED", raising=False)
    port = _free_port()
    facade = _facade(tmp_path)

    running = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token="t_1")
    assert running.state == "running"
    assert running.url == f"http://127.0.0.1:{port}/mcp"
    assert running.token_source == "config"  # 界面显式配置，不是环境变量
    assert _list_tools(running.url, "t_1") == 14

    # 保存即生效：改端口并换 token，旧端点应消失，新端点用新凭据
    new_port = _free_port()
    rotated = facade.apply_mcp_settings(
        enabled=True, host="127.0.0.1", port=new_port, token="t_2"
    )
    assert rotated.state == "running"
    assert rotated.url == f"http://127.0.0.1:{new_port}/mcp"
    assert rotated.warning is None
    with pytest.raises(Exception):  # noqa: B017 - 旧端口已不再监听
        _list_tools(f"http://127.0.0.1:{port}/mcp", "t_1")
    assert _list_tools(rotated.url, "t_2") == 14

    stopped = facade.apply_mcp_settings(
        enabled=False, host="127.0.0.1", port=new_port, token=None
    )
    assert stopped.state == "stopped"
    assert facade.settings().mcp_enabled is False
    saved = json.loads(AppSettings.user_settings_path(tmp_path).read_text(encoding="utf-8"))
    assert saved["SMARTACCESS_MCP_ENABLED"] == "false"
    assert saved["SMARTACCESS_MCP_PORT"] == str(new_port)


def test_rejects_non_loopback_without_touching_config(tmp_path: Path) -> None:
    facade = _facade(tmp_path)

    status = facade.apply_mcp_settings(enabled=True, host="0.0.0.0", port=7010, token=None)

    assert status.state == "error"
    assert "loopback" in status.reason
    assert facade.settings().mcp_enabled is False
    assert not AppSettings.user_settings_path(tmp_path).exists()


def test_regenerate_token_rotates_file_token_and_invalidates_old_one(tmp_path: Path) -> None:
    port = _free_port()
    facade = _facade(tmp_path)
    running = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token=None)
    assert running.state == "running"
    assert running.token_source == "file"
    token_path = running.token_path
    assert token_path is not None
    old_token = token_path.read_text(encoding="utf-8").strip()
    assert _list_tools(running.url, old_token) == 14

    rotated = facade.regenerate_mcp_token()

    assert rotated.state == "running"
    assert "已轮换" in rotated.reason
    new_token = token_path.read_text(encoding="utf-8").strip()
    assert new_token != old_token
    assert _list_tools(rotated.url, new_token) == 14
    with pytest.raises(Exception):  # noqa: B017 - 旧凭据必须失效
        _list_tools(rotated.url, old_token)


def test_regenerate_token_is_refused_when_token_comes_from_env(tmp_path: Path, monkeypatch) -> None:
    port = _free_port()
    monkeypatch.setenv("SMARTACCESS_MCP_TOKEN", "env_tok")
    facade = _facade(tmp_path)
    running = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token="env_tok")
    assert running.state == "running"
    assert running.token_source == "env"

    refused = facade.regenerate_mcp_token()

    assert refused.state == "running"
    assert refused.warning is not None and "环境变量" in refused.warning
    assert facade.settings().mcp_token == "env_tok"


def test_regenerate_token_replaces_ui_configured_token(tmp_path: Path) -> None:
    """设置页自己填的 token 是 config 来源：轮换应成功，旧 token 失效。"""

    port = _free_port()
    facade = _facade(tmp_path)
    running = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token="ui_tok")
    assert running.state == "running"
    assert running.token_source == "config"
    assert _list_tools(running.url, "ui_tok") == 14

    rotated = facade.regenerate_mcp_token()

    assert rotated.state == "running"
    assert rotated.token_source == "file"
    assert "已轮换" in rotated.reason
    assert facade.settings().mcp_token is None
    saved = json.loads(AppSettings.user_settings_path(tmp_path).read_text(encoding="utf-8"))
    assert saved["SMARTACCESS_MCP_TOKEN"] == ""
    new_token = rotated.token_path.read_text(encoding="utf-8").strip()  # type: ignore[union-attr]
    assert new_token and new_token != "ui_tok"
    assert _list_tools(rotated.url, new_token) == 14
    with pytest.raises(Exception):  # noqa: B017 - 旧凭据必须失效
        _list_tools(rotated.url, "ui_tok")


def test_apply_same_settings_does_not_restart_the_server(tmp_path: Path, monkeypatch) -> None:
    """「保存配置」不该无故让 ScienceDiscovery 断连：值没变就不重启。"""

    monkeypatch.delenv("SMARTACCESS_MCP_ENABLED", raising=False)
    port = _free_port()
    facade = _facade(tmp_path)
    stops: list[int] = []
    original_stop = facade._stop_mcp_handle
    monkeypatch.setattr(
        facade, "_stop_mcp_handle", lambda: (stops.append(1), original_stop())
    )
    first = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token="t")
    handle = facade._mcp
    assert first.state == "running" and len(stops) == 1

    again = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token="t")

    assert again.state == "running"
    assert len(stops) == 1  # 没有再停
    assert facade._mcp is handle  # 同一个服务实例

    new_port = _free_port()
    changed = facade.apply_mcp_settings(
        enabled=True, host="127.0.0.1", port=new_port, token="t"
    )
    assert changed.state == "running" and len(stops) == 2
    assert changed.url == f"http://127.0.0.1:{new_port}/mcp"


def test_apply_retries_when_enabled_but_server_is_not_running(tmp_path: Path) -> None:
    """上次因端口冲突启动失败：不改任何值再点「应用」也应重试并恢复。"""

    port = _free_port()
    blocker = _facade(tmp_path / "blocker", mcp_enabled=True, mcp_port=port)
    assert blocker.start_mcp_server().state == "running"
    facade = _facade(tmp_path)
    failed = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token=None)
    assert failed.state == "error"

    blocker.stop_mcp_server()
    retried = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token=None)

    assert retried.state == "running"
    assert retried.url == f"http://127.0.0.1:{port}/mcp"


def test_env_override_is_reported_as_warning(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SMARTACCESS_MCP_ENABLED", "false")
    port = _free_port()
    facade = _facade(tmp_path)

    status = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token=None)

    # 本次仍然立即生效，但明确告知重启后会被环境变量覆盖
    assert status.state == "running"
    assert status.warning is not None
    assert "SMARTACCESS_MCP_ENABLED" in status.warning


def test_port_conflict_yields_error_state_and_can_recover(tmp_path: Path) -> None:
    port = _free_port()
    blocker = _facade(tmp_path / "blocker", mcp_enabled=True, mcp_port=port)
    assert blocker.start_mcp_server().state == "running"
    facade = _facade(tmp_path)

    conflict = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token=None)

    assert conflict.state == "error"
    assert "被占用" in conflict.reason
    assert facade.settings().mcp_enabled is True

    recovered = facade.apply_mcp_settings(
        enabled=True, host="127.0.0.1", port=_free_port(), token=None
    )
    assert recovered.state == "running"


def test_recent_calls_come_from_the_shared_call_log(tmp_path: Path) -> None:
    facade = _facade(tmp_path)
    assert facade.mcp_recent_calls() == []
    log = McpCallLog(tmp_path)
    log.record(tool="list_instruments", ok=True, trace_id="mcp_1", duration_ms=1)
    facade._mcp_call_log = log

    # 门面重启服务时复用同一份日志，UI 读到的是跨重启的历史
    facade.apply_mcp_settings(
        enabled=True, host="127.0.0.1", port=_free_port(), token="t"
    )
    assert [item.tool for item in facade.mcp_recent_calls()] == ["list_instruments"]
