"""在独立进程里验证 WebWindow 的原生行为（QtWebEngine 与其它 Qt 测试同进程不稳定）。

用法：python web_window_probe.py banner|quit；成功打印 OK 并以 0 退出。
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

from PyQt6.QtWidgets import QApplication

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop.shell_bridge import QtShellBridge
from smartaccess.desktop.web_window import WebWindow
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.runtime.orchestration.orchestrator import ConfirmRequest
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


def _confirm_case(app: QApplication, window: WebWindow) -> None:
    """确认请求来自运行线程时，原生弹窗必须经信号切回主线程触发。

    不打桩 _ask_confirmation（信号在构造时已绑定原方法），而是替换 QMessageBox，
    走真实的 信号 → _ask_confirmation → 假消息框 → broker.resolve 路径。
    """

    import smartaccess.desktop.web_window as module

    real_box = module.QMessageBox
    shown: list[str] = []

    class _FakeBox:
        Icon = real_box.Icon
        ButtonRole = real_box.ButtonRole

        def __init__(self, parent) -> None:
            self._buttons: dict[str, tuple] = {}

        def setIcon(self, *args) -> None: ...
        def setWindowTitle(self, *args) -> None: ...
        def setText(self, *args) -> None: ...
        def setDefaultButton(self, *args) -> None: ...
        def setEscapeButton(self, *args) -> None: ...
        def setWindowModality(self, *args) -> None: ...
        def setWindowFlag(self, *args) -> None: ...
        def show(self) -> None: ...
        def raise_(self) -> None: ...
        def activateWindow(self) -> None: ...

        def addButton(self, label, role):
            button = (label, role)
            self._buttons[label] = button
            return button

        def exec(self) -> int:
            shown.append("exec")
            return 0

        def clickedButton(self):
            return self._buttons["保持阻塞"]

    module.QMessageBox = _FakeBox  # noqa: SLF001
    broker = window._broker  # noqa: SLF001 - 探针直接访问
    results: list[bool] = []
    thread = threading.Thread(
        target=lambda: results.append(
            broker.handler(ConfirmRequest("run_c", "step_c", "请确认", None))
        )
    )
    thread.start()
    _pump(app, 1.0)
    thread.join(timeout=5)
    assert shown == ["exec"], shown
    assert results == [False], results


def _quit_force_case(app: QApplication, window: WebWindow) -> None:
    """强制退出不弹确认（自动更新安装后使用）。"""

    asked: list[str] = []

    class _FakeDialog:
        @staticmethod
        def confirm(parent, reasons) -> bool:
            asked.append("quit")
            return False

    import smartaccess.desktop.web_window as module

    module.NativeQuitDialog = _FakeDialog  # noqa: SLF001
    window._active_reasons = lambda: ["1 个正在运行或等待确认的会话"]  # noqa: SLF001
    window.close = lambda: None  # noqa: SLF001 - 探针不真正关窗口
    window.request_quit(force=True)
    _pump(app)
    assert asked == [], asked
    assert window._quitting is True  # noqa: SLF001


def _collecting_case(app: QApplication, window: WebWindow) -> None:
    """采集监听运行中时退出原因要包含采集。"""

    assert window._active_reasons() == []  # noqa: SLF001
    window.set_collecting_probe(lambda: True)
    assert "数据采集监听正在运行" in window._active_reasons()  # noqa: SLF001
    window.set_collecting_probe(None)
    assert "数据采集监听正在运行" not in window._active_reasons()  # noqa: SLF001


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
    elif case == "confirm":
        _confirm_case(app, window)
    elif case == "quit-force":
        _quit_force_case(app, window)
    elif case == "collecting":
        _collecting_case(app, window)
    else:
        print(f"unknown case: {case}", file=sys.stderr)
        return 2
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
