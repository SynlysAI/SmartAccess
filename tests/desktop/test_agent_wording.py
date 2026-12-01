"""产品文案与 MCP 工具描述面向「AI Agent」通用描述，不把 ScienceDiscovery 写死在界面里。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

from smartaccess.bootstrap import build_runtime_facade  # noqa: E402
from smartaccess.desktop.pages.settings_page import SystemSettingsPage  # noqa: E402
from smartaccess.desktop.shell.main_window import MainWindow  # noqa: E402
from smartaccess.runtime.application.facade import RuntimeFacade  # noqa: E402
from smartaccess.shared.config.settings import AppSettings  # noqa: E402
from smartaccess.station.mcp_server import register_tools  # noqa: E402
from smartaccess.station.mcp_tools import StationToolset  # noqa: E402

_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP  # noqa: PLW0603
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _facade(tmp_path: Path) -> RuntimeFacade:
    return build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))


def test_settings_and_pill_speak_of_ai_agent_not_a_specific_product(tmp_path: Path) -> None:
    _app()
    facade = _facade(tmp_path)
    page = SystemSettingsPage(facade)
    window = MainWindow(facade.settings(), facade)

    assert "AI Agent" in page._mcp_enabled.text()
    hint_texts = [label.text() for label in page.findChildren(QLabel)]
    assert any("Agent 侧配置时从文件读取" in text for text in hint_texts)
    assert not any("ScienceDiscovery 配置时" in text for text in hint_texts)
    assert "AI Agent" in window._mcp_pill.toolTip()
    window._refresh_mcp_indicator()
    assert "Unified MCP（AI Agent → SmartAccess）" in window._mcp_pill.toolTip()
    assert "ScienceDiscovery" not in window._mcp_pill.toolTip()


def test_running_status_reason_is_agent_generic(tmp_path: Path, monkeypatch) -> None:
    _app()
    import socket

    monkeypatch.delenv("SMARTACCESS_MCP_ENABLED", raising=False)
    facade = _facade(tmp_path)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    status = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=port, token="t")
    try:
        assert status.state == "running"
        assert "AI Agent" in (status.reason or "")
        assert "ScienceDiscovery" not in (status.reason or "")
    finally:
        facade.stop_mcp_server()


class _RecordingServer:
    def __init__(self) -> None:
        self.descriptions: dict[str, str] = {}

    def add_tool(self, fn, *, name, annotations, description) -> None:
        self.descriptions[name] = description


def test_mcp_tool_descriptions_are_agent_generic(tmp_path: Path) -> None:
    toolset = StationToolset(facade=_facade(tmp_path), grant_secret=None)
    server = _RecordingServer()

    names = register_tools(server, toolset)

    assert "submit_proposal" in names
    assert "ScienceDiscovery" not in server.descriptions["submit_proposal"]
    assert "AI Agent" in server.descriptions["submit_proposal"]
    for name, description in server.descriptions.items():
        assert "ScienceDiscovery" not in description, name
