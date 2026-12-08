"""Cover animated panels and choosing a foreground window for calibration."""

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import Qt, QVariantAnimation
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop.shell.main_window import MainWindow
from smartaccess.desktop.shell.navigation import NavigationList
from smartaccess.desktop.shell.theme import PRIMARY_SOFT, build_qss
from smartaccess.desktop.widgets.window_picker import ForegroundWindowPicker, WindowScanner
from smartaccess.runtime.application.ports import WindowInfo
from smartaccess.shared.config.settings import AppSettings


def test_navigation_highlight_slides_and_retargets():
    app = QApplication.instance() or QApplication([])
    navigation = NavigationList()
    navigation.setStyleSheet(build_qss())
    navigation.addItems(["设备接入", "工作流设计", "运行监控", "数据采集"])
    navigation.resize(200, 300)
    navigation.setCurrentRow(0)
    navigation.show()
    app.processEvents()
    try:
        start = navigation.visualItemRect(navigation.item(0))
        target = navigation.visualItemRect(navigation.item(3))
        navigation.setCurrentRow(3)
        navigation._slide.setCurrentTime(75)
        midway = navigation._selection_top
        assert start.top() < midway < target.top()
        painted = navigation.viewport().grab().toImage()
        assert painted.pixelColor(target.right() - 12, midway + 12) == QColor(PRIMARY_SOFT)
        navigation.setCurrentRow(1)
        assert navigation._slide.startValue() == midway
        navigation._slide.setCurrentTime(navigation._slide.duration())
        assert navigation._selection_top == navigation.visualItemRect(navigation.item(1)).top()
    finally:
        navigation.close()


def test_sidebar_reverses_animation_and_persists_toggle(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = MainWindow(AppSettings(workspace_dir=tmp_path))
    window._quitting = True
    window.show()
    try:
        assert window._nav_panel.width() == 200
        panel_slide = window._nav_panel.findChild(QVariantAnimation)
        window._nav_toggle.setChecked(False)
        panel_slide.setCurrentTime(60)
        app.processEvents()
        assert 0 < window._nav_panel.width() < 200
        window._nav_toggle.setChecked(True)
        panel_slide.setCurrentTime(panel_slide.duration())
        app.processEvents()
        assert window._nav_panel.width() == 200
        assert window._nav_panel.isVisible()
        window._nav_toggle.setChecked(False)
        window._right_toggle.setChecked(True)
        window._save_window_state()
        right_slide = window._right_panel.findChild(QVariantAnimation)
        panel_slide.setCurrentTime(panel_slide.duration())
        right_slide.setCurrentTime(right_slide.duration())
        app.processEvents()
        assert window._nav_panel.isHidden()
        assert window._right_panel.width() == 260
        restored = MainWindow(AppSettings(workspace_dir=tmp_path))
        assert restored._nav_panel.isHidden()
        assert not restored._right_panel.isHidden()
        assert restored._right_panel.maximumWidth() == 260
    finally:
        window.close()
        app.processEvents()


def test_chosen_foreground_window_populates_calibration(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = AppSettings(workspace_dir=tmp_path, automation_provider="stub", ocr_mode="stub")
    facade = build_runtime_facade(settings)
    monkeypatch.setattr(
        facade, "discover_windows",
        lambda: [WindowInfo(title="Simulator", hwnd=91, width=420, height=280)],
    )
    window = MainWindow(settings, facade)
    window._quitting = True
    window.show()
    page = window._stack.currentWidget()
    foreground = 91
    monkeypatch.setattr(WindowScanner, "foreground_handle", staticmethod(lambda: foreground))
    monkeypatch.setattr(WindowScanner, "external_window", staticmethod(
        lambda hwnd: ("Simulator", (100, 150, 420, 280)) if hwnd == 91 else None,
    ))
    picker = ForegroundWindowPicker(page)
    page._window_picker = picker
    picker.finished.connect(page._finish_window_pick)
    try:
        page._window_filter.setText("hide all")
        picker.begin()
        assert picker._choose.isEnabled()
        assert picker._outline.windowFlags() & Qt.WindowType.WindowTransparentForInput
        # Clicking the confirmation takes focus, but must keep the external target.
        foreground = int(picker.winId())
        picker._choose.click()
        assert page._selected_hwnd == 91
        assert page._title_contains.text() == "Simulator"
        assert page._capture_btn.isEnabled()
        assert not page._windows.currentItem().isHidden()
        assert page._window_picker is None
    finally:
        window.close()
        app.processEvents()
