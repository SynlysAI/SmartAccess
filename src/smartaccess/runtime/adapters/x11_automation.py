"""基于 X11 的桌面自动化适配器：python-xlib 负责窗口，Pillow 负责截图，xdotool 负责输入。

与 Win32 适配器共用 :class:`DesktopAutomationBase` 的坐标解析与动作分发；
这里的 ``hwnd`` 即 X11 window id。
"""

from __future__ import annotations

import shutil
import subprocess
import time
from typing import Callable, Sequence

from .desktop_automation_base import DesktopAutomationBase
from .x11_window_scanner import X11WindowScanner

XDOTOOL_TIMEOUT_SECONDS = 10.0
TYPE_DELAY_MS = 20
CLICK_DELAY_MS = 80

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]

_KEYSYMS = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "shift": "shift",
    "super": "super",
    "win": "super",
    "meta": "super",
    "enter": "Return",
    "return": "Return",
    "tab": "Tab",
    "esc": "Escape",
    "escape": "Escape",
    "space": "space",
    "backspace": "BackSpace",
    "delete": "Delete",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "Prior",
    "pagedown": "Next",
}


def default_runner(argv: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    """执行 xdotool 子进程。"""

    return subprocess.run(  # noqa: S603 - 固定程序名，参数列表不经 shell
        ["xdotool", *argv],
        capture_output=True,
        text=True,
        timeout=XDOTOOL_TIMEOUT_SECONDS,
        check=False,
    )


def hotkey_to_keysyms(value: str) -> list[str]:
    """把 ``ctrl+shift+t`` 形式的热键拆成 xdotool keysym 列表。

    Raises:
        ValueError: 含无法识别的按键。
    """

    keys = [part.strip().lower() for part in value.replace("+", ",").split(",") if part.strip()]
    keysyms: list[str] = []
    for key in keys:
        if key in _KEYSYMS:
            keysyms.append(_KEYSYMS[key])
        elif len(key) == 1:
            keysyms.append(key)
        elif len(key) == 2 and key[0] == "f" and key[1].isdigit():
            keysyms.append(key.upper())
        else:
            raise ValueError(f"不支持的热键: {key}")
    if not keysyms:
        raise ValueError("热键为空")
    return keysyms


class X11AutomationProvider(DesktopAutomationBase):
    """面向 Linux/X11 桌面软件的真实自动化提供者。"""

    backend = "x11"

    def __init__(
        self,
        display_name: str | None = None,
        *,
        scanner: X11WindowScanner | None = None,
        runner: Runner | None = None,
        xdotool: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """连接 X 显示并探测 xdotool。

        Args:
            display_name: DISPLAY 名称；为空时取环境变量。
            scanner: 已构造的扫描器（测试注入）。
            runner: xdotool 执行回调（测试注入）。
            xdotool: xdotool 路径；传 ``""`` 表示未安装；为空时用 ``which`` 探测。
            sleep: 可注入的等待（测试注入）。

        Raises:
            RuntimeError: 无法连接 X 显示。
        """

        super().__init__()
        self._scanner = scanner or X11WindowScanner(display_name)
        self._run: Runner = runner or default_runner
        self._sleep = sleep
        if xdotool is None:
            self._xdotool: str | None = shutil.which("xdotool")
        else:
            self._xdotool = xdotool or None

    @property
    def input_available(self) -> bool:
        """返回 xdotool 是否可用（缺失时扫描 / 截图仍可用，真实输入不可用）。"""

        return bool(self._xdotool)

    @property
    def display_name(self) -> str | None:
        """返回当前 X 显示名称。"""

        return self._scanner.display_name

    # ------------------------------------------------------------------ 钩子：窗口
    def _find_hwnd(self, title_contains: str | None) -> int | None:
        """按标题查找目标窗口。"""

        if not title_contains:
            windows = self._scanner.scan()
        elif self._active_match_mode() == "equals":
            windows = self._scanner.scan_equals(title_contains)
        else:
            windows = self._scanner.scan_contains(title_contains)
        return windows[0].hwnd if windows else None

    def _window_alive(self, hwnd: int | None) -> bool:
        """缓存窗口仍存在且可见时返回 True。"""

        if not hwnd:
            return False
        return self._scanner.window_exists(hwnd) and self._scanner.is_viewable(hwnd)

    def _focus_interaction_window(self) -> int | None:
        """激活当前主窗口以接收键盘输入。"""

        if self._hwnd is None:
            return None
        self._scanner.activate(self._hwnd)
        return self._hwnd

    def _restore_and_focus_window(self, hwnd: int) -> None:
        """还原并前置指定窗口。"""

        self._scanner.activate(hwnd)

    def _window_size(self) -> tuple[int, int]:
        """返回当前目标窗口客户区尺寸。"""

        rect = self._scanner.geometry(self._hwnd) if self._hwnd else None
        return (rect[2], rect[3]) if rect else (0, 0)

    def _window_origin(self) -> tuple[int, int]:
        """返回当前目标窗口客户区左上角屏幕坐标。"""

        rect = self._scanner.geometry(self._hwnd) if self._hwnd else None
        return (rect[0], rect[1]) if rect else (0, 0)

    # ------------------------------------------------------------------ 钩子：截图
    def _capture_real_window(self, hwnd: int) -> bytes | None:
        """截取单个窗口。"""

        return self._scanner.capture_window(hwnd)

    def _capture_real_windows(self, hwnds: list[int]) -> bytes | None:
        """截取多个窗口的联合区域。"""

        return self._scanner.capture_windows(hwnds)

    def _capture_screen_region(self, x: int, y: int, width: int, height: int) -> bytes | None:
        """截取屏幕矩形。"""

        return self._scanner.capture_screen_region(x, y, width, height)

    def last_capture_metadata(self) -> dict[str, int]:
        """返回最近一次截图的画布元数据。"""

        return self._scanner.last_capture_metadata()

    def last_capture_error(self) -> str:
        """返回最近一次截图失败原因。"""

        return self._scanner.last_capture_error()

    # ------------------------------------------------------------------ 钩子：输入
    def _click_at(self, screen_x: int, screen_y: int, count: int) -> None:
        """移动光标到屏幕坐标并点击指定次数。"""

        self._xdotool_cmd(
            "mousemove",
            "--sync",
            str(int(screen_x)),
            str(int(screen_y)),
            "click",
            "--repeat",
            str(max(1, count)),
            "--delay",
            str(CLICK_DELAY_MS),
            "1",
        )

    def _type_text(self, text: str) -> None:
        """通过 xdotool 输入文本（支持中文等 Unicode）。"""

        if not text:
            return
        self._xdotool_cmd("type", "--delay", str(TYPE_DELAY_MS), "--clearmodifiers", "--", text)

    def _hotkey(self, value: str) -> None:
        """通过 xdotool 发送热键。"""

        keysyms = hotkey_to_keysyms(value)
        self._xdotool_cmd("key", "--clearmodifiers", *keysyms)

    # ------------------------------------------------------------------ 内部
    def _xdotool_cmd(self, *argv: str) -> None:
        """执行 xdotool；未安装或执行失败时抛出可读错误。"""

        if not self._xdotool:
            raise RuntimeError("xdotool 未安装：Linux 真实输入不可用（扫描 / 截图不受影响）")
        result = self._run(argv)
        if result.returncode != 0:
            detail = (result.stderr or "").strip() or f"exit {result.returncode}"
            raise RuntimeError(f"xdotool {' '.join(argv)} 失败: {detail}")
