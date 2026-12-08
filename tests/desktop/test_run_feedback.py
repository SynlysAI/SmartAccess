"""Workflow events reach the floating card and stopping during preview prevents input."""

from __future__ import annotations

import time

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop.shell.main_window import MainWindow
from smartaccess.runtime.application.ports import ActionOutcome, ClickTarget
from smartaccess.runtime.domain.run_session import RunSessionStatus
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts.workflow import WorkflowContract, WorkflowMetadata, WorkflowStep

DEVICE_ID = "厦大-2236实验室-STMBJ教学-01"


def _until(app, predicate):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    pytest.fail("Timed out waiting for the desktop workflow")


@pytest.mark.parametrize("mode", ["highlight", "dim", "swarm"])
def test_local_run_feedback_and_stop_during_preview(tmp_path, monkeypatch, mode) -> None:
    app = QApplication.instance() or QApplication([])
    settings = AppSettings(workspace_dir=tmp_path, automation_provider="stub", ocr_mode="stub")
    facade = build_runtime_facade(settings)
    facade.create_calibration(
        device_id=DEVICE_ID,
        title_contains="ElectroChem Console",
        capture_width=640,
        capture_height=480,
        anchors=[
            {
                "id": "stm03",
                "action_region": {
                    "pixel": {"x": 120, "y": 100, "width": 40, "height": 32},
                    "normalized": {"x": 0.1875, "y": 0.2083, "width": 0.0625, "height": 0.0667},
                },
            },
        ],
    )
    workflow = WorkflowContract(
        metadata=WorkflowMetadata(
            workflow_id="STMBJ 教学记录", author="test", anchor_profile=DEVICE_ID,
            lifecycle_state="Draft",
        ),
        steps=[
            WorkflowStep(id="等粗调", action="wait", wait_seconds=0.2),
            WorkflowStep(id="切换 STM03", action="click", anchor_id="stm03", wait_seconds=0),
        ],
    )
    injected_clicks = []
    screen = app.primaryScreen().geometry()
    center = screen.center()
    target = ClickTarget(center.x(), center.y(), (center.x() - 20, center.y() - 16, 40, 32))

    def mock_click(action, anchor_id, value, feedback):
        feedback(target)
        injected_clicks.append(anchor_id)
        return ActionOutcome(ok=True)

    monkeypatch.setattr(
        facade.providers()["automation"], "run_action_with_click_feedback", mock_click, raising=False
    )
    main = MainWindow(settings, facade)
    failures = []
    monkeypatch.setattr(main, "_notify_run_failed", lambda event, *_: failures.append(event.payload))
    monkeypatch.setattr(
        main._monitoring_page,
        "_ask_manual_confirmation",
        lambda reason: pytest.fail(reason),
    )
    monkeypatch.setattr(
        main._monitoring_page,
        "_show_window_missing_warning",
        lambda payload: pytest.fail(str(payload)),
    )
    feedback = main._run_feedback
    preview = main._click_preview
    combo = main._monitoring_page.click_preview_mode
    combo.setCurrentIndex(combo.findData(mode))

    try:
        run = facade.start_run(workflow)
        assert feedback.isVisible()
        assert feedback._phase.text() == "正在启动"
        _until(app, lambda: feedback._phase.text() == "等待")
        assert "第 1/2 步" in feedback._step.text()
        _until(app, lambda: bool(preview._markers) or bool(failures))
        assert not failures
        assert "第 2/2 步" in feedback._step.text()
        assert injected_clicks == []
        assert all(
            marker.windowFlags() & Qt.WindowType.WindowTransparentForInput
            for marker in preview._markers
        )
        feedback._stop_button.click()
        _until(app, lambda: run.status == RunSessionStatus.CANCELLED)
        _until(app, lambda: feedback._phase.text() == "已停止")
        assert preview._markers == []
        assert injected_clicks == []

        run = facade.start_run(workflow)
        _until(app, lambda: bool(preview._markers) or bool(failures))
        assert not failures
        assert injected_clicks == []
        _until(app, lambda: feedback._phase.text() == "运行完成")
        assert run.status == RunSessionStatus.COMPLETED
        assert preview._markers == []
        assert injected_clicks == ["stm03"]
        assert feedback._progress.value() == 2
    finally:
        main._quitting = True
        main.close()
