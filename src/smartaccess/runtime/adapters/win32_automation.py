"""基于 Win32 API 的轻量 UI 自动化适配器。

平台无关的坐标解析与动作分发在 :class:`DesktopAutomationBase`；这里只保留
Win32 的窗口查找、SendInput 输入、窗口前置与截图钩子。
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

from .desktop_automation_base import DesktopAutomationBase
from .window_scanner import (
    WindowScanner,
    capture_error_reason as _capture_error_reason,
    capture_metadata as _capture_metadata,
    capture_screen_region as _capture_screen_region,
    capture_window as _capture_real_window,
    capture_windows as _capture_real_windows,
)

SW_RESTORE = 9
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SHIFT = 0x10
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008
INPUT_KEYBOARD = 1
GW_ENABLEDPOPUP = 6
MAPVK_VK_TO_VSC = 0


class _KeybdInput(ctypes.Structure):
    """Win32 KEYBDINPUT 结构。"""

    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong),
    ]


class _MouseInput(ctypes.Structure):
    """Win32 MOUSEINPUT 结构。"""

    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_ulonglong),
    ]


class _HardwareInput(ctypes.Structure):
    """Win32 HARDWAREINPUT 结构。"""

    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _InputUnion(ctypes.Union):
    """Win32 INPUT 联合体。"""

    _fields_ = [
        ("mi", _MouseInput),
        ("ki", _KeybdInput),
        ("hi", _HardwareInput),
    ]


class _Input(ctypes.Structure):
    """Win32 INPUT 结构。"""

    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]


class Win32AutomationProvider(DesktopAutomationBase):
    """面向 Windows 桌面软件的真实自动化提供者。"""

    def __init__(self) -> None:
        """初始化 Win32 自动化提供者。"""

        super().__init__()
        self._user32 = ctypes.windll.user32
        self._configure_api()
        self._scanner = WindowScanner()

    # ------------------------------------------------------------------ 钩子：窗口
    def _find_hwnd(self, title_contains: str | None) -> int | None:
        """查找目标窗口句柄。"""

        if not title_contains:
            windows = self._scanner.scan(include_disabled=True)
        elif self._active_match_mode() == "equals":
            windows = self._scanner.scan_equals(
                title_contains,
                include_disabled=True,
            )
        else:
            windows = self._scanner.scan_contains(
                title_contains,
                include_disabled=True,
            )
        return windows[0].hwnd if windows else None

    def _window_alive(self, hwnd: int | None) -> bool:
        """返回缓存的主窗口句柄是否仍可用。

        Args:
            hwnd: 缓存窗口句柄。

        Returns:
            句柄有效且窗口可见时返回 True。
        """

        if not hwnd:
            return False
        if not self._user32.IsWindow(hwnd):
            return False
        return bool(self._user32.IsWindowVisible(hwnd))

    def _focus_interaction_window(self) -> int | None:
        """前置当前交互窗口，弹窗存在时优先前置弹窗。

        Returns:
            当前用于接收输入的窗口句柄。
        """

        if self._hwnd is None:
            return None
        self._restore_window(self._hwnd)
        target_hwnd = self._active_popup_hwnd(self._hwnd) or self._hwnd
        self._user32.SetForegroundWindow(target_hwnd)
        time.sleep(0.1)
        return target_hwnd

    @staticmethod
    def _restore_and_focus_window(hwnd: int) -> None:
        """还原并前置指定窗口。

        Args:
            hwnd: 目标窗口句柄。
        """

        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.05)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.1)

    def _restore_window(self, hwnd: int) -> None:
        """还原最小化的窗口。

        Args:
            hwnd: 目标窗口句柄。
        """

        if self._user32.IsIconic(hwnd):
            self._user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.05)

    def _active_popup_hwnd(self, hwnd: int) -> int | None:
        """返回目标窗口当前可用弹窗句柄。

        Args:
            hwnd: 主窗口句柄。

        Returns:
            可见且可用的弹窗句柄；不存在时返回 None。
        """

        popup_hwnd = self._user32.GetWindow(hwnd, GW_ENABLEDPOPUP)
        if not popup_hwnd or popup_hwnd == hwnd:
            return None
        if not self._user32.IsWindowVisible(popup_hwnd):
            return None
        if not self._user32.IsWindowEnabled(popup_hwnd):
            return None
        return int(popup_hwnd)

    def _window_size(self) -> tuple[int, int]:
        """返回当前目标窗口尺寸。"""

        if not self._hwnd:
            return 0, 0
        rect = wintypes.RECT()
        if not self._user32.GetWindowRect(self._hwnd, ctypes.byref(rect)):
            return 0, 0
        return max(0, rect.right - rect.left), max(0, rect.bottom - rect.top)

    def _window_origin(self) -> tuple[int, int]:
        """返回当前目标窗口左上角坐标。"""

        if not self._hwnd:
            return 0, 0
        rect = wintypes.RECT()
        if not self._user32.GetWindowRect(self._hwnd, ctypes.byref(rect)):
            return 0, 0
        return rect.left, rect.top

    # ------------------------------------------------------------------ 钩子：截图
    def _capture_real_window(self, hwnd: int) -> bytes | None:
        """截取单个窗口（含其可见弹窗）。"""

        return _capture_real_window(hwnd)

    def _capture_real_windows(self, hwnds: list[int]) -> bytes | None:
        """截取多个窗口的联合区域。"""

        return _capture_real_windows(hwnds)

    def _capture_screen_region(self, x: int, y: int, width: int, height: int) -> bytes | None:
        """截取屏幕矩形。"""

        return _capture_screen_region(x, y, width, height)

    def last_capture_metadata(self) -> dict[str, int]:
        """返回 Win32 扫描器记录的最近一次截图元数据。"""

        return _capture_metadata()

    def last_capture_error(self) -> str:
        """返回 Win32 扫描器记录的最近一次截图失败原因。"""

        return _capture_error_reason()

    # ------------------------------------------------------------------ 钩子：输入
    def _click_at(self, screen_x: int, screen_y: int, count: int) -> None:
        """移动光标到屏幕坐标并点击指定次数。"""

        self._user32.SetCursorPos(int(screen_x), int(screen_y))
        self._click_current_position(count)

    def _click_current_position(self, count: int) -> None:
        """在当前鼠标位置点击指定次数。

        Args:
            count: 点击次数。
        """

        for _ in range(max(1, count)):
            self._user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, None)
            self._user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, None)
            time.sleep(0.05)

    def _type_text(self, text: str) -> None:
        """通过 SendInput 输入 Unicode 文本。"""

        if not text:
            return
        inputs = (_Input * (len(text) * 2))()
        for index, char in enumerate(text):
            codepoint = ord(char)
            inputs[index * 2].type = INPUT_KEYBOARD
            inputs[index * 2].ki.wScan = codepoint
            inputs[index * 2].ki.dwFlags = KEYEVENTF_UNICODE
            inputs[index * 2 + 1].type = INPUT_KEYBOARD
            inputs[index * 2 + 1].ki.wScan = codepoint
            inputs[index * 2 + 1].ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
        self._user32.SendInput(len(text) * 2, inputs, ctypes.sizeof(_Input))

    def _hotkey(self, value: str) -> None:
        """通过扫描码发送热键。"""

        keys = [
            part.strip().lower()
            for part in value.replace("+", ",").split(",")
            if part.strip()
        ]
        vk_map = {
            "ctrl": VK_CONTROL,
            "control": VK_CONTROL,
            "alt": VK_MENU,
            "shift": VK_SHIFT,
            "enter": 0x0D,
            "tab": 0x09,
            "esc": 0x1B,
        }
        codes = [
            vk_map.get(key, ord(key.upper()[0]) if len(key) == 1 else 0)
            for key in keys
        ]
        codes = [code for code in codes if code]
        events: list[_Input] = []
        for code in codes:
            events.append(self._keyboard_input(code))
        for code in reversed(codes):
            events.append(self._keyboard_input(code, key_up=True))
        self._send_input_events(events)

    def _keyboard_input(self, vk_code: int, *, key_up: bool = False) -> _Input:
        """构造接近真实键盘的扫描码按键事件。

        Args:
            vk_code: Windows 虚拟键码。
            key_up: 是否构造抬键事件。

        Returns:
            可传入 SendInput 的键盘输入事件。
        """

        event = _Input()
        event.type = INPUT_KEYBOARD
        event.ki.wScan = int(self._user32.MapVirtualKeyW(vk_code, MAPVK_VK_TO_VSC))
        event.ki.dwFlags = KEYEVENTF_SCANCODE
        if key_up:
            event.ki.dwFlags |= KEYEVENTF_KEYUP
        return event

    def _send_input_events(self, events: list[_Input]) -> None:
        """批量发送 Win32 输入事件。

        Args:
            events: 待发送的输入事件列表。
        """

        if not events:
            return
        payload_type = _Input * len(events)
        payload = payload_type(*events)
        sent = self._user32.SendInput(len(events), payload, ctypes.sizeof(_Input))
        if sent != len(events):
            raise RuntimeError(f"键盘输入注入不完整: {sent}/{len(events)}")

    # ------------------------------------------------------------------ Win32 API 配置
    def _configure_api(self) -> None:
        """配置 Win32 输入 API。"""

        self._user32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
        self._user32.SetCursorPos.restype = wintypes.BOOL
        self._user32.mouse_event.argtypes = (
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
        )
        self._user32.keybd_event.argtypes = (
            wintypes.BYTE,
            wintypes.BYTE,
            wintypes.DWORD,
            ctypes.c_void_p,
        )
        self._user32.SendInput.argtypes = (
            wintypes.UINT,
            ctypes.POINTER(_Input),
            ctypes.c_int,
        )
        self._user32.SendInput.restype = wintypes.UINT
        self._user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
        self._user32.MapVirtualKeyW.restype = wintypes.UINT
        self._user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
        self._user32.GetWindow.restype = wintypes.HWND
        self._user32.IsWindow.argtypes = (wintypes.HWND,)
        self._user32.IsWindow.restype = wintypes.BOOL
