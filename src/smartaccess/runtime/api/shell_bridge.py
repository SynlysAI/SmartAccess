"""原生壳能力桥接协议与浏览器实现。"""

from __future__ import annotations

from typing import Protocol


class ShellUnavailable(RuntimeError):
    """当前运行环境不提供该原生能力。"""


class ShellBridge(Protocol):
    """网页调用原生壳能力的协议。"""

    host: str

    def tray_available(self) -> bool: ...

    def hide_to_tray(self) -> bool: ...

    def activate_window(self) -> None: ...

    def pick_path(self, *, kind: str, title: str, file_filter: str) -> str | None: ...

    def open_path(self, path: str) -> bool: ...

    def quit(self, force: bool) -> None: ...


class BrowserShellBridge:
    """浏览器开发模式：不提供原生能力。"""

    host = "browser"

    def tray_available(self) -> bool:
        return False

    def hide_to_tray(self) -> bool:
        return False

    def activate_window(self) -> None:
        return None

    def pick_path(self, *, kind: str, title: str, file_filter: str) -> str | None:
        raise ShellUnavailable("浏览器模式不支持系统文件对话框，请手动填写路径")

    def open_path(self, path: str) -> bool:
        import webbrowser

        return webbrowser.open(path)

    def quit(self, force: bool) -> None:
        return None
