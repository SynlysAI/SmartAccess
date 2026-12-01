"""X11WindowScanner 的过滤、几何、激活与截图语义（假 Display，不需要真实 X 服务）。"""

from __future__ import annotations

from dataclasses import dataclass

from Xlib import X

from smartaccess.runtime.adapters.x11_window_scanner import (
    CaptureErrorReason,
    X11WindowScanner,
)


@dataclass
class _Prop:
    value: object


@dataclass
class _Attributes:
    override_redirect: bool = False
    map_state: int = X.IsViewable


@dataclass
class _Geometry:
    width: int
    height: int


@dataclass
class _Translated:
    x: int
    y: int


class _FakeWindow:
    def __init__(
        self,
        wid: int,
        *,
        title: bytes | str | None = "Window",
        width: int = 800,
        height: int = 600,
        x: int = 100,
        y: int = 50,
        viewable: bool = True,
        hidden_state: bool = False,
        window_type: str | None = "_NET_WM_WINDOW_TYPE_NORMAL",
        override_redirect: bool = False,
        map_works: bool = True,
    ) -> None:
        self.id = wid
        self.title = title
        self.width = width
        self.height = height
        self.x = x
        self.y = y
        self.viewable = viewable
        self.hidden_state = hidden_state
        self.window_type = window_type
        self.override_redirect = override_redirect
        self.map_works = map_works
        self.mapped = 0
        self.raised = 0
        self.focused = 0

    def get_attributes(self) -> _Attributes:
        return _Attributes(
            override_redirect=self.override_redirect,
            map_state=X.IsViewable if self.viewable else X.IsUnmapped,
        )

    def get_geometry(self) -> _Geometry:
        return _Geometry(width=self.width, height=self.height)

    def translate_coords(self, _root, _x, _y) -> _Translated:
        return _Translated(x=-self.x, y=-self.y)

    def get_wm_name(self):
        return self.title if isinstance(self.title, (bytes, type(None))) else self.title.encode()

    def get_full_property(self, atom, _type):
        display = _CURRENT_DISPLAY
        if atom == display.atom("_NET_WM_NAME"):
            if isinstance(self.title, bytes):
                return _Prop(self.title)
            return None
        if atom == display.atom("_NET_WM_STATE"):
            return _Prop([display.atom("Hidden")]) if self.hidden_state else _Prop([])
        if atom == display.atom("_NET_WM_WINDOW_TYPE"):
            return _Prop([display.atom(self.window_type)]) if self.window_type else None
        return None

    def map(self) -> None:
        self.mapped += 1
        if self.map_works:
            self.viewable = True
            self.hidden_state = False

    def raise_window(self) -> None:
        self.raised += 1

    def set_input_focus(self, _revert, _time) -> None:
        self.focused += 1


class _FakeRoot:
    def __init__(self) -> None:
        self.events: list = []

    def get_full_property(self, atom, _type):
        display = _CURRENT_DISPLAY
        if atom == display.atom("_NET_SUPPORTING_WM_CHECK"):
            return _Prop([0x1234]) if display.client_list is not None else None
        if atom == display.atom("_NET_CLIENT_LIST"):
            return _Prop(display.client_list) if display.client_list is not None else None
        if atom == display.atom("_NET_ACTIVE_WINDOW"):
            return _Prop([display.active or 0]) if display.client_list is not None else None
        return None

    def query_tree(self):
        children = [type("Child", (), {"id": wid})() for wid in _CURRENT_DISPLAY.windows]
        return type("Tree", (), {"children": children})()

    def send_event(self, event, event_mask=None) -> None:
        self.events.append(event)
        _CURRENT_DISPLAY.on_event(event)


class _FakeDisplay:
    def __init__(self) -> None:
        self._atoms: dict[str, int] = {}
        self.windows: dict[int, _FakeWindow] = {}
        self.client_list: list[int] | None = []
        self.active: int | None = None
        self.syncs = 0
        self.closed = False
        self.activate_immediately = True
        self.root_obj = _FakeRoot()

    def atom(self, name: str) -> int:
        if name not in self._atoms:
            self._atoms[name] = len(self._atoms) + 1
        return self._atoms[name]

    def intern_atom(self, name: str) -> int:
        return self.atom(name)

    def screen(self):
        return type("Screen", (), {"root": self.root_obj})()

    def create_resource_object(self, _kind, wid):
        if wid not in self.windows:
            raise RuntimeError("bad window")
        return self.windows[wid]

    def sync(self) -> None:
        self.syncs += 1

    def close(self) -> None:
        self.closed = True

    def on_event(self, event) -> None:
        if self.activate_immediately:
            self.active = event.window
            self.windows[event.window].viewable = True
            self.windows[event.window].hidden_state = False

    def add(self, window: _FakeWindow) -> _FakeWindow:
        self.windows[window.id] = window
        if self.client_list is not None:
            self.client_list.append(window.id)
        return window


_CURRENT_DISPLAY: _FakeDisplay | None = None


def _scanner(display: _FakeDisplay, *, grab=None) -> X11WindowScanner:
    global _CURRENT_DISPLAY  # noqa: PLW0603
    _CURRENT_DISPLAY = display
    calls: list[tuple[str | None, tuple[int, int, int, int]]] = []
    ticks = {"now": 0.0}

    def default_grab(display_name, bbox):
        calls.append((display_name, bbox))
        return b"png"

    def fake_sleep(seconds: float) -> None:
        ticks["now"] += seconds

    scanner = X11WindowScanner(
        ":99",
        display=display,
        grab=grab or default_grab,
        sleep=fake_sleep,
        clock=lambda: ticks["now"],
    )
    scanner._grab_calls = calls  # type: ignore[attr-defined]
    return scanner


def test_scan_filters_override_redirect_empty_title_type_hidden_and_small_windows() -> None:
    display = _FakeDisplay()
    display.add(_FakeWindow(1, title="可见应用", width=1200, height=800))
    display.add(_FakeWindow(2, title="", width=1200, height=800))
    display.add(_FakeWindow(3, title="工具窗", window_type="_NET_WM_WINDOW_TYPE_UTILITY"))
    display.add(_FakeWindow(4, title="托盘隐藏", hidden_state=True))
    display.add(_FakeWindow(5, title="小窗", width=40, height=40))
    display.add(_FakeWindow(6, title="覆盖重定向", override_redirect=True))
    display.add(_FakeWindow(7, title="b 应用"))
    display.add(_FakeWindow(8, title="a 应用"))

    scanner = _scanner(display)

    assert [w.title for w in scanner.scan()] == ["a 应用", "b 应用", "可见应用"]
    assert [w.title for w in scanner.scan(include_hidden=True)] == [
        "a 应用",
        "b 应用",
        "可见应用",
        "托盘隐藏",
    ]
    assert [w.hwnd for w in scanner.scan(title_contains="应用")] == [8, 7, 1]
    assert [w.hwnd for w in scanner.scan_equals("B 应用")] == [7]


def test_scan_decodes_utf8_net_wm_name_and_reports_client_geometry() -> None:
    display = _FakeDisplay()
    display.add(_FakeWindow(11, title="飞书".encode(), width=1850, height=1053, x=0, y=27))

    scanner = _scanner(display)
    window = scanner.scan()[0]

    assert (window.title, window.width, window.height, window.hwnd) == ("飞书", 1850, 1053, 11)
    assert scanner.geometry(11) == (0, 27, 1850, 1053)


def test_scan_falls_back_to_root_children_without_window_manager() -> None:
    display = _FakeDisplay()
    display.client_list = None
    display.add(_FakeWindow(21, title="无 WM 窗口"))

    assert [w.hwnd for w in _scanner(display).scan()] == [21]


def test_capture_window_activates_grabs_client_region_and_records_metadata() -> None:
    display = _FakeDisplay()
    window = display.add(
        _FakeWindow(31, title="目标", width=640, height=480, x=300, y=120, viewable=False)
    )

    scanner = _scanner(display)
    data = scanner.capture_window(31)

    assert data == b"png"
    assert window.mapped == 1 and window.raised >= 1 and window.focused == 1
    assert scanner._grab_calls == [(":99", (300, 120, 940, 600))]
    assert scanner.last_capture_metadata() == {
        "origin_x": 300,
        "origin_y": 120,
        "window_x": 300,
        "window_y": 120,
        "offset_x": 0,
        "offset_y": 0,
        "width": 640,
        "height": 480,
    }
    assert scanner.last_capture_error() == ""


def test_capture_window_reports_missing_window_and_failed_activation() -> None:
    display = _FakeDisplay()
    display.add(_FakeWindow(41, title="目标"))
    hidden = display.add(_FakeWindow(42, title="被遮挡", viewable=True))
    stuck = display.add(_FakeWindow(43, title="永远不激活", viewable=False, map_works=False))
    display.on_event = lambda event: None

    scanner = _scanner(display)

    assert scanner.capture_window(999) is None
    assert scanner.last_capture_error() == CaptureErrorReason.NO_WINDOW

    assert scanner.capture_window(42) is None
    assert scanner.last_capture_error() == CaptureErrorReason.NOT_RAISED
    assert hidden.mapped == 0

    assert scanner.capture_window(43) is None
    assert scanner.last_capture_error() == CaptureErrorReason.MINIMIZED
    assert stuck.mapped >= 1


def test_activate_retries_with_pager_source_when_application_source_is_ignored() -> None:
    display = _FakeDisplay()
    window = display.add(_FakeWindow(51, title="目标"))
    sources: list[int] = []

    def on_event(event) -> None:
        sources.append(event.data[1][0])
        if event.data[1][0] == 2:
            display.active = 51
            window.viewable = True

    display.on_event = on_event

    assert _scanner(display).activate(51, wait_seconds=1.0) is True
    assert sources == [1, 2]


def test_activate_succeeds_without_window_manager_when_viewable() -> None:
    display = _FakeDisplay()
    display.client_list = None
    display.active = None
    display.add(_FakeWindow(61, title="目标", viewable=True))
    display.on_event = lambda event: None

    assert _scanner(display).activate(61, wait_seconds=0.2) is True


def test_capture_windows_uses_union_of_all_windows() -> None:
    display = _FakeDisplay()
    display.add(_FakeWindow(71, title="主窗", width=800, height=600, x=100, y=100))
    display.add(_FakeWindow(72, title="弹窗", width=300, height=200, x=700, y=500))

    scanner = _scanner(display)

    assert scanner.capture_windows([71, 72]) == b"png"
    assert scanner._grab_calls == [(":99", (100, 100, 1000, 700))]
    assert scanner.last_capture_metadata()["width"] == 900
    assert scanner.last_capture_metadata()["height"] == 600


def test_capture_errors_for_empty_region_and_grab_failure() -> None:
    display = _FakeDisplay()
    display.add(_FakeWindow(81, title="目标", width=0, height=10))
    scanner = _scanner(display)

    assert scanner.capture_window(81) is None
    assert scanner.last_capture_error() == CaptureErrorReason.EMPTY_RECT

    def broken_grab(_display_name, _bbox):
        raise OSError("display gone")

    failing = _scanner(display, grab=broken_grab)
    assert failing.capture_screen_region(0, 0, 10, 10) is None
    assert failing.last_capture_error() == CaptureErrorReason.GRAB_FAILED


def test_capture_screen_region_records_metadata_and_bbox() -> None:
    display = _FakeDisplay()
    scanner = _scanner(display)

    assert scanner.capture_screen_region(5, 6, 7, 8) == b"png"
    assert scanner._grab_calls == [(":99", (5, 6, 12, 14))]
    assert scanner.last_capture_metadata() == {
        "origin_x": 5,
        "origin_y": 6,
        "window_x": 5,
        "window_y": 6,
        "offset_x": 0,
        "offset_y": 0,
        "width": 7,
        "height": 8,
    }
