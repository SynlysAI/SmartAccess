"""DesktopAutomationBase 的坐标数学与动作分发（用假钩子，不触碰真实桌面）。"""

from __future__ import annotations

import pytest

from smartaccess.runtime.adapters.desktop_automation_base import DesktopAutomationBase
from smartaccess.runtime.application.ports import WindowInfo
from smartaccess.shared.contracts.anchors import AnchorsContract


class _RecordingProvider(DesktopAutomationBase):
    """记录所有钩子调用的最小子类。"""

    def __init__(self, *, window=(100, 50, 800, 600), found: int | None = 7) -> None:
        super().__init__()
        self.window_rect = window
        self.found = found
        self.clicks: list[tuple[int, int, int]] = []
        self.typed: list[str] = []
        self.hotkeys: list[str] = []
        self.focused = 0
        self.region_captures: list[tuple[int, int, int, int]] = []

    def _find_hwnd(self, title_contains):
        return self.found

    def _window_alive(self, hwnd):
        return hwnd is not None

    def _focus_interaction_window(self):
        self.focused += 1
        return self._hwnd

    def _restore_and_focus_window(self, hwnd):
        self.focused += 1

    def _capture_real_window(self, hwnd):
        return b"png"

    def _capture_real_windows(self, hwnds):
        return b"png-multi"

    def _capture_screen_region(self, x, y, width, height):
        self.region_captures.append((x, y, width, height))
        return b"png-region"

    def _window_size(self):
        return self.window_rect[2], self.window_rect[3]

    def _window_origin(self):
        return self.window_rect[0], self.window_rect[1]

    def _click_at(self, screen_x, screen_y, count):
        self.clicks.append((screen_x, screen_y, count))

    def _type_text(self, text):
        self.typed.append(text)

    def _hotkey(self, value):
        self.hotkeys.append(value)


def _profile(signature_extra: dict | None = None, *, with_size: bool = True) -> AnchorsContract:
    signature = {
        "title_contains": "Target App",
        **(signature_extra or {}),
    }
    if with_size and "screenshot_size" not in signature:
        signature["screenshot_size"] = {"width": 800, "height": 600}
    return AnchorsContract.model_validate(
        {
            "profile_id": "p",
            "window_signature": signature,
            "anchors": [
                {
                    "id": "button",
                    "action_region": {
                        "pixel": {"x": 400, "y": 300, "width": 100, "height": 50},
                        "normalized": {"x": 0.5, "y": 0.5, "width": 0.125, "height": 0.0833},
                    },
                    "supported_actions": ["click"],
                }
            ],
        }
    )


def test_window_mode_click_adds_window_origin_and_subtracts_capture_offset() -> None:
    provider = _RecordingProvider(window=(100, 50, 800, 600))
    provider.configure_profile(_profile({"capture_origin_x": 8, "capture_origin_y": 31}))

    provider.run_action("click", "button", None)

    # 归一化坐标换算的中心 (450, 324.99) + 窗口原点 (100, 50) - 校准偏移 (8, 31)
    assert provider.clicks == [(542, 343, 1)]
    assert provider.focused == 1


def test_window_mode_click_is_clamped_to_reference_size() -> None:
    profile = _profile()
    anchor = profile.anchors[0]
    pixel = anchor.action_region.pixel.model_copy(update={"x": 780, "y": 580})
    normalized = anchor.action_region.normalized.model_copy(update={"x": 0.975, "y": 0.9667})
    region = anchor.action_region.model_copy(update={"pixel": pixel, "normalized": normalized})
    drifted = anchor.model_copy(update={"action_region": region})
    provider = _RecordingProvider(window=(0, 0, 800, 600))
    provider._profile = profile
    provider._view = None

    provider._click_anchor(drifted)

    # 中心 (830, 620) 超出 800×600 画布，钳制到最后一像素
    assert provider.clicks == [(799, 599, 1)]


def test_double_click_passes_count_to_hook() -> None:
    provider = _RecordingProvider()
    provider.configure_profile(_profile())

    provider.run_action("double_click", "button", None)

    assert provider.clicks[-1][2] == 2


def test_screen_canvas_click_uses_saved_screen_origin_without_focusing() -> None:
    provider = _RecordingProvider()
    provider.configure_profile(
        _profile(
            {
                "capture_mode": "screen_canvas",
                "capture_screen_origin_x": 120,
                "capture_screen_origin_y": 80,
            }
        )
    )

    provider.run_action("click", "button", None)

    assert provider.clicks == [(120 + 450, 80 + 325, 1)]
    assert provider.focused == 0


def test_screenshot_prefers_screen_canvas_region() -> None:
    provider = _RecordingProvider()
    provider.configure_profile(
        _profile({"capture_mode": "screen_canvas", "capture_screen_origin_x": 10, "capture_screen_origin_y": 20})
    )
    provider.focused = 0

    assert provider.screenshot("label") == b"png-region"
    assert provider.region_captures == [(10, 20, 800, 600)]
    assert provider.focused == 0


def test_screenshot_without_window_returns_empty_bytes() -> None:
    provider = _RecordingProvider(found=None)
    provider.configure_profile(_profile())

    assert provider.screenshot("label") == b""


def test_reference_size_uses_signature_capture_size_when_present() -> None:
    provider = _RecordingProvider(window=(0, 0, 1024, 768))
    provider.configure_profile(_profile({"screenshot_size": {"width": 640, "height": 480}}))

    assert provider._capture_reference_size() == (640, 480)


def test_reference_size_falls_back_to_live_window_size_without_calibration_size() -> None:
    provider = _RecordingProvider(window=(0, 0, 1024, 768))
    provider.configure_profile(_profile(with_size=False))

    assert provider._capture_reference_size() == (1024, 768)


def test_dispatch_handles_type_hotkey_enter_and_wait() -> None:
    provider = _RecordingProvider()
    provider.configure_profile(_profile())

    assert provider.run_action("type", None, "RSI").ok
    assert provider.run_action("hotkey", None, "ctrl+a").ok
    assert provider.run_action("press_enter", None, None).ok
    assert provider.run_action("wait", None, 0).ok

    assert provider.typed == ["RSI"]
    assert provider.hotkeys == ["ctrl+a", "enter"]


def test_dispatch_rejects_unknown_action_and_missing_anchor() -> None:
    provider = _RecordingProvider()
    provider.configure_profile(_profile())

    unknown = provider.run_action("drag", "button", None)
    missing = provider.run_action("click", "nope", None)

    assert not unknown.ok and "不支持的动作" in unknown.detail
    assert not missing.ok and "未找到锚点" in missing.detail
    assert provider.clicks == []


def test_discover_windows_maps_scanner_results() -> None:
    class _Scanner:
        def scan(self):
            return [WindowInfo(title="A", hwnd=1, width=10, height=20)]

    provider = _RecordingProvider()
    provider._scanner = _Scanner()

    windows = provider.discover_windows()

    assert [(w.title, w.hwnd, w.matched) for w in windows] == [("A", 1, True)]


def test_default_last_capture_accessors_are_empty() -> None:
    assert DesktopAutomationBase.last_capture_metadata(None) == {}
    assert DesktopAutomationBase.last_capture_error(None) == ""


def test_abstract_hooks_raise_not_implemented() -> None:
    provider = DesktopAutomationBase()

    with pytest.raises(NotImplementedError):
        provider._find_hwnd(None)
