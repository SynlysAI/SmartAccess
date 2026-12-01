"""桌面自动化的平台无关骨架。

把「锚点 ROI → 屏幕坐标」「动作分发」「截图语义」这些与操作系统无关的逻辑集中在这里；
Win32 / X11 等平台子类只实现窗口查找、输入注入、窗口管理与像素抓取钩子。
"""

from __future__ import annotations

import time
from typing import Any, Protocol

from smartaccess.runtime.application.ports import ActionOutcome, WindowInfo
from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi
from smartaccess.shared.contracts.anchors import AnchorDefinition, AnchorView, AnchorsContract


class WindowScannerLike(Protocol):
    """平台窗口扫描器需满足的最小接口。"""

    def scan(self, **kwargs: Any) -> list[WindowInfo]:
        """扫描桌面顶层窗口。"""


class DesktopAutomationBase:
    """桌面自动化的平台无关实现。

    子类必须在 ``__init__`` 中设置 ``self._scanner``，并实现下方标注为「钩子」的方法。
    本类中的方法全部从 Win32 实现原样抽出，坐标口径不变：

    - ``screen_canvas`` 模式：锚点像素坐标直接叠加保存的屏幕画布原点；
    - 窗口模式：按校准截图尺寸解析 ROI，叠加当前窗口原点并扣减校准原点偏移。
    """

    _scanner: WindowScannerLike

    def __init__(self) -> None:
        """初始化与平台无关的状态。"""

        self._profile: AnchorsContract | None = None
        self._view: AnchorView | None = None
        self._hwnd: int | None = None

    # ------------------------------------------------------------------ 公共 API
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

    def capture_window(self, hwnd: int) -> bytes | None:
        """按句柄截取窗口图像。"""

        self._restore_and_focus_window(hwnd)
        return self._capture_real_window(hwnd)

    def capture_windows(self, hwnds: list[int]) -> bytes | None:
        """按多个窗口的屏幕联合区域截图。

        Args:
            hwnds: 窗口句柄列表。

        Returns:
            PNG 截图字节；失败时返回 None。
        """

        for hwnd in hwnds:
            self._restore_and_focus_window(hwnd)
        return self._capture_real_windows(hwnds)

    def locate_anchor(self, anchor_id: str) -> bool:
        """判断锚点是否存在于当前配置。"""

        return self._anchor(anchor_id) is not None

    def run_action(
        self,
        action: str,
        target: str | None,
        value: Any | None,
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
        if self._hwnd and not self._uses_screen_canvas():
            self._focus_interaction_window()
        try:
            self._dispatch_action(action, anchor, value)
        except Exception as exc:  # noqa: BLE001 - 自动化错误需返回给运行层
            return ActionOutcome(ok=False, detail=str(exc))
        return ActionOutcome(ok=True, detail=f"{action} {target or ''}".strip())

    def screenshot(self, label: str) -> bytes:
        """截取当前目标窗口图像。"""

        screen_capture = self._screen_canvas_screenshot()
        if screen_capture is not None:
            return screen_capture
        if self._hwnd is None:
            return b""
        self._focus_interaction_window()
        return self._capture_real_window(self._hwnd) or b""

    def last_capture_metadata(self) -> dict[str, int]:
        """返回最近一次截图的画布元数据；平台子类应覆盖。"""

        return {}

    def last_capture_error(self) -> str:
        """返回最近一次截图失败原因；平台子类应覆盖。"""

        return ""

    # ------------------------------------------------------------------ 钩子
    def _find_hwnd(self, title_contains: str | None) -> int | None:
        """钩子：按标题查找目标窗口句柄。"""

        raise NotImplementedError

    def _window_alive(self, hwnd: int | None) -> bool:
        """钩子：缓存句柄是否仍可用。"""

        raise NotImplementedError

    def _focus_interaction_window(self) -> int | None:
        """钩子：前置当前交互窗口（弹窗存在时优先弹窗）。"""

        raise NotImplementedError

    def _restore_and_focus_window(self, hwnd: int) -> None:
        """钩子：还原并前置指定窗口。"""

        raise NotImplementedError

    def _capture_real_window(self, hwnd: int) -> bytes | None:
        """钩子：截取单个窗口。"""

        raise NotImplementedError

    def _capture_real_windows(self, hwnds: list[int]) -> bytes | None:
        """钩子：截取多个窗口的联合区域。"""

        raise NotImplementedError

    def _capture_screen_region(self, x: int, y: int, width: int, height: int) -> bytes | None:
        """钩子：截取屏幕矩形。"""

        raise NotImplementedError

    def _window_size(self) -> tuple[int, int]:
        """钩子：当前目标窗口尺寸。"""

        raise NotImplementedError

    def _window_origin(self) -> tuple[int, int]:
        """钩子：当前目标窗口左上角坐标。"""

        raise NotImplementedError

    def _click_at(self, screen_x: int, screen_y: int, count: int) -> None:
        """钩子：在屏幕坐标处点击指定次数。"""

        raise NotImplementedError

    def _type_text(self, text: str) -> None:
        """钩子：输入 Unicode 文本。"""

        raise NotImplementedError

    def _hotkey(self, value: str) -> None:
        """钩子：发送热键（``ctrl+a`` 形式）。"""

        raise NotImplementedError

    # ------------------------------------------------------------------ 纯逻辑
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

    def _click_anchor_times(self, anchor: AnchorDefinition, *, count: int) -> None:
        """按指定次数点击锚点中心位置。

        Args:
            anchor: 待点击的锚点定义。
            count: 点击次数。
        """

        if self._uses_screen_canvas():
            roi = anchor.action_region.pixel
            left, top = self._screen_canvas_origin()
            screen_x = int(left + roi.x + roi.width / 2)
            screen_y = int(top + roi.y + roi.height / 2)
            self._click_at(screen_x, screen_y, count)
            return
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
        self._click_at(int(left + rel_x - offset_x), int(top + rel_y - offset_y), count)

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
        return self._capture_screen_region(left, top, width, height) or b""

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

    def _active_signature(self):
        """返回当前生效的窗口签名（视图优先，其次主配置）。"""

        if self._view is not None and self._view.window_signature is not None:
            return self._view.window_signature
        return self._profile.window_signature if self._profile is not None else None

    def _active_match_mode(self) -> str | None:
        """返回当前生效的标题匹配模式。"""

        signature = self._active_signature()
        return signature.match_mode if signature is not None else None

    @staticmethod
    def _wait(value: Any | None) -> None:
        """执行固定等待。"""

        try:
            duration = float(str(value)) if value is not None else 1.0
        except (TypeError, ValueError):
            duration = 1.0
        time.sleep(max(0.0, duration))
