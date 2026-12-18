"""在独立进程里验证 WebWindow 的原生行为（QtWebEngine 与其它 Qt 测试同进程不稳定）。

用法：python web_window_probe.py banner|quit|quit-force|confirm|confirm-dismiss|collecting；
成功打印 OK 并以 0 退出。
"""

from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop import native_dialogs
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
    assert window.run_banner.property("blocked") is True
    bus.emit(RuntimeEventName.RUN_COMPLETED, session_id="run_a")
    _pump(app)
    assert window.run_banner.session_ids() == set()


def _quit_case(app: QApplication, window: WebWindow) -> None:
    asked: list[list[str]] = []
    real = native_dialogs.confirm_quit
    native_dialogs.confirm_quit = lambda parent, reasons: (asked.append(reasons), False)[1]  # type: ignore[assignment]
    try:
        window._active_reasons = lambda: ["1 个正在运行或等待确认的会话"]  # noqa: SLF001
        window.request_quit()
        _pump(app)
    finally:
        native_dialogs.confirm_quit = real  # type: ignore[assignment]
    assert asked == [["1 个正在运行或等待确认的会话"]], asked


def _quit_force_case(app: QApplication, window: WebWindow) -> None:
    """强制退出不弹确认（自动更新安装后使用）。"""

    asked: list[list[str]] = []
    real = native_dialogs.confirm_quit
    native_dialogs.confirm_quit = lambda parent, reasons: (asked.append(reasons), False)[1]  # type: ignore[assignment]
    try:
        window._active_reasons = lambda: ["1 个正在运行或等待确认的会话"]  # noqa: SLF001
        window.close = lambda: None  # noqa: SLF001 - 探针不真正关窗口
        window.request_quit(force=True)
        _pump(app)
    finally:
        native_dialogs.confirm_quit = real  # type: ignore[assignment]
    assert asked == [], asked
    assert window._quitting is True  # noqa: SLF001


def _confirm_case(app: QApplication, window: WebWindow, *, web_responds_first: bool) -> None:
    """确认请求来自运行线程时，原生弹窗必须经信号切回主线程触发。

    走真实的 信号 → _ask_confirmation → TokenDialog 显示 → broker.resolve 路径；
    用定时器代替用户点击。web_responds_first 为 True 时模拟网页先回应（台账 M15）：
    原生框应被关闭，且 broker 不再收到原生框的重复回应。
    """
    real_token = native_dialogs.TokenDialog
    shown: list[native_dialogs.TokenDialog] = []

    class _TrackedDialog(real_token):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            shown.append(self)

    native_dialogs.TokenDialog = _TrackedDialog  # type: ignore[assignment]
    broker = window._broker  # noqa: SLF001 - 探针直接访问
    results: list[bool] = []
    resolves: list[tuple[str, str, bool]] = []
    real_resolve = broker.resolve

    def _spy_resolve(session_id: str, step_id: str, confirmed: bool) -> bool:
        resolves.append((session_id, step_id, confirmed))
        return real_resolve(session_id, step_id, confirmed)

    broker.resolve = _spy_resolve  # type: ignore[method-assign]
    try:
        thread = threading.Thread(
            target=lambda: results.append(
                broker.handler(ConfirmRequest("run_c", "step_c", "请确认", None))
            )
        )
        thread.start()
        _pump(app, 0.6)
        assert len(shown) == 1, shown

        def _answer() -> None:
            dialog = shown[0]
            if web_responds_first:
                # 网页点了「确认继续」：经 broker 记下结果并广播 resolved
                assert broker.resolve("run_c", "step_c", True) is True
                _pump(app, 0.3)
                assert dialog.isVisible() is False, "网页已回应，原生框应被关闭"
            else:
                # 用户在原生框点「保持阻塞」
                dialog._choose(0)  # noqa: SLF001 - 探针模拟按钮点击
                _pump(app, 0.3)

        QTimer.singleShot(100, _answer)
        _pump(app, 1.5)
        thread.join(timeout=5)
    finally:
        native_dialogs.TokenDialog = real_token  # type: ignore[assignment]
        broker.resolve = real_resolve  # type: ignore[method-assign]

    if web_responds_first:
        # 只有网页那一次 resolve；原生框被关闭时不得重复提交
        assert resolves == [("run_c", "step_c", True)], resolves
        assert results == [True], results
    else:
        assert resolves == [("run_c", "step_c", False)], resolves
        assert results == [False], results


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
    elif case == "quit-force":
        _quit_force_case(app, window)
    elif case == "confirm":
        _confirm_case(app, window, web_responds_first=False)
    elif case == "confirm-dismiss":
        _confirm_case(app, window, web_responds_first=True)
    elif case == "collecting":
        _collecting_case(app, window)
    else:
        print(f"unknown case: {case}", file=sys.stderr)
        return 2
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
