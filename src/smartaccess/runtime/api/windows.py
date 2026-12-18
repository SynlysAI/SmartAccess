"""窗口扫描与截图端点。"""

from __future__ import annotations

import base64

from fastapi import APIRouter, Request

from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import CaptureRequest

router = APIRouter(prefix="/api")


@router.get("/windows")
def list_windows(request: Request) -> list[dict]:
    """扫描可接入窗口；模拟模式下每项标记 stub。"""

    facade = get_facade(request)
    stub = facade.automation_is_stub()
    return [
        {
            "title": window.title,
            "hwnd": window.hwnd,
            "width": window.width,
            "height": window.height,
            "matched": window.matched,
            "stub": stub,
        }
        for window in facade.discover_windows()
    ]


@router.post("/windows/capture")
def capture(payload: CaptureRequest, request: Request) -> dict:
    """按句柄截图；多窗口时取屏幕联合区域。截图成功后把主窗口拉回前台。"""

    facade = get_facade(request)
    hwnds = list(dict.fromkeys(payload.hwnds))
    if len(hwnds) > 1:
        outcome = facade.capture_windows_detailed(hwnds)
        mode = "screen_canvas"
    else:
        outcome = facade.capture_window_detailed(hwnds[0])
        mode = "window"
    shell = request.app.state.shell
    if shell is not None and outcome.png is not None:
        shell.activate_window()
    return {
        "png_base64": base64.b64encode(outcome.png).decode("ascii") if outcome.png else None,
        "metadata": outcome.metadata,
        "mode": mode,
        "window_count": len(hwnds),
        "stub": outcome.stub,
        "error": outcome.error,
    }
