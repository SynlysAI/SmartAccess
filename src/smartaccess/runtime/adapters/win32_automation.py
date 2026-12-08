"""基于 Win32 API 的轻量 UI 自动化适配器。"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from typing import Any

from smartaccess.runtime.application.ports import (
    ActionOutcome,
    ClickCancelled,
    ClickFeedback,
    ClickTarget,
    WindowInfo,
)
from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi
from smartaccess.shared.contracts.anchors import (
    AnchorDefinition, AnchorView, AnchorsContract, RecordedWindowLayout,
)

from .window_scanner import (
    WindowScanner,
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


class Win32AutomationProvider:
    """面向 Windows 桌面软件的真实自动化提供者。"""

    def __init__(self) -> None:
        """初始化 Win32 自动化提供者。"""

        self._user32 = ctypes.windll.user32
        self._configure_api()
        self._scanner = WindowScanner()
        self._profile: AnchorsContract | None = None
        self._view: AnchorView | None = None
        self._hwnd: int | None = None

    def configure_profile(self, profile: AnchorsContract | None) -> None:
        """配置当前锚点配置。

        Args:
            profile: 当前锚点配置。
        """

        self._profile = profile
        self._view = None
        title = profile.window_signature.title_contains if profile else None
        self._hwnd = self._find_hwnd(title)

    def configure_view(self, view: AnchorView | None) -> None:
        """配置当前动作使用的视图锚点集合。

        多视图在运行时只用于选择锚点集合，目标窗口始终保持为
        configure_profile 定位到的主窗口。主窗口关联的模态弹窗会由
        截图层合并进同一画布。
        """

        self._view = view

    def window_present(self, title_contains: str | None) -> bool:
        """判断目标窗口是否存在。"""

        if self._window_alive(self._hwnd):
            return True
        self._hwnd = self._find_hwnd(title_contains)
        return self._hwnd is not None

    def discover_windows(self) -> list[WindowInfo]:
        """扫描当前桌面窗口。"""

        return [
            WindowInfo(
                title=window.title,
                width=window.width,
                height=window.height,
                matched=True,
                hwnd=window.hwnd,
            )
            for window in self._scanner.scan()
        ]

    @staticmethod
    def capture_window(hwnd: int) -> bytes | None:
        """按句柄截取窗口图像。"""

        Win32AutomationProvider._restore_and_focus_window(hwnd)
        return _capture_real_window(hwnd)

    @staticmethod
    def capture_windows(hwnds: list[int]) -> bytes | None:
        """按多个窗口的屏幕联合区域截图。

        Args:
            hwnds: 窗口句柄列表。

        Returns:
            PNG 截图字节；失败时返回 None。
        """

        for hwnd in hwnds:
            Win32AutomationProvider._restore_and_focus_window(hwnd)
        return _capture_real_windows(hwnds)

    def locate_anchor(self, anchor_id: str) -> bool:
        """判断锚点是否存在于当前配置。"""

        return self._anchor(anchor_id) is not None

    def run_action(
        self,
        action: str,
        target: str | None,
        value: Any | None,
        *,
        click_feedback: ClickFeedback | None = None,
        recorded_layout: RecordedWindowLayout | None = None,
    ) -> ActionOutcome:
        """执行一个自动化动作。

        Args:
            action: 动作名称。
            target: 目标锚点 ID。
            value: 动作参数。

        Returns:
            动作执行结果。
        """

        anchor = self._anchor(target) if target else None
        if target and anchor is None:
            return ActionOutcome(ok=False, detail=f"未找到锚点: {target}")
        if self._hwnd and (recorded_layout is not None or not self._uses_screen_canvas()):
            self._focus_interaction_window()
        try:
            if (click_feedback is not None or recorded_layout is not None) and anchor is not None and action in {
                "click", "double_click",
            }:
                count = 2 if action == "double_click" else 1
                self._click_anchor_times(
                    anchor, count=count, feedback=click_feedback, recorded_layout=recorded_layout,
                )
            else:
                self._dispatch_action(action, anchor, value)
        except ClickCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - 自动化错误需返回给运行层
            return ActionOutcome(ok=False, detail=str(exc))
        return ActionOutcome(ok=True, detail=f"{action} {target or ''}".strip())

    def run_action_with_click_feedback(
        self, action: str, target: str | None, value: Any | None, feedback: ClickFeedback
    ) -> ActionOutcome:
        """执行动作，并在发送点击前展示实际目标。"""

        return self.run_action(action, target, value, click_feedback=feedback)

    def run_recorded_click(
        self, action: str, anchor_id: str, layout: RecordedWindowLayout, feedback: ClickFeedback | None,
    ) -> ActionOutcome:
        return self.run_action(action, anchor_id, None, click_feedback=feedback, recorded_layout=layout)

    def screenshot(self, label: str) -> bytes:
        """截取当前目标窗口图像。"""

        screen_capture = self._screen_canvas_screenshot()
        if screen_capture is not None:
            return screen_capture
        if self._hwnd is None:
            return b""
        self._focus_interaction_window()
        return _capture_real_window(self._hwnd) or b""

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

    def _anchor(self, anchor_id: str | None) -> AnchorDefinition | None:
        """按 ID 查找锚点。"""

        if not anchor_id or self._profile is None:
            return None
        anchors = self._view.anchors if self._view is not None else self._profile.anchors
        return next((anchor for anchor in anchors if anchor.id == anchor_id), None)

    def _dispatch_action(
        self,
        action: str,
        anchor: AnchorDefinition | None,
        value: Any | None,
    ) -> None:
        """分发具体动作。"""

        if action == "click" and anchor is not None:
            self._click_anchor(anchor)
        elif action == "double_click" and anchor is not None:
            self._double_click_anchor(anchor)
        elif action == "type":
            self._type_text(str(value or ""))
        elif action == "hotkey":
            self._hotkey(str(value or ""))
        elif action == "press_enter":
            self._hotkey("enter")
        elif action == "wait":
            self._wait(value)
        else:
            raise RuntimeError(f"不支持的动作: {action}")

    def _click_anchor(self, anchor: AnchorDefinition) -> None:
        """点击锚点中心位置。"""

        self._click_anchor_times(anchor, count=1)

    def _double_click_anchor(self, anchor: AnchorDefinition) -> None:
        """双击锚点中心位置。"""

        self._click_anchor_times(anchor, count=2)

    def _click_anchor_times(
        self, anchor: AnchorDefinition, *, count: int, feedback: ClickFeedback | None = None,
        recorded_layout: RecordedWindowLayout | None = None,
    ) -> None:
        """按指定次数点击锚点中心位置。

        Args:
            anchor: 待点击的锚点定义。
            count: 点击次数。
        """

        if recorded_layout is not None:
            self._require_recorded_layout(recorded_layout)
        target = self._click_target(anchor)
        if feedback is not None:
            feedback(target)
            if recorded_layout is not None:
                self._require_recorded_layout(recorded_layout)
            if self._click_target(anchor) != target:
                raise RuntimeError("预览期间目标位置已改变，请检查窗口后重试")
        if recorded_layout is not None:
            if WindowScanner.foreground_handle() != self._hwnd or not WindowScanner.owns_point(
                self._hwnd, target.x, target.y,
            ):
                raise RuntimeError("目标未处于前台或录制落点不可见，本步未点击")
        moved = self._user32.SetCursorPos(target.x, target.y)
        if recorded_layout is not None and not moved:
            raise RuntimeError("无法把鼠标移到录制落点，本步未点击")
        self._click_current_position(count)

    def _require_recorded_layout(self, expected: RecordedWindowLayout) -> None:
        actual = (
            WindowScanner.window_layout(self._hwnd, fixed_origin=expected.origin is not None)
            if self._hwnd else None
        )
        if actual != expected:
            raise RuntimeError("窗口尺寸、缩放或画布位置与录制时不同，恢复后重试；本步未点击")

    def _click_target(self, anchor: AnchorDefinition) -> ClickTarget:
        """使用与真实鼠标动作一致的窗口和缩放坐标定位。"""

        if self._uses_screen_canvas():
            roi = anchor.action_region.pixel
            left, top = self._screen_canvas_origin()
            return ClickTarget(
                int(left + roi.x + roi.width / 2),
                int(top + roi.y + roi.height / 2),
                (left + roi.x, top + roi.y, roi.width, roi.height),
            )
        width, height = self._capture_reference_size()
        roi = resolve_anchor_roi(
            anchor,
            self._active_signature(),
            current_width=width,
            current_height=height,
        )
        if roi is None:
            raise RuntimeError(f"锚点缺少 ROI 坐标: {anchor.id}")
        left, top = self._window_origin()
        rel_x = roi.x + roi.width / 2
        rel_y = roi.y + roi.height / 2
        if width:
            rel_x = min(max(rel_x, 0), max(width - 1, 0))
        if height:
            rel_y = min(max(rel_y, 0), max(height - 1, 0))
        offset_x, offset_y = self._capture_origin_offset()
        return ClickTarget(
            int(left + rel_x - offset_x),
            int(top + rel_y - offset_y),
            (left + roi.x - offset_x, top + roi.y - offset_y, roi.width, roi.height),
        )

    def _click_current_position(self, count: int) -> None:
        """在当前鼠标位置点击指定次数。

        Args:
            count: 点击次数。
        """

        for _ in range(max(1, count)):
            self._user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, None)
            self._user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, None)
            time.sleep(0.05)

    def _capture_reference_size(self) -> tuple[int, int]:
        """返回用于解析锚点坐标的参考截图尺寸。"""

        signature = self._active_signature()
        if signature and signature.capture_width and signature.capture_height:
            return signature.capture_width, signature.capture_height
        return self._window_size()

    def _capture_origin_offset(self) -> tuple[int, int]:
        """返回校准截图原点相对当前主窗口的偏移。

        Returns:
            X、Y 方向偏移；无历史元数据时为 0。
        """

        if not self._profile or not self._hwnd:
            return 0, 0
        signature = self._profile.window_signature
        capture_origin_x = int(getattr(signature, "capture_origin_x", 0) or 0)
        capture_origin_y = int(getattr(signature, "capture_origin_y", 0) or 0)
        return capture_origin_x, capture_origin_y

    def _screen_canvas_screenshot(self) -> bytes | None:
        """按当前视图的屏幕画布坐标截图。"""

        if not self._uses_screen_canvas():
            return None
        width, height = self._capture_reference_size()
        if width <= 0 or height <= 0:
            return None
        left, top = self._screen_canvas_origin()
        return _capture_screen_region(left, top, width, height) or b""

    def _uses_screen_canvas(self) -> bool:
        """返回当前视图是否使用屏幕画布坐标。"""

        signature = self._active_signature()
        return getattr(signature, "capture_mode", None) == "screen_canvas"

    def _screen_canvas_origin(self) -> tuple[int, int]:
        """返回当前屏幕画布左上角坐标。"""

        signature = self._active_signature()
        if signature is None:
            return 0, 0
        x = int(getattr(signature, "capture_screen_origin_x", 0) or 0)
        y = int(getattr(signature, "capture_screen_origin_y", 0) or 0)
        return x, y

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

    def _active_signature(self):
        if self._view is not None and self._view.window_signature is not None:
            return self._view.window_signature
        return self._profile.window_signature if self._profile is not None else None

    def _active_match_mode(self) -> str | None:
        signature = self._active_signature()
        return signature.match_mode if signature is not None else None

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

    @staticmethod
    def _wait(value: Any | None) -> None:
        """执行固定等待。"""

        try:
            duration = float(str(value)) if value is not None else 1.0
        except (TypeError, ValueError):
            duration = 1.0
        time.sleep(max(0.0, duration))
