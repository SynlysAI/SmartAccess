"""SMARTACCESS_UI 开关解析测试。"""

from __future__ import annotations

from smartaccess.desktop.shell.app import resolve_ui_mode


def test_default_is_qt(monkeypatch) -> None:
    monkeypatch.delenv("SMARTACCESS_UI", raising=False)
    assert resolve_ui_mode() == "qt"


def test_web_mode(monkeypatch) -> None:
    monkeypatch.setenv("SMARTACCESS_UI", "web")
    assert resolve_ui_mode() == "web"


def test_unknown_falls_back_to_qt(monkeypatch) -> None:
    monkeypatch.setenv("SMARTACCESS_UI", "nope")
    assert resolve_ui_mode() == "qt"
