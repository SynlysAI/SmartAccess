"""自动化提供者的平台分派与门面委托。"""

from __future__ import annotations

import logging
import platform

import pytest

from smartaccess.bootstrap import runtime as bootstrap_runtime
from smartaccess.runtime.adapters.desktop_automation_base import DesktopAutomationBase
from smartaccess.runtime.adapters import StubAutomationProvider
from smartaccess.runtime.adapters import x11_automation
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.shared.config.settings import AppSettings


@pytest.fixture
def smartaccess_log() -> "list[str]":
    """直接挂在 smartaccess logger 上的捕获器（logger 可能 propagate=False）。"""

    records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record.getMessage())

    handler = _Capture(level=logging.INFO)
    logger = logging.getLogger("smartaccess")
    logger.addHandler(handler)
    old_level = logger.level
    logger.setLevel(logging.INFO)
    yield records
    logger.removeHandler(handler)
    logger.setLevel(old_level)


def _settings(provider: str) -> AppSettings:
    return AppSettings(automation_provider=provider)


def test_real_on_linux_with_display_uses_x11(monkeypatch) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(x11_automation, "X11WindowScanner", lambda display_name: _NullScanner())

    provider = bootstrap_runtime._build_automation(_settings("real"))

    assert type(provider).__name__ == "X11AutomationProvider"
    assert isinstance(provider, DesktopAutomationBase)


def test_explicit_x11_on_other_platform_falls_back_to_stub(monkeypatch) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.delenv("DISPLAY", raising=False)

    provider = bootstrap_runtime._build_automation(_settings("x11"))

    assert isinstance(provider, StubAutomationProvider)


def test_win32_on_non_windows_falls_back_to_stub_without_traceback(monkeypatch, smartaccess_log) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Linux")

    provider = bootstrap_runtime._build_automation(_settings("win32"))

    assert isinstance(provider, StubAutomationProvider)
    assert any("仅限 Windows" in line for line in smartaccess_log)


def test_x11_dependency_failure_falls_back_to_stub_with_reason(monkeypatch, smartaccess_log) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Linux")

    class _Broken:
        def __init__(self) -> None:
            raise RuntimeError("无法连接 X 显示 :0")

    monkeypatch.setattr(x11_automation, "X11AutomationProvider", _Broken)

    provider = bootstrap_runtime._build_automation(_settings("real"))

    assert isinstance(provider, StubAutomationProvider)
    assert any("X11 自动化初始化失败" in line for line in smartaccess_log)
    assert any("python-xlib" in line for line in smartaccess_log)


class _NullScanner:
    """不触碰 X 的扫描器替身。"""

    display_name = ":99"

    def scan(self, **_kwargs):
        return []

    def window_exists(self, _wid):
        return False

    def is_viewable(self, _wid):
        return False

    def geometry(self, _wid):
        return None

    def activate(self, _wid, **_kwargs):
        return False

    def capture_window(self, _wid, **_kwargs):
        return None

    def capture_windows(self, _wids, **_kwargs):
        return None

    def capture_screen_region(self, _x, _y, _w, _h):
        return None

    def last_capture_metadata(self):
        return {}

    def last_capture_error(self):
        return ""


def test_stub_provider_is_default_for_unknown_values(monkeypatch) -> None:
    monkeypatch.setattr(platform, "system", lambda: "Linux")

    assert isinstance(bootstrap_runtime._build_automation(_settings("bogus")), StubAutomationProvider)
    assert isinstance(bootstrap_runtime._build_automation(_settings("stub")), StubAutomationProvider)


def test_stub_provider_reports_empty_capture_state() -> None:
    stub = StubAutomationProvider()

    assert stub.last_capture_metadata() == {}
    assert stub.last_capture_error() == ""


class _RecordingAutomation:
    def last_capture_metadata(self):
        return {"origin_x": 1, "origin_y": 2, "offset_x": 0, "offset_y": 0, "width": 3, "height": 4}

    def last_capture_error(self):
        return "窗口无法显示"


class _LegacyAutomation:
    """没有 last_capture_* 方法的旧提供者。"""


def test_facade_delegates_capture_state_to_current_provider() -> None:
    facade = object.__new__(RuntimeFacade)
    facade._automation = _RecordingAutomation()

    assert facade.capture_metadata() == {
        "origin_x": 1,
        "origin_y": 2,
        "offset_x": 0,
        "offset_y": 0,
        "width": 3,
        "height": 4,
    }
    assert facade.capture_error_reason() == "窗口无法显示"


def test_facade_tolerates_providers_without_capture_state() -> None:
    facade = object.__new__(RuntimeFacade)
    facade._automation = _LegacyAutomation()

    assert facade.capture_metadata() == {}
    assert facade.capture_error_reason() == ""


@pytest.mark.parametrize("value", ["real", "x11", "win32", "stub"])
def test_supported_backends_are_declared(value: str) -> None:
    assert value in bootstrap_runtime.AUTOMATION_BACKENDS
