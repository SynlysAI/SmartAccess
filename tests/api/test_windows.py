"""窗口扫描与截图端点测试。"""

from __future__ import annotations

import base64

from fastapi.testclient import TestClient

from smartaccess.runtime.application.ports import CaptureOutcome

from .test_shell import FakeShell


def test_list_windows_marks_stub(auth: TestClient) -> None:
    windows = auth.get("/api/windows").json()
    assert len(windows) == 1
    assert windows[0]["stub"] is True
    assert "title" in windows[0]


def test_capture_in_stub_mode_reports_stub(auth: TestClient) -> None:
    data = auth.post("/api/windows/capture", json={"hwnds": [1]}).json()
    assert data["stub"] is True
    assert data["png_base64"] is None
    assert data["error"] == ""


def test_capture_returns_png_and_reactivates_window(app, auth: TestClient, facade) -> None:
    class _Provider:
        is_stub = False

        def discover_windows(self):
            return []

        def capture_window_detailed(self, hwnd: int) -> CaptureOutcome:
            return CaptureOutcome(png=b"png-bytes", metadata={"width": 3, "height": 4})

    facade._automation = _Provider()  # noqa: SLF001 - 测试替换提供者
    fake = FakeShell()
    app.state.shell = fake
    data = auth.post("/api/windows/capture", json={"hwnds": [7]}).json()
    assert base64.b64decode(data["png_base64"]) == b"png-bytes"
    assert data["metadata"]["width"] == 3
    assert data["mode"] == "window"
    assert ("activate", None) in fake.calls


def test_capture_reports_provider_error(auth: TestClient, facade) -> None:
    class _Provider:
        is_stub = False

        def discover_windows(self):
            return []

        def capture_window_detailed(self, hwnd: int) -> CaptureOutcome:
            return CaptureOutcome(png=None, error="GDI_FAILED")

    facade._automation = _Provider()  # noqa: SLF001
    data = auth.post("/api/windows/capture", json={"hwnds": [7]}).json()
    assert data["png_base64"] is None
    assert data["error"] == "GDI_FAILED"


def test_capture_requires_hwnds(auth: TestClient) -> None:
    assert auth.post("/api/windows/capture", json={"hwnds": []}).status_code == 422
