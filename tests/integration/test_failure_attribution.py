"""M0-4：失败归因写进真实运行的 trace。"""

from __future__ import annotations

from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunSessionStatus
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts.workflow import (
    WorkflowContract,
    WorkflowMetadata,
    WorkflowStep,
)

DEVICE_ID = "氟基-2236实验室-元能极片电阻仪-01"


def _facade(tmp_path: Path):
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path))
    facade.create_calibration(
        device_id=DEVICE_ID,
        title_contains="ElectroChem Console",
        capture_width=800,
        capture_height=600,
        anchors=[
            {
                "id": "status_button",
                "action_region": {
                    "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                    "normalized": {"x": 0.01, "y": 0.01, "width": 0.08, "height": 0.03},
                },
                "observe_region": {
                    "pixel": {"x": 120, "y": 10, "width": 120, "height": 32},
                    "normalized": {"x": 0.12, "y": 0.01, "width": 0.12, "height": 0.03},
                },
                "supported_actions": ["click"],
                "vision_mode": "ocr",
            }
        ],
    )
    return facade


def _workflow(expected_text: str, timeout: float = 2.0) -> WorkflowContract:
    return WorkflowContract(
        metadata=WorkflowMetadata(
            workflow_id="wf_attr",
            author="test",
            anchor_profile=DEVICE_ID,
            lifecycle_state="Draft",
        ),
        steps=[
            WorkflowStep(
                id="observe",
                action="ocr",
                anchor_id="status_button",
                expected_text=expected_text,
                match_mode="contains",
                timeout_seconds=timeout,
            )
        ],
    )


def test_ocr_mismatch_is_attributed_to_observation_misread(tmp_path: Path) -> None:
    facade = _facade(tmp_path)
    workflow = facade.save_workflow(_workflow("never-matches"))

    session = facade.start_run(workflow=workflow, background=False)
    record = facade.get_trace(session.session_id)[-1]

    assert session.status == RunSessionStatus.FAILED
    assert record.status == "timeout"
    assert record.actual_text == "Running"
    assert record.failure_class == "observation_misread"


def test_full_classification_is_persisted_and_exposed_without_reinference(
    tmp_path: Path,
) -> None:
    """M-UI：置信度、理由与证据随 trace 落盘；UI 读取的是归因那一刻的结论。"""

    facade = _facade(tmp_path)
    workflow = facade.save_workflow(_workflow("never-matches"))
    session = facade.start_run(workflow=workflow, background=False)

    record = facade.read_trace_records(session.session_id)[-1]
    assert record.failure_class == "observation_misread"
    assert record.failure_confidence == "medium"
    assert "观测到文本" in (record.failure_reason or "")
    assert record.failure_evidence["matched"] is False
    assert record.failure_evidence["actual_text_present"] is True
    assert record.failure_evidence["timeout_seconds"] == 2.0

    # 磁盘回读（内存 trace 不可用时）同样带扩展字段
    facade._run_sessions._traces.clear()
    from_disk = facade.read_trace_records(session.session_id)[-1]
    assert from_disk.failure_confidence == "medium"
    assert from_disk.failure_evidence["status"] == "timeout"

    attributions = facade.failure_attributions(session.session_id)
    assert len(attributions) == 1
    assert attributions[0]["failure_class"] == "observation_misread"
    assert attributions[0]["confidence"] == "medium"
    assert attributions[0]["trace_legacy"] is False


def test_legacy_trace_without_attribution_fields_still_loads() -> None:
    """旧 trace 没有扩展字段：可加载，UI 据此标记为「旧记录，无归因详情」。"""

    from smartaccess.shared.contracts.run_trace import RunTraceRecord

    legacy = (
        '{"timestamp":"2026-01-01T00:00:00Z","session_id":"run_old","workflow_id":"wf",'
        '"step_id":"s1","action":{"type":"click"},"wait_strategy":{"type":"none"},'
        '"status":"failed","failure_class":"ui_drift"}'
    )
    record = RunTraceRecord.model_validate_json(legacy)
    assert record.failure_class == "ui_drift"
    assert record.failure_confidence is None
    assert record.failure_reason is None
    assert record.failure_evidence is None

def test_successful_step_has_no_failure_class(tmp_path: Path) -> None:
    facade = _facade(tmp_path)
    workflow = facade.save_workflow(_workflow("Running"))

    session = facade.start_run(workflow=workflow, background=False)
    record = facade.get_trace(session.session_id)[-1]

    assert session.status == RunSessionStatus.COMPLETED
    assert record.status == "success"
    assert record.failure_class is None


def test_short_timeout_with_empty_read_is_attributed_to_timing(tmp_path: Path) -> None:
    facade = _facade(tmp_path)
    # 让 stub 视觉返回空文本，模拟「没读到内容」
    facade._orchestrator._observer._vision.read_roi_text = lambda **_kwargs: OcrReading(
        roi="status_button", text="", confidence=0.0
    )
    workflow = facade.save_workflow(_workflow("Running", timeout=0.2))

    session = facade.start_run(workflow=workflow, background=False)
    record = facade.get_trace(session.session_id)[-1]

    assert record.failure_class == "timing"


def test_precheck_failure_writes_trace_and_attributes_to_anchor_misplacement(
    tmp_path: Path,
) -> None:
    from smartaccess.runtime.application.ports import VisualCheckResult

    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path))
    facade.create_calibration(
        device_id=DEVICE_ID,
        title_contains="ElectroChem Console",
        capture_width=800,
        capture_height=600,
        anchors=[
            {
                "id": "status_button",
                "action_region": {
                    "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                    "normalized": {"x": 0.01, "y": 0.01, "width": 0.08, "height": 0.03},
                },
                "supported_actions": ["click"],
                "precheck": {
                    "mode": "text",
                    "region": {
                        "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                        "normalized": {"x": 0.01, "y": 0.01, "width": 0.08, "height": 0.03},
                    },
                    "image_threshold": 0.8,
                },
            }
        ],
    )
    facade._orchestrator._observer._vision.validate_anchor = lambda **_kwargs: VisualCheckResult(
        passed=False, detail="文本不匹配"
    )
    workflow = facade.save_workflow(
        WorkflowContract(
            metadata=WorkflowMetadata(
                workflow_id="wf_precheck",
                author="test",
                anchor_profile=DEVICE_ID,
                lifecycle_state="Draft",
            ),
            steps=[
                WorkflowStep(
                    id="click",
                    action="click",
                    anchor_id="status_button",
                    match_mode="none",
                    wait_seconds=0.0,
                )
            ],
        )
    )

    session = facade.start_run(workflow=workflow, background=False)
    record = facade.get_trace(session.session_id)[-1]

    assert session.status == RunSessionStatus.FAILED
    assert record.status == "failed"
    assert record.error is not None
    assert record.error.type == "precheck_failed"
    assert record.failure_class == "anchor_misplacement"
    assert record.screenshot_path
