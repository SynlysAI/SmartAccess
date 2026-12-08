"""Recording an instrument adds editable steps and keeps its existing anchors."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QMessageBox

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop.pages.calibration_page import CalibrationPage
from smartaccess.desktop.pages.workflow_page import WorkflowPage
from smartaccess.runtime.adapters.window_click_recorder import RecordedClick
from smartaccess.runtime.adapters.window_scanner import WindowScanner
from smartaccess.runtime.application.ports import WindowInfo
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts.anchors import RecordedWindowLayout


def test_recording_dialog_adds_edits_to_workflow(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path, automation_provider="stub"))
    profile = facade.create_calibration(
        device_id="教学-本地-STMBJ-01",
        title_contains="STM 模拟窗口",
        capture_width=400,
        capture_height=300,
        anchors=[{
            "id": "record",
            "action_region": {
                "pixel": {"x": 85, "y": 85, "width": 30, "height": 30},
                "normalized": {"x": 85 / 400, "y": 85 / 300, "width": 30 / 400, "height": 30 / 300},
            },
        }],
    )
    page = WorkflowPage(facade)
    page._new_workflow()
    page._steps.insert_wait(0)
    recorder = SimpleNamespace(
        profile=profile, window=SimpleNamespace(title="STM 模拟窗口", hwnd=1001), window_open=True,
        issue="", clicks=[], size=(400, 300),
        layout=RecordedWindowLayout(width=400, height=300, dpi=96),
        double_click_seconds=0.5, double_click_distance=(2, 2),
    )
    started = []
    stopped = []
    recorder.start = lambda: started.append(True)
    recorder.stop = lambda: stopped.append(True)
    monkeypatch.setattr(
        "smartaccess.desktop.pages.workflow_page.WindowClickRecorder", lambda _: recorder,
    )
    monkeypatch.setattr(WindowScanner, "external_window", lambda hwnd: ("STM 模拟窗口", (50, 50, 400, 300)))

    page._record_actions()
    app.processEvents()
    assert started
    page._recording.reject()
    assert stopped and page._recording is None
    assert len(page._steps.rows()) == 1
    assert facade.get_instrument(profile.profile_id) is profile

    page._record_actions()
    app.processEvents()
    dialog = page._recording
    recorder.issue = "窗口尺寸、缩放或画布位置已改变，恢复后继续"
    dialog._refresh()
    assert "录制已暂停" in dialog._status.text()
    assert dialog._timer.isActive() and stopped == [True]
    recorder.issue = ""
    recorder.clicks.extend([
        RecordedClick(100, 100, 1.0, 1.1, (150, 150)),
        RecordedClick(212, 148, 3.0, 3.1),
    ])
    dialog._refresh()
    assert "单击" in dialog._steps.item(2).text()
    recorder.clicks.append(RecordedClick(212, 148, 3.25, 3.3, (262, 198)))
    dialog._refresh()
    assert dialog._status.text() == "正在录制"
    assert dialog._outline.isVisible() and dialog._marker is not None
    assert [dialog._steps.item(i).text().strip() for i in range(dialog._steps.count())] == [
        "01  单击 · record", "等待 1.9 秒", "02  双击 · 新锚点 (212, 148)",
    ]
    dialog._finish.click()
    assert page._recording is None
    assert stopped == [True, True]
    rows = page._steps.rows()
    assert [row.action for row in rows] == ["wait", "click", "double_click"]
    assert [row.anchor_id for row in rows[1:]] == ["record", "recorded_001"]
    assert [row.wait_seconds for row in rows[1:]] == [1.9, 0.0]
    page._save()

    reloaded = build_runtime_facade(AppSettings(workspace_dir=tmp_path))
    assert reloaded.list_workflows()[0].steps[-1].anchor_id == "recorded_001"
    assert reloaded.list_workflows()[0].steps[-1].recorded_layout == recorder.layout
    updated = reloaded.get_instrument(profile.profile_id)
    assert [a.id for a in updated.view_map()["main"].anchors] == ["record", "recorded_001"]
    assert updated.anchor_map()["recorded_001"].action_region.pixel.x == 212


def test_device_can_be_saved_published_and_recorded_without_anchors(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = AppSettings(workspace_dir=tmp_path, ocr_mode="stub", device_id="local-pc")
    facade = build_runtime_facade(settings)
    monkeypatch.setattr(
        facade, "discover_windows",
        lambda: [WindowInfo(title="STM 模拟窗口", hwnd=91, width=400, height=300)],
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    published = []
    monkeypatch.setattr(facade.providers()["platform"], "sync_device", published.append)
    page = CalibrationPage(facade)
    device_id = "教学-本地-STMBJ-01"
    page._device_id.setText(device_id)
    page._windows.setCurrentRow(0)
    page._save()
    page._sync_to_platform()

    profile = facade.get_instrument(device_id)
    assert profile.view_map()["main"].anchors == []
    assert profile.window_signature.title_contains == "STM 模拟窗口"
    assert build_runtime_facade(settings).get_instrument(device_id).anchors == []
    expected_device = {
        "device_id": device_id, "node_id": "local-pc", "name": device_id, "window_title": "STM 模拟窗口",
    }
    assert len(published) == 1
    assert {key: published[0][key] for key in expected_device} == expected_device
    assert published[0]["anchors"]["views"][0]["anchors"] == []
    assert published[0]["anchors_revision"].startswith("sha256:")

    work = WorkflowPage(facade)
    assert work._anchor_profile.currentData() == device_id
    work._append_recording(SimpleNamespace(
        profile=profile, clicks=[RecordedClick(125, 80, 1.0, 1.1)], size=(400, 300),
        layout=RecordedWindowLayout(width=400, height=300, dpi=96),
        double_click_seconds=0.5, double_click_distance=(2, 2),
    ))
    assert work._steps.rows()[0].anchor_id == "recorded_001"
    assert [anchor.id for anchor in facade.get_instrument(device_id).anchors] == ["recorded_001"]

    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _, title, message: warnings.append(title))
    page._save()
    assert warnings == ["设备配置已更新"]
    assert [anchor.id for anchor in facade.get_instrument(device_id).anchors] == ["recorded_001"]
