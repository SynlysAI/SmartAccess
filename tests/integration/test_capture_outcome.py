"""截图结构化返回测试。"""

from __future__ import annotations

from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.adapters import window_scanner
from smartaccess.shared.config.settings import AppSettings


def test_stub_provider_marks_outcome_as_stub(tmp_path: Path) -> None:
    # 该测试验证 stub provider 本身的行为，需显式指定；默认已是真实自动化
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path, automation_provider="stub"))
    single = facade.capture_window_detailed(101)
    joined = facade.capture_windows_detailed([101, 102])
    assert single.stub is True and single.png is None and single.error == ""
    assert joined.stub is True and joined.png is None


def test_window_scanner_outcome_carries_metadata(monkeypatch) -> None:
    monkeypatch.setattr(window_scanner, "capture_window", lambda hwnd: b"png-bytes")
    monkeypatch.setattr(
        window_scanner,
        "capture_metadata",
        lambda: {"origin_x": 3, "origin_y": 4, "width": 10, "height": 20},
    )
    outcome = window_scanner.capture_window_detailed(1)
    assert outcome.png == b"png-bytes"
    assert outcome.metadata["width"] == 10
    assert outcome.error == ""


def test_window_scanner_outcome_reports_error(monkeypatch) -> None:
    monkeypatch.setattr(window_scanner, "capture_windows", lambda hwnds: None)
    monkeypatch.setattr(
        window_scanner, "capture_error_reason", lambda: "GDI_FAILED"
    )
    outcome = window_scanner.capture_windows_detailed([1])
    assert outcome.png is None
    assert outcome.error == "GDI_FAILED"
