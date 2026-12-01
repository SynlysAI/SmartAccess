"""M-UI UI-1：「AI 接管」在系统设置里启停 MCP，顶栏状态点与右侧面板反映真实服务状态。"""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")
pytest.importorskip("mcp", reason="smartaccess[mcp] 未安装")

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from smartaccess.bootstrap import build_runtime_facade  # noqa: E402
from smartaccess.desktop.pages.settings_page import SystemSettingsPage  # noqa: E402
from smartaccess.desktop.shell.main_window import MainWindow  # noqa: E402
from smartaccess.shared.config.settings import AppSettings  # noqa: E402


_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _facade(tmp_path: Path):
    return build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))


def test_settings_page_shows_mcp_section_with_stopped_state(tmp_path: Path, monkeypatch) -> None:
    _app()
    settings = AppSettings(workspace_dir=tmp_path, ocr_mode="stub", mcp_enabled=False)
    # 页面在 __init__ / on_show 会回读 AppSettings.from_env()；钉住它，避免开发机 .env 影响断言
    monkeypatch.setattr(AppSettings, "from_env", classmethod(lambda cls, **_kwargs: settings))
    page = SystemSettingsPage(build_runtime_facade(settings))

    assert page._mcp_state.text() == "已停止"
    assert page._mcp_state.property("state") == "neutral"
    assert page._mcp_calls.toPlainText() == "暂无调用记录"
    assert page._mcp_enabled.isChecked() is False
    assert page._mcp_host.text() == "127.0.0.1"
    assert page._mcp_port.value() == 7010


def test_apply_from_settings_starts_and_stops_the_real_server(tmp_path: Path, monkeypatch) -> None:
    _app()
    monkeypatch.delenv("SMARTACCESS_MCP_ENABLED", raising=False)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    facade = _facade(tmp_path)
    page = SystemSettingsPage(facade)
    port = _free_port()

    page._mcp_enabled.setChecked(True)
    page._mcp_host.setText("127.0.0.1")
    page._mcp_port.setValue(port)
    page._mcp_token.setText("")
    running = page._apply_mcp()

    assert running.state == "running"
    assert running.url == f"http://127.0.0.1:{port}/mcp"
    assert running.warning is None
    assert page._mcp_state.text() == "运行中"
    assert page._mcp_state.property("state") == "running"
    assert page._mcp_url.text() == running.url
    assert facade.mcp_status().state == "running"
    saved = json.loads(AppSettings.user_settings_path(tmp_path).read_text(encoding="utf-8"))
    assert saved["SMARTACCESS_MCP_ENABLED"] == "true"
    assert saved["SMARTACCESS_MCP_PORT"] == str(port)
    token_path = running.token_path
    assert token_path is not None and token_path.exists()

    page._mcp_enabled.setChecked(False)
    stopped = page._apply_mcp()

    assert stopped.state == "stopped"
    assert page._mcp_state.text() == "已停止"
    assert page._mcp_url.text() == ""
    assert facade.settings().mcp_enabled is False


def test_non_loopback_host_is_shown_as_error_without_config_change(tmp_path: Path, monkeypatch) -> None:
    _app()
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    facade = _facade(tmp_path)
    page = SystemSettingsPage(facade)
    page._mcp_enabled.setChecked(True)
    page._mcp_host.setText("0.0.0.0")

    status = page._apply_mcp()

    assert status.state == "error"
    assert page._mcp_state.property("state") == "error"
    assert "loopback" in page._mcp_reason.text()
    assert facade.settings().mcp_enabled is False


def test_main_window_pill_and_context_follow_real_mcp_state(tmp_path: Path, monkeypatch) -> None:
    _app()
    monkeypatch.delenv("SMARTACCESS_MCP_ENABLED", raising=False)
    facade = _facade(tmp_path)
    window = MainWindow(facade.settings(), facade)

    assert window._mcp_pill.text() == "AI 接管 · 已停止"
    assert "AI 接管: 已停止" in window._context.text()

    running = facade.apply_mcp_settings(
        enabled=True, host="127.0.0.1", port=_free_port(), token="t"
    )
    window._refresh_mcp_indicator()

    assert running.state == "running"
    assert window._mcp_pill.text() == "AI 接管 · 运行中"
    assert window._mcp_pill.property("state") == "running"
    assert f"AI 接管: 运行中 {running.url}" in window._context.text()
    assert running.url in window._mcp_pill.toolTip()

    facade.stop_mcp_server()
    window._refresh_mcp_indicator()
    assert window._mcp_pill.text() == "AI 接管 · 已停止"


def test_regenerate_token_button_rotates_the_file_token(tmp_path: Path, monkeypatch) -> None:
    _app()
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    facade = _facade(tmp_path)
    page = SystemSettingsPage(facade)
    running = facade.apply_mcp_settings(enabled=True, host="127.0.0.1", port=_free_port(), token=None)
    token_path = running.token_path
    assert token_path is not None
    old = token_path.read_text(encoding="utf-8").strip()

    page._regenerate_mcp_token()

    assert token_path.read_text(encoding="utf-8").strip() != old
    assert page._mcp_state.text() == "运行中"
    assert "已轮换" in page._mcp_reason.text()


def test_token_source_hint_distinguishes_config_file_and_env(tmp_path: Path, monkeypatch) -> None:
    _app()
    monkeypatch.delenv("SMARTACCESS_MCP_TOKEN", raising=False)
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    facade = _facade(tmp_path)
    page = SystemSettingsPage(facade)

    assert "尚未生成 token" in page._mcp_reason.text()  # none

    page._mcp_enabled.setChecked(True)
    page._mcp_token.setText("ui_tok")
    page._apply_mcp(quiet=True)
    assert "界面显式配置" in page._mcp_reason.text()  # config
    assert facade.mcp_status().token_source == "config"

    page._mcp_token.setText("")
    page._apply_mcp(quiet=True)
    assert "token 文件：" in page._mcp_reason.text()  # file

    monkeypatch.setenv("SMARTACCESS_MCP_TOKEN", "env_tok")
    page._mcp_token.setText("env_tok")
    page._apply_mcp(quiet=True)
    assert "环境变量" in page._mcp_reason.text()  # env


def test_show_mcp_section_scrolls_to_the_group(tmp_path: Path) -> None:
    _app()
    facade = _facade(tmp_path)
    page = SystemSettingsPage(facade)
    page.resize(1000, 400)
    page.show()
    QApplication.processEvents()

    page.show_mcp_section()
    QApplication.processEvents()

    # 滚动后 MCP 状态行应落在可视区域内
    visible = page._scroll.viewport().rect()
    top_left = page._mcp_state.mapTo(page._scroll.viewport(), page._mcp_state.rect().topLeft())
    assert visible.contains(top_left)


def test_failure_title_marks_dry_runs() -> None:
    from types import SimpleNamespace

    from smartaccess.desktop.shell.main_window import MainWindow

    live = SimpleNamespace(context=SimpleNamespace(mode="live"))
    dry = SimpleNamespace(context=SimpleNamespace(mode="shadow_dry_run"))
    assert MainWindow._failure_title(live) == "运行失败"
    assert MainWindow._failure_title(dry) == "空跑失败"
    assert MainWindow._failure_title(SimpleNamespace()) == "运行失败"
