"""真实 X11 显示上的端到端探测（可选）。

需要窗口管理器与 DISPLAY；用 ``SMARTACCESS_X11_TESTS=1`` 开启::

    SMARTACCESS_X11_TESTS=1 pytest tests/runtime/test_x11_integration.py
"""

from __future__ import annotations

import io
import os
import time

import pytest

from Xlib import X, display as xdisplay

from smartaccess.runtime.adapters.x11_window_scanner import X11WindowScanner

pytestmark = [
    pytest.mark.x11,
    pytest.mark.skipif(
        not os.environ.get("SMARTACCESS_X11_TESTS"),
        reason="需要真实 X 显示：设置 SMARTACCESS_X11_TESTS=1 后运行",
    ),
]

TITLE = "SmartAccess X11 Probe 窗口"


def test_scan_and_capture_a_real_managed_window() -> None:
    from PIL import Image

    display = xdisplay.Display()
    screen = display.screen()
    window = screen.root.create_window(
        100,
        100,
        320,
        240,
        0,
        screen.root_depth,
        window_class=X.InputOutput,
        event_mask=X.ExposureMask | X.StructureNotifyMask,
    )
    window.set_wm_class("smartaccess-probe", "SmartAccessProbe")
    window.change_property(
        display.intern_atom("_NET_WM_NAME"),
        display.intern_atom("UTF8_STRING"),
        8,
        TITLE.encode("utf-8"),
    )
    window.map()
    display.sync()
    try:
        scanner = X11WindowScanner()
        found = None
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline and found is None:
            matches = scanner.scan(title_equals=TITLE)
            found = matches[0] if matches else None
            if found is None:
                time.sleep(0.2)
        assert found is not None, "窗口管理器未在 8 秒内登记探测窗口"

        assert (found.width, found.height) == (320, 240)
        geometry = scanner.geometry(found.hwnd)
        width, height = geometry[2], geometry[3]
        assert (width, height) == (320, 240)

        data = scanner.capture_window(found.hwnd)
        assert data, scanner.last_capture_error()
        image = Image.open(io.BytesIO(data))
        assert image.size == (320, 240)
        assert scanner.last_capture_metadata()["width"] == 320
        assert scanner.is_viewable(found.hwnd)
        assert scanner.window_exists(found.hwnd)
    finally:
        window.destroy()
        display.sync()
        display.close()
