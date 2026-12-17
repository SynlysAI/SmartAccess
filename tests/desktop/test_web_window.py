"""WebWindow 原生行为测试（offscreen）。

QtWebEngine 在同一进程里反复创建/销毁页面不稳定，整个模块共用一个窗口。
"""

from __future__ import annotations

import time

import pytest
from PyQt6.QtWidgets import QApplication

pytest.importorskip("PyQt6.QtWebEngineWidgets")

from smartaccess.bootstrap import build_runtime_facade  # noqa: E402
from smartaccess.desktop.shell_bridge import QtShellBridge  # noqa: E402
from smartaccess.desktop.web_window import WebWindow  # noqa: E402
from smartaccess.runtime.confirmation import ConfirmationBroker  # noqa: E402
from smartaccess.shared.config.settings import AppSettings  # noqa: E402
from smartaccess.shared.events.runtime import RuntimeEventName  # noqa: E402


def _pump(app: QApplication, seconds: float = 0.2) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture(scope="module")
def app() -> QApplication:
    return QApplication.instance() or QApplication(["pytest"])


@pytest.fixture(scope="module")
def window(app: QApplication, tmp_path_factory: pytest.TempPathFactory) -> WebWindow:
    root = tmp_path_factory.mktemp("web-window")
    settings = AppSettings(workspace_dir=root)
    facade = build_runtime_facade(settings)
    window = WebWindow(
        settings, facade, ConfirmationBroker(), QtShellBridge(), "about:blank"
    )
    window.show()
    _pump(app)
    yield window
    window.shutdown()


def test_banner_follows_run_events(app: QApplication, window: WebWindow) -> None:
    bus = window._facade._event_bus  # noqa: SLF001 - 测试直接发布事件
    bus.emit(RuntimeEventName.RUN_STARTED, session_id="run_a", workflow_id="wf")
    _pump(app)
    assert window.run_banner.session_ids() == {"run_a"}
    bus.emit(RuntimeEventName.RUN_BLOCKED, session_id="run_a", step_id="s1", reason="请确认")
    _pump(app)
    assert window.run_banner.is_blocked()
    bus.emit(RuntimeEventName.RUN_COMPLETED, session_id="run_a")
    _pump(app)
    assert window.run_banner.session_ids() == set()


def test_quit_confirmation_asks_when_sessions_active(
    app: QApplication, window: WebWindow, monkeypatch
) -> None:
    asked: list[str] = []

    class _FakeBox:
        @staticmethod
        def confirm(parent, reasons) -> bool:
            asked.append("quit")
            return False

    monkeypatch.setattr("smartaccess.desktop.web_window.NativeQuitDialog", _FakeBox)
    monkeypatch.setattr(
        WebWindow, "_active_reasons", lambda self: ["1 个正在运行或等待确认的会话"]
    )
    window.request_quit()
    _pump(app)
    assert asked == ["quit"]
