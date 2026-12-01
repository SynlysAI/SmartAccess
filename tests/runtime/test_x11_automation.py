"""X11AutomationProvider：热键映射、xdotool 参数与缺依赖降级（注入 runner，不执行真实输入）。"""

from __future__ import annotations

import subprocess

import pytest

from smartaccess.runtime.adapters.x11_automation import (
    X11AutomationProvider,
    hotkey_to_keysyms,
)
from smartaccess.runtime.application.ports import WindowInfo
from smartaccess.shared.contracts.anchors import AnchorsContract


class _FakeScanner:
    def __init__(self, *, rect=(100, 50, 800, 600), found: int | None = 7) -> None:
        self.rect = rect
        self.found = found
        self.activated: list[int] = []

    @property
    def display_name(self):
        return ":99"

    def scan(self):
        if not self.found:
            return []
        return [WindowInfo(title="飞书", hwnd=self.found, width=800, height=600, matched=True)]

    def scan_contains(self, _title):
        return self.scan()

    def scan_equals(self, _title):
        return self.scan()

    def window_exists(self, _wid):
        return True

    def is_viewable(self, _wid):
        return True

    def geometry(self, _wid):
        return self.rect

    def activate(self, wid, **_kwargs):
        self.activated.append(wid)
        return True

    def capture_window(self, _wid):
        return b"png"

    def capture_windows(self, _wids):
        return b"png-multi"

    def capture_screen_region(self, _x, _y, _w, _h):
        return b"png-region"

    def last_capture_metadata(self):
        return {"origin_x": 100, "origin_y": 50, "width": 800, "height": 600}

    def last_capture_error(self):
        return ""


class _FakeRunner:
    def __init__(self, returncode: int = 0, stderr: str = "") -> None:
        self.calls: list[tuple[str, ...]] = []
        self.returncode = returncode
        self.stderr = stderr

    def __call__(self, argv):
        self.calls.append(tuple(argv))
        return subprocess.CompletedProcess(args=argv, returncode=self.returncode, stdout="", stderr=self.stderr)


def _profile() -> AnchorsContract:
    return AnchorsContract.model_validate(
        {
            "profile_id": "feishu",
            "window_signature": {
                "title_contains": "飞书",
                "screenshot_size": {"width": 800, "height": 600},
            },
            "anchors": [
                {
                    "id": "search_box",
                    "action_region": {
                        "pixel": {"x": 0, "y": 0, "width": 200, "height": 40},
                        "normalized": {"x": 0.0, "y": 0.0, "width": 0.25, "height": 0.0667},
                    },
                    "supported_actions": ["click"],
                }
            ],
        }
    )


def _provider(runner=None, *, xdotool="xdotool", scanner=None) -> X11AutomationProvider:
    return X11AutomationProvider(
        ":99",
        scanner=scanner or _FakeScanner(),
        runner=runner,
        xdotool=xdotool,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("ctrl+a", ["ctrl", "a"]),
        ("Control+Shift+T", ["ctrl", "shift", "t"]),
        ("enter", ["Return"]),
        ("alt+tab", ["alt", "Tab"]),
        ("esc", ["Escape"]),
        ("f5", ["F5"]),
        ("ctrl, s", ["ctrl", "s"]),
    ],
)
def test_hotkey_to_keysyms_maps_common_keys(value: str, expected: list[str]) -> None:
    assert hotkey_to_keysyms(value) == expected


@pytest.mark.parametrize("value", ["", "hyper+x"])
def test_hotkey_to_keysyms_rejects_unknown_or_empty(value: str) -> None:
    with pytest.raises(ValueError):
        hotkey_to_keysyms(value)


def test_hotkey_to_keysyms_ignores_empty_modifier_segments() -> None:
    assert hotkey_to_keysyms("ctrl+") == ["ctrl"]


def test_click_uses_window_origin_and_center_then_presses_once() -> None:
    runner = _FakeRunner()
    provider = _provider(runner)
    provider.configure_profile(_profile())

    outcome = provider.run_action("click", "search_box", None)

    assert outcome.ok
    assert runner.calls == [("mousemove", "--sync", "200", "70", "click", "--repeat", "1", "--delay", "80", "1")]
    # 窗口模式下输入前先激活目标窗口
    assert provider._scanner.activated == [7]


def test_type_and_press_enter_go_through_xdotool() -> None:
    runner = _FakeRunner()
    provider = _provider(runner)
    provider.configure_profile(_profile())
    runner.calls.clear()
    provider._scanner.activated.clear()

    assert provider.run_action("type", None, "RSI 站端").ok
    assert provider.run_action("press_enter", None, None).ok

    assert runner.calls == [
        ("type", "--delay", "20", "--clearmodifiers", "--", "RSI 站端"),
        ("key", "--clearmodifiers", "Return"),
    ]


def test_missing_xdotool_disables_input_but_keeps_capture() -> None:
    provider = _provider(xdotool="")
    provider.configure_profile(_profile())

    outcome = provider.run_action("type", None, "hello")

    assert provider.input_available is False
    assert not outcome.ok and "xdotool 未安装" in outcome.detail
    assert provider.capture_window(7) == b"png"
    assert provider.last_capture_metadata()["width"] == 800


def test_xdotool_failure_is_reported_as_action_error() -> None:
    provider = _provider(_FakeRunner(returncode=1, stderr="XGetInputFocus failed"))
    provider.configure_profile(_profile())

    outcome = provider.run_action("hotkey", None, "ctrl+a")

    assert not outcome.ok and "XGetInputFocus failed" in outcome.detail


def test_unknown_hotkey_is_reported_as_action_error() -> None:
    provider = _provider(_FakeRunner())
    provider.configure_profile(_profile())

    outcome = provider.run_action("hotkey", None, "hyper+x")

    assert not outcome.ok and "不支持的热键" in outcome.detail


def test_window_lookup_uses_title_contains_and_reports_not_present_when_missing() -> None:
    provider = _provider(_FakeRunner(), scanner=_FakeScanner(found=None))
    provider.configure_profile(_profile())

    assert provider.window_present("飞书") is False
    assert provider._window_alive(None) is False


def test_discover_windows_and_screenshot_delegate_to_scanner() -> None:
    provider = _provider(_FakeRunner())
    provider.configure_profile(_profile())

    assert [w.hwnd for w in provider.discover_windows()] == [7]
    assert provider.screenshot("label") == b"png"
    assert provider.capture_windows([7, 8]) == b"png-multi"
    assert provider.last_capture_error() == ""
