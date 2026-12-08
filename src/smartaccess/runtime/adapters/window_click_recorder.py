"""Record intentional left clicks in one configured Windows application window."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass
from time import monotonic

from smartaccess.shared.contracts.anchors import AnchorDefinition, AnchorsContract, RecordedWindowLayout
from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi
from .window_scanner import WindowScanner

_WH_MOUSE_LL = 14
_WM_MOUSEMOVE = 0x0200
_WM_LBUTTONDOWN = 0x0201
_WM_LBUTTONUP = 0x0202
_LLMHF_INJECTED = 0x01


class _MouseEvent(ctypes.Structure):
    _fields_ = [
        ("point", wintypes.POINT),
        ("mouse_data", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("timestamp", wintypes.DWORD),
        ("extra_info", ctypes.c_size_t),
    ]


@dataclass(frozen=True)
class RecordedClick:
    x: int
    y: int
    pressed: float
    released: float
    screen_position: tuple[int, int] | None = None


class WindowClickRecorder:
    """Collect clicks while active, without interfering with desktop input."""

    def __init__(self, profile: AnchorsContract) -> None:
        self.profile = profile
        self.view = profile.view_map().get("main")
        if self.view is None:
            raise ValueError("请在设备接入页保存 main 视图后再录制。")
        self.signature = self.view.window_signature or profile.window_signature
        title = profile.window_signature.title_contains
        if not title:
            raise ValueError("请先为设备校准并保存上位机窗口。")
        scanner = WindowScanner()
        windows = (
            scanner.scan_equals(title, include_disabled=True)
            if profile.window_signature.match_mode == "equals"
            else scanner.scan_contains(title, include_disabled=True)
        )
        if len(windows) != 1:
            raise ValueError("没有找到上位机窗口。" if not windows else "找到多个匹配窗口，请只保留要录制的上位机。")
        self.window = windows[0]
        self._api = ctypes.WinDLL("user32", use_last_error=True)
        self._configure_api()
        self._process_id = self._process(self.window.hwnd)
        if self._process_id == os.getpid():
            raise ValueError("请选择仪器上位机窗口。")
        self._hook = None
        self._pending: tuple[int, int, int, int, float] | None = None
        self.layout: RecordedWindowLayout | None = None
        self._fixed_origin = self.signature.capture_mode == "screen_canvas"
        self.clicks: list[RecordedClick] = []
        self.double_click_seconds = self._api.GetDoubleClickTime() / 1000
        self.double_click_distance = (
            max(1, self._api.GetSystemMetrics(36) // 2),
            max(1, self._api.GetSystemMetrics(37) // 2),
        )
        self._drag_distance = (self._api.GetSystemMetrics(68), self._api.GetSystemMetrics(69))

    def _configure_api(self) -> None:
        address = wintypes.HWND
        result = ctypes.c_ssize_t
        self._hook_type = ctypes.WINFUNCTYPE(
            result, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM,
        )
        signatures = (
            ("SetWindowsHookExW", (ctypes.c_int, self._hook_type, wintypes.HINSTANCE, wintypes.DWORD), address),
            ("UnhookWindowsHookEx", (address,), wintypes.BOOL),
            ("CallNextHookEx", (address, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM), result),
            ("GetForegroundWindow", (), address),
            ("GetWindowThreadProcessId", (address, ctypes.POINTER(wintypes.DWORD)), wintypes.DWORD),
            ("GetWindowRect", (address, ctypes.POINTER(wintypes.RECT)), wintypes.BOOL),
            ("GetClientRect", (address, ctypes.POINTER(wintypes.RECT)), wintypes.BOOL),
            ("ScreenToClient", (address, ctypes.POINTER(wintypes.POINT)), wintypes.BOOL),
            ("IsIconic", (address,), wintypes.BOOL),
            ("ShowWindow", (address, ctypes.c_int), wintypes.BOOL),
            ("SetForegroundWindow", (address,), wintypes.BOOL),
        )
        for name, args, returns in signatures:
            function = getattr(self._api, name)
            function.argtypes = args
            function.restype = returns
        self._hook_callback = self._hook_type(self._handle_mouse)

    def _process(self, hwnd: int) -> int:
        pid = wintypes.DWORD()
        self._api.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def start(self) -> None:
        hwnd = self.window.hwnd
        if self._api.IsIconic(hwnd):
            self._api.ShowWindow(hwnd, 9)  # SW_RESTORE
        self._api.SetForegroundWindow(hwnd)
        self.layout = WindowScanner.window_layout(hwnd, fixed_origin=self._fixed_origin)
        if self.layout is None:
            raise ValueError("无法读取上位机窗口的位置，请将窗口打开后重试。")
        self.size = (
            self.signature.capture_width or self.layout.width,
            self.signature.capture_height or self.layout.height,
        )
        self._hook = self._api.SetWindowsHookExW(_WH_MOUSE_LL, self._hook_callback, None, 0)
        if not self._hook:
            raise ctypes.WinError(ctypes.get_last_error())

    def stop(self) -> None:
        self._pending = None
        if self._hook:
            self._api.UnhookWindowsHookEx(self._hook)
            self._hook = None

    def _window_bounds(self) -> tuple[int, int, int, int] | None:
        rect = wintypes.RECT()
        if self._api.GetWindowRect(self.window.hwnd, ctypes.byref(rect)):
            return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        return None

    @property
    def window_open(self) -> bool:
        return self._process(self.window.hwnd) == self._process_id

    @property
    def issue(self) -> str:
        if not self.window_open:
            return "目标窗口已关闭"
        current = WindowScanner.window_layout(self.window.hwnd, fixed_origin=self._fixed_origin)
        if current is None:
            return "请恢复上位机窗口"
        if self.layout is not None and current != self.layout:
            return f"窗口布局已改变，请恢复录制时的 {self.layout.width} × {self.layout.height} 尺寸、缩放和画布位置"
        if self._api.GetForegroundWindow() != self.window.hwnd:
            return "切回目标窗口后继续"
        return ""

    def _handle_mouse(self, code: int, message: int, data: int) -> int:
        if code == 0 and message in (_WM_LBUTTONDOWN, _WM_LBUTTONUP, _WM_MOUSEMOVE):
            event = ctypes.cast(data, ctypes.POINTER(_MouseEvent)).contents
            if not (event.flags & _LLMHF_INJECTED):
                self._mouse_event(message, event.point)
        return self._api.CallNextHookEx(None, code, message, data)

    def _mouse_event(self, message: int, point: wintypes.POINT) -> None:
        if message == _WM_LBUTTONDOWN:
            local = self._capture_point(point)
            self._pending = (*local, point.x, point.y, monotonic()) if local is not None else None
            return
        if self._pending is None:
            return
        x, y, down_x, down_y, pressed = self._pending
        if abs(point.x - down_x) >= self._drag_distance[0] or abs(point.y - down_y) >= self._drag_distance[1]:
            self._pending = None
        elif message == _WM_LBUTTONUP:
            self._pending = None
            if self._capture_point(point) is not None:
                self.clicks.append(RecordedClick(x, y, pressed, monotonic(), (down_x, down_y)))

    def _capture_point(self, point: wintypes.POINT) -> tuple[int, int] | None:
        hwnd = self.window.hwnd
        if self.issue:
            return None
        if not WindowScanner.owns_point(hwnd, point.x, point.y):
            return None
        client_point = wintypes.POINT(point.x, point.y)
        client = wintypes.RECT()
        if not self._api.ScreenToClient(hwnd, ctypes.byref(client_point)):
            return None
        if not self._api.GetClientRect(hwnd, ctypes.byref(client)):
            return None
        if not (0 <= client_point.x < client.right and 0 <= client_point.y < client.bottom):
            return None
        if self.signature.capture_mode == "screen_canvas":
            left = self.signature.capture_screen_origin_x or 0
            top = self.signature.capture_screen_origin_y or 0
        else:
            bounds = self._window_bounds()
            if bounds is None:
                return None
            left = bounds[0] - (self.profile.window_signature.capture_origin_x or 0)
            top = bounds[1] - (self.profile.window_signature.capture_origin_y or 0)
        x, y = point.x - left, point.y - top
        return (x, y) if 0 <= x < self.size[0] and 0 <= y < self.size[1] else None


@dataclass(frozen=True)
class RecordedAction:
    anchor_id: str
    action: str
    wait_seconds: float


def make_recorded_actions(
    clicks: list[RecordedClick],
    profile: AnchorsContract,
    size: tuple[int, int],
    double_click_seconds: float,
    double_click_distance: tuple[int, int],
) -> tuple[list[RecordedAction], list[AnchorDefinition]]:
    """Convert positions into main-view anchors and preserve the gaps between actions."""
    view = profile.view_map()["main"]
    signature = view.window_signature or profile.window_signature
    width, height = size
    used_ids = set(profile.anchor_map())
    known = []
    for anchor in view.anchors:
        region = (
            anchor.action_region.pixel if signature.capture_mode == "screen_canvas"
            else resolve_anchor_roi(anchor, signature, current_width=width, current_height=height)
        )
        if region is not None and region.width * region.height > 0:
            known.append((region.width * region.height, anchor.id, region))
    known.sort(key=lambda entry: entry[0])

    actions = []
    new_anchors: list[AnchorDefinition] = []
    next_id = 1
    index = 0
    while index < len(clicks):
        click = clicks[index]
        anchor_id = next(
            (name for _, name, region in known
             if region.x <= click.x < region.x + region.width
             and region.y <= click.y < region.y + region.height),
            None,
        )
        if anchor_id is None:
            while f"recorded_{next_id:03d}" in used_ids:
                next_id += 1
            anchor_id = f"recorded_{next_id:03d}"
            used_ids.add(anchor_id)
            pixel = {"x": click.x, "y": click.y, "width": 1, "height": 1}
            anchor = AnchorDefinition.model_validate({
                "id": anchor_id,
                "action_region": {
                    "pixel": pixel,
                    "normalized": {"x": click.x / width, "y": click.y / height,
                                   "width": 1 / width, "height": 1 / height},
                },
                "notes": "工作流录制生成的点击点",
            })
            new_anchors.append(anchor)
            known.append((1.0, anchor_id, anchor.action_region.pixel))
        action = "click"
        following = clicks[index + 1] if index + 1 < len(clicks) else None
        if following and following.pressed - click.pressed <= double_click_seconds:
            x, y = click.x, click.y
            next_x, next_y = following.x, following.y
            if click.screen_position is not None and following.screen_position is not None:
                x, y = click.screen_position
                next_x, next_y = following.screen_position
            if abs(next_x - x) <= double_click_distance[0] and abs(next_y - y) <= double_click_distance[1]:
                action = "double_click"
                click = following
                index += 1
        index += 1
        wait = round(max(0.0, clicks[index].pressed - click.released), 2) if index < len(clicks) else 0.0
        actions.append(RecordedAction(anchor_id, action, wait))
    return actions, new_anchors
