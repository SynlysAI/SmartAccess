"""PyQt 实现的原生壳桥接。"""

from __future__ import annotations

import os
import subprocess
import sys
import threading

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication, QFileDialog

from smartaccess.shared.logging import get_logger


class QtShellBridge(QObject):
    """把网页发起的原生请求转交 Qt 主线程执行。"""

    pick_requested = pyqtSignal(object)

    host = "qt"

    def __init__(self) -> None:
        """初始化桥接；窗口通过 set_window 注入。"""

        super().__init__()
        self._window = None
        self._logger = get_logger()
        self.pick_requested.connect(self._run_pick)

    def set_window(self, window) -> None:
        """注入主窗口。

        Args:
            window: WebWindow 实例。
        """

        self._window = window

    def tray_available(self) -> bool:
        """托盘是否可用。"""

        return bool(self._window is not None and self._window.tray_available())

    def hide_to_tray(self) -> bool:
        """隐藏到托盘；托盘不可用时返回 False。"""

        if self._window is None or not self.tray_available():
            return False
        self._window.request_hide_to_tray()
        return True

    def activate_window(self) -> None:
        """把主窗口还原并前置。"""

        if self._window is not None:
            self._window.request_activate()

    def pick_path(self, *, kind: str, title: str, file_filter: str) -> str | None:
        """弹出系统文件/目录对话框（阻塞调用线程直到用户选择）。

        Args:
            kind: file 或 dir。
            title: 对话框标题。
            file_filter: 文件过滤串（仅 file 有效）。

        Returns:
            选中的路径；取消返回 None。
        """

        request = {
            "kind": kind,
            "title": title,
            "filter": file_filter,
            "done": threading.Event(),
        }
        self.pick_requested.emit(request)
        request["done"].wait()
        return request.get("path")

    def open_path(self, path: str) -> bool:
        """用系统默认程序打开路径。"""

        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606 - 用户主动打开本地路径
            else:
                subprocess.Popen(["xdg-open", path])  # noqa: S603, S607
            return True
        except OSError as exc:
            self._logger.warning("打开路径失败: %s (%s)", path, exc)
            return False

    def quit(self, force: bool) -> None:
        """请求退出应用。"""

        if self._window is not None:
            self._window.request_quit()
        else:
            QApplication.quit()

    def _run_pick(self, request: dict) -> None:
        """主线程槽：弹出对话框并回填结果。"""

        parent = self._window
        if request["kind"] == "dir":
            path = QFileDialog.getExistingDirectory(parent, request["title"], "")
        else:
            path, _ = QFileDialog.getOpenFileName(
                parent, request["title"], "", request["filter"]
            )
        request["path"] = path or None
        request["done"].set()
