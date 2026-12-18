"""Qt 原生壳桥接测试（offscreen）。"""

from __future__ import annotations

import threading
import time

from PyQt6.QtWidgets import QApplication

from smartaccess.desktop.shell_bridge import QtShellBridge


def test_pick_path_runs_dialog_on_main_thread(monkeypatch) -> None:
    app = QApplication.instance() or QApplication(["pytest"])
    bridge = QtShellBridge()
    monkeypatch.setattr(
        "smartaccess.desktop.shell_bridge.QFileDialog.getExistingDirectory",
        lambda parent, title, directory: "C:/chosen",
    )
    result: dict = {}

    def _call() -> None:
        result["path"] = bridge.pick_path(kind="dir", title="选择", file_filter="")

    thread = threading.Thread(target=_call)
    thread.start()
    deadline = time.time() + 5
    while thread.is_alive() and time.time() < deadline:
        app.processEvents()
    thread.join(timeout=1)
    assert result["path"] == "C:/chosen"


def test_bridge_without_window_reports_no_tray() -> None:
    QApplication.instance() or QApplication(["pytest"])
    bridge = QtShellBridge()
    assert bridge.host == "qt"
    assert bridge.tray_available() is False
    assert bridge.hide_to_tray() is False


class _FakeWindow:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    def tray_available(self) -> bool:
        return True

    def request_hide_to_tray(self) -> None:
        self.calls.append(("hide", None))

    def request_activate(self) -> None:
        self.calls.append(("activate", None))

    def request_quit(self, force: bool = False) -> None:
        self.calls.append(("quit", force))


def test_window_actions_from_worker_thread_reach_main_thread() -> None:
    app = QApplication.instance() or QApplication(["pytest"])
    bridge = QtShellBridge()
    fake = _FakeWindow()
    bridge.set_window(fake)
    assert bridge.tray_available() is True

    def _call() -> None:
        assert bridge.hide_to_tray() is True
        bridge.activate_window()
        bridge.quit(True)

    thread = threading.Thread(target=_call)
    thread.start()
    deadline = time.time() + 5
    while (thread.is_alive() or len(fake.calls) < 3) and time.time() < deadline:
        app.processEvents()
    thread.join(timeout=1)
    assert fake.calls == [("hide", None), ("activate", None), ("quit", True)]
