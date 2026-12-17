"""在独立进程里验证 WebWindow 的原生行为（QtWebEngine 与其它 Qt 测试同进程不稳定）。

用法：python web_window_probe.py banner|quit；成功打印 OK 并以 0 退出。
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop.shell_bridge import QtShellBridge
from smartaccess.desktop.web_window import WebWindow
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.events.runtime import RuntimeEventName


def _pump(app: QApplication, seconds: float = 0.3) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def _banner_case(app: QApplication, window: WebWindow) -> None:
    bus = window._facade._event_bus  # noqa: SLF001 - 探针直接发布事件
    bus.emit(RuntimeEventName.RUN_STARTED, session_id="run_a", workflow_id="wf")
    _pump(app)
    assert window.run_banner.session_ids() == {"run_a"}
    bus.emit(RuntimeEventName.RUN_BLOCKED, session_id="run_a", step_id="s1", reason="请确认")
    _pump(app)
    assert window.run_banner.is_blocked()
    bus.emit(RuntimeEventName.RUN_COMPLETED, session_id="run_a")
    _pump(app)
    assert window.run_banner.session_ids() == set()


def _quit_case(app: QApplication, window: WebWindow) -> None:
    asked: list[str] = []

    class _FakeDialog:
        @staticmethod
        def confirm(parent, reasons) -> bool:
            asked.append("quit")
            return False

    import smartaccess.desktop.web_window as module

    module.NativeQuitDialog = _FakeDialog  # noqa: SLF001 - 探针替换退出对话框
    window._active_reasons = lambda: ["1 个正在运行或等待确认的会话"]  # noqa: SLF001
    window.request_quit()
    _pump(app)
    assert asked == ["quit"]


def main(argv: list[str]) -> int:
    case = argv[1] if len(argv) > 1 else ""
    app = QApplication(["pytest"])
    root = Path(tempfile.mkdtemp())
    settings = AppSettings(workspace_dir=root)
    facade = build_runtime_facade(settings)
    window = WebWindow(
        settings, facade, ConfirmationBroker(), QtShellBridge(), "about:blank"
    )
    window.show()
    _pump(app)
    if case == "banner":
        _banner_case(app, window)
    elif case == "quit":
        _quit_case(app, window)
    else:
        print(f"unknown case: {case}", file=sys.stderr)
        return 2
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
