"""基于 X11（python-xlib + Pillow）的窗口扫描与截图。

与 :mod:`window_scanner`（Win32）保持同一组语义：

- ``scan()`` 只列出当前可见、非隐藏、带标题的普通顶层窗口；
- ``capture_window()`` 先激活（还原 / 前置）再截取窗口客户区；
- ``capture_metadata()`` / ``capture_error_reason()`` 记录最近一次截图的画布信息。

Linux 侧画布口径为窗口客户区（不含窗口管理器装饰），与 Win32 的窗口矩形口径不同，
但同一平台内自洽：锚点总是在本平台截图上校准。
仅支持 X11（含 XWayland）；Wayland 原生会话无法枚举 / 截取其他应用窗口。
"""

from __future__ import annotations

import io
import os
import time
from typing import Any, Callable

from Xlib import X, display as xdisplay
from Xlib.protocol.event import ClientMessage

from smartaccess.runtime.application.ports import WindowInfo

DEFAULT_MIN_WIDTH = 200
DEFAULT_MIN_HEIGHT = 150


class CaptureErrorReason:
    """X11 窗口截图失败原因。"""

    MINIMIZED = "窗口无法显示：可能被最小化、隐藏到托盘或在其他工作区"
    NOT_RAISED = "窗口无法前置：窗口管理器未响应激活请求（可能被全屏窗口遮挡）"
    NO_ACCESS = "无法获取窗口画面：窗口或显示不可访问"
    EMPTY_RECT = "窗口区域无效（尺寸为 0）"
    GRAB_FAILED = "屏幕抓取失败：显示连接异常或区域超出屏幕"
    NO_WINDOW = "窗口不存在或已关闭"
    UNKNOWN = "截图失败：未知错误"


def default_grab(display_name: str | None, bbox: tuple[int, int, int, int]) -> bytes:
    """用 Pillow 抓取屏幕矩形并返回 PNG 字节。"""

    from PIL import ImageGrab  # noqa: PLC0415 - 延迟导入，便于无 Pillow 环境回退

    image = ImageGrab.grab(xdisplay=display_name, bbox=bbox)
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG")
    return buffer.getvalue()


class X11WindowScanner:
    """X11 顶层窗口扫描与截图。"""

    def __init__(
        self,
        display_name: str | None = None,
        *,
        display: Any | None = None,
        grab: Callable[[str | None, tuple[int, int, int, int]], bytes] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """连接 X 显示。

        Args:
            display_name: DISPLAY 名称；为空时取环境变量。
            display: 已打开的 python-xlib Display（测试注入）。
            grab: 屏幕抓取回调 ``(display_name, bbox) -> PNG``。
            sleep / clock: 可注入的等待与时钟（测试注入）。

        Raises:
            RuntimeError: 无法连接 X 显示。
        """

        self._display_name = display_name or os.environ.get("DISPLAY") or None
        if display is None:
            if not self._display_name:
                raise RuntimeError("DISPLAY 未设置：X11 窗口扫描不可用")
            try:
                display = xdisplay.Display(self._display_name)
            except Exception as exc:  # noqa: BLE001 - 连接失败统一成启动期错误
                raise RuntimeError(f"无法连接 X 显示 {self._display_name}: {exc}") from exc
        self._display = display
        self._root = display.screen().root
        self._grab = grab or default_grab
        self._sleep = sleep
        self._clock = clock
        self._atom = {
            name: display.intern_atom(name)
            for name in (
                "_NET_CLIENT_LIST",
                "_NET_ACTIVE_WINDOW",
                "_NET_SUPPORTING_WM_CHECK",
                "_NET_WM_NAME",
                "_NET_WM_STATE",
                "_NET_WM_WINDOW_TYPE",
                "_NET_ACTIVE_WINDOW",
                "UTF8_STRING",
                "ATOM",
                "Hidden",
                "_NET_WM_WINDOW_TYPE_NORMAL",
                "_NET_WM_WINDOW_TYPE_DIALOG",
            )
        }
        self._last_error = ""
        self._last_metadata: dict[str, int] = {}
        self._has_wm = self._read_has_wm()

    # ------------------------------------------------------------------ 属性
    @property
    def display_name(self) -> str | None:
        """返回当前 X 显示名称。"""

        return self._display_name

    def close(self) -> None:
        """关闭 X 显示连接。"""

        try:
            self._display.close()
        except Exception:  # noqa: BLE001 - 关闭失败无副作用
            pass

    # ------------------------------------------------------------------ 扫描
    def scan(
        self,
        *,
        title_contains: str | None = None,
        title_equals: str | None = None,
        include_hidden: bool = False,
        min_width: int = DEFAULT_MIN_WIDTH,
        min_height: int = DEFAULT_MIN_HEIGHT,
    ) -> list[WindowInfo]:
        """扫描顶层窗口。

        Args:
            title_contains: 标题需包含的文本（忽略大小写）。
            title_equals: 标题需精确相等（忽略大小写）。
            include_hidden: 是否包含被隐藏 / 未映射的窗口。
            min_width / min_height: 最小客户区尺寸，过滤托盘图标等小窗。

        Returns:
            按标题排序的窗口列表；读取失败的窗口被跳过。
        """

        results: list[WindowInfo] = []
        for wid in self._client_list():
            try:
                info = self._describe(wid, min_width=min_width, min_height=min_height)
            except Exception:  # noqa: BLE001 - 窗口可能在枚举过程中消失
                continue
            if info is None:
                continue
            window, hidden = info
            if hidden and not include_hidden:
                continue
            title = window.title.strip()
            if title_contains and title_contains.lower() not in title.lower():
                continue
            if title_equals and title_equals.lower() != title.lower():
                continue
            results.append(window)
        results.sort(key=lambda item: item.title.lower())
        return results

    def scan_contains(self, substring: str, **kwargs: Any) -> list[WindowInfo]:
        """扫描标题包含指定文本的窗口。"""

        return self.scan(title_contains=substring, **kwargs)

    def scan_equals(self, title: str, **kwargs: Any) -> list[WindowInfo]:
        """扫描标题精确相等的窗口。"""

        return self.scan(title_equals=title, **kwargs)

    def window_exists(self, wid: int) -> bool:
        """返回窗口是否仍然存在。"""

        try:
            self._window(wid).get_attributes()
            return True
        except Exception:  # noqa: BLE001
            return False

    def is_viewable(self, wid: int) -> bool:
        """返回窗口是否已映射且未被窗口管理器标记为隐藏。"""

        try:
            window = self._window(wid)
            if window.get_attributes().map_state != X.IsViewable:
                return False
            return self._atom["Hidden"] not in self._states(window)
        except Exception:  # noqa: BLE001
            return False

    def geometry(self, wid: int) -> tuple[int, int, int, int] | None:
        """返回窗口客户区的屏幕绝对坐标与尺寸 ``(x, y, width, height)``。"""

        try:
            window = self._window(wid)
            geom = window.get_geometry()
            translated = window.translate_coords(self._root, 0, 0)
        except Exception:  # noqa: BLE001
            return None
        return -translated.x, -translated.y, int(geom.width), int(geom.height)

    # ------------------------------------------------------------------ 激活
    def activate(
        self,
        wid: int,
        *,
        wait_seconds: float = 2.0,
        poll_seconds: float = 0.05,
        settle_seconds: float = 0.1,
    ) -> bool:
        """还原并前置窗口：必要时映射，再发 ``_NET_ACTIVE_WINDOW`` 并等待其成为活动窗口。

        窗口管理器对「普通应用」来源（source=1）的激活请求可能因防焦点窃取而忽略，
        超过一半等待时间仍未激活时改用「分页器」来源（source=2）重试一次。
        激活成功后再等待 ``settle_seconds`` 让应用完成重绘。

        Returns:
            窗口在超时前变为可见且成为活动窗口返回 True；无窗口管理器时以可见为准。
        """

        try:
            window = self._window(wid)
            if window.get_attributes().map_state != X.IsViewable:
                window.map()
            self._request_active(wid, source=1)
            self._display.sync()
        except Exception:  # noqa: BLE001 - 激活失败按不可见处理
            return False
        wait_seconds = max(0.0, wait_seconds)
        started = self._clock()
        deadline = started + wait_seconds
        retried = False
        while True:
            viewable = self.is_viewable(wid)
            active = self._active_window()
            if viewable and (active == int(wid) or active is None):
                self._take_focus(wid)
                self._sleep(max(0.0, settle_seconds))
                return True
            if self._clock() >= deadline:
                return False
            if not retried and self._clock() >= started + wait_seconds / 2:
                retried = True
                try:
                    self._request_active(wid, source=2)
                    self._window(wid).raise_window()
                    self._display.sync()
                except Exception:  # noqa: BLE001
                    pass
            self._sleep(poll_seconds)

    # ------------------------------------------------------------------ 截图
    def capture_window(self, wid: int, *, wait_seconds: float = 2.0) -> bytes | None:
        """激活并截取窗口客户区，返回 PNG 字节；失败返回 None 并记录原因。"""

        self._last_error = ""
        if not self.window_exists(wid):
            return self._fail(CaptureErrorReason.NO_WINDOW)
        if not self.activate(wid, wait_seconds=wait_seconds):
            reason = CaptureErrorReason.MINIMIZED if not self.is_viewable(wid) else CaptureErrorReason.NOT_RAISED
            return self._fail(reason)
        rect = self.geometry(wid)
        if rect is None:
            return self._fail(CaptureErrorReason.NO_ACCESS)
        x, y, width, height = rect
        if width <= 0 or height <= 0:
            return self._fail(CaptureErrorReason.EMPTY_RECT)
        self._last_metadata = {
            "origin_x": x,
            "origin_y": y,
            "window_x": x,
            "window_y": y,
            "offset_x": 0,
            "offset_y": 0,
            "width": width,
            "height": height,
        }
        return self._grab_region(x, y, width, height)

    def capture_windows(self, wids: list[int], *, wait_seconds: float = 2.0) -> bytes | None:
        """激活多个窗口并截取它们的屏幕联合区域。"""

        self._last_error = ""
        rects = []
        for wid in wids:
            if not self.window_exists(wid):
                return self._fail(CaptureErrorReason.NO_WINDOW)
            self.activate(wid, wait_seconds=wait_seconds)
            rect = self.geometry(wid)
            if rect is not None:
                rects.append(rect)
        if not rects:
            return self._fail(CaptureErrorReason.EMPTY_RECT)
        left = min(r[0] for r in rects)
        top = min(r[1] for r in rects)
        right = max(r[0] + r[2] for r in rects)
        bottom = max(r[1] + r[3] for r in rects)
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            return self._fail(CaptureErrorReason.EMPTY_RECT)
        self._last_metadata = {
            "origin_x": left,
            "origin_y": top,
            "window_x": left,
            "window_y": top,
            "offset_x": 0,
            "offset_y": 0,
            "width": width,
            "height": height,
        }
        return self._grab_region(left, top, width, height)

    def capture_screen_region(self, x: int, y: int, width: int, height: int) -> bytes | None:
        """按屏幕矩形截图。"""

        self._last_error = ""
        if width <= 0 or height <= 0:
            return self._fail(CaptureErrorReason.EMPTY_RECT)
        self._last_metadata = {
            "origin_x": int(x),
            "origin_y": int(y),
            "window_x": int(x),
            "window_y": int(y),
            "offset_x": 0,
            "offset_y": 0,
            "width": int(width),
            "height": int(height),
        }
        return self._grab_region(int(x), int(y), int(width), int(height))

    def last_capture_metadata(self) -> dict[str, int]:
        """返回最近一次截图的画布元数据。"""

        return dict(self._last_metadata)

    def last_capture_error(self) -> str:
        """返回最近一次截图失败原因。"""

        return self._last_error

    # ------------------------------------------------------------------ 内部
    def _fail(self, reason: str) -> None:
        self._last_error = reason
        return None

    def _grab_region(self, x: int, y: int, width: int, height: int) -> bytes | None:
        try:
            return self._grab(self._display_name, (x, y, x + width, y + height))
        except Exception:  # noqa: BLE001 - 抓取失败只记录原因
            return self._fail(CaptureErrorReason.GRAB_FAILED)

    def _window(self, wid: int) -> Any:
        return self._display.create_resource_object("window", int(wid))

    def _request_active(self, wid: int, *, source: int) -> None:
        """向窗口管理器发送 ``_NET_ACTIVE_WINDOW`` 请求并抬升窗口。"""

        event = ClientMessage(
            window=int(wid),
            client_type=self._atom["_NET_ACTIVE_WINDOW"],
            data=(32, [source, X.CurrentTime, 0, 0, 0]),
        )
        self._root.send_event(
            event,
            event_mask=X.SubstructureNotifyMask | X.SubstructureRedirectMask,
        )
        self._window(wid).raise_window()

    def _active_window(self) -> int | None:
        """返回窗口管理器登记的活动窗口；无窗口管理器时返回 None。"""

        if not self._has_wm:
            return None
        prop = self._root.get_full_property(self._atom["_NET_ACTIVE_WINDOW"], X.AnyPropertyType)
        if prop is None or not prop.value:
            return 0
        return int(prop.value[0])

    def _read_has_wm(self) -> bool:
        """按 EWMH ``_NET_SUPPORTING_WM_CHECK`` 判断是否有窗口管理器。"""

        try:
            prop = self._root.get_full_property(
                self._atom["_NET_SUPPORTING_WM_CHECK"],
                X.AnyPropertyType,
            )
        except Exception:  # noqa: BLE001
            return False
        return bool(prop is not None and prop.value)

    def _take_focus(self, wid: int) -> None:
        """尽力把键盘焦点交给目标窗口；最终由窗口管理器决定。"""

        try:
            self._window(wid).set_input_focus(X.RevertToParent, X.CurrentTime)
            self._display.sync()
        except Exception:  # noqa: BLE001 - 焦点由窗口管理器最终决定
            pass

    def _client_list(self) -> list[int]:
        """返回窗口管理器登记的顶层窗口；无窗口管理器时回退到 root 的子窗口。"""

        prop = self._root.get_full_property(self._atom["_NET_CLIENT_LIST"], X.AnyPropertyType)
        if prop is not None and prop.value:
            return [int(value) for value in prop.value]
        return [int(child.id) for child in self._root.query_tree().children]

    def _property_atoms(self, window: Any, name: str) -> list[int]:
        prop = window.get_full_property(self._atom[name], self._atom["ATOM"])
        if prop is None or not prop.value:
            return []
        return [int(value) for value in prop.value]

    def _states(self, window: Any) -> list[int]:
        return self._property_atoms(window, "_NET_WM_STATE")

    def _title(self, window: Any) -> str:
        prop = window.get_full_property(self._atom["_NET_WM_NAME"], self._atom["UTF8_STRING"])
        if prop is not None and prop.value:
            raw = prop.value
            if isinstance(raw, bytes):
                return raw.decode("utf-8", errors="replace")
            return "".join(chr(code) for code in raw)
        name = window.get_wm_name()
        if isinstance(name, bytes):
            return name.decode("utf-8", errors="replace")
        return name or ""

    def _describe(
        self,
        wid: int,
        *,
        min_width: int,
        min_height: int,
    ) -> tuple[WindowInfo, bool] | None:
        """读取单个窗口的标题 / 尺寸 / 隐藏状态；不符合条件的返回 None。"""

        window = self._window(wid)
        attrs = window.get_attributes()
        if attrs.override_redirect:
            return None
        title = self._title(window).strip()
        if not title:
            return None
        types = self._property_atoms(window, "_NET_WM_WINDOW_TYPE")
        if types and not (
            self._atom["_NET_WM_WINDOW_TYPE_NORMAL"] in types
            or self._atom["_NET_WM_WINDOW_TYPE_DIALOG"] in types
        ):
            return None
        geom = window.get_geometry()
        width, height = int(geom.width), int(geom.height)
        if width < min_width or height < min_height:
            return None
        hidden = attrs.map_state != X.IsViewable or self._atom["Hidden"] in self._states(window)
        return (
            WindowInfo(
                title=title,
                hwnd=int(wid),
                width=width,
                height=height,
                matched=True,
            ),
            hidden,
        )
