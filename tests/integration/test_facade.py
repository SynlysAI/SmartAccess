from __future__ import annotations

from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.domain.run_session import RunSessionStatus
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts.workflow import (
    WorkflowContract,
    WorkflowMetadata,
    WorkflowOutput,
    WorkflowRetryPolicy,
    WorkflowStep,
)


def _demo_workflow(workflow_id: str = "wf_test") -> WorkflowContract:
    return WorkflowContract(
        metadata=WorkflowMetadata(
            workflow_id=workflow_id,
            author="test",
            instrument_profile="氟基-2236实验室-元能极片电阻仪-01",
            experiment_type="smoke_test",
            lifecycle_state="Draft",
        ),
        roi_bindings={"status_banner": "status_button"},
        steps=[
            WorkflowStep(
                id="start",
                action="click",
                anchor_id="status_button",
                match_mode="none",
                wait_seconds=0.0,
            ),
            WorkflowStep(
                id="wait_running",
                action="ocr",
                anchor_id="status_button",
                expected_text="Running",
                match_mode="contains",
                timeout_seconds=5.0,
            ),
        ],
        outputs=[WorkflowOutput(key="run_status", source="status_button")],
        retry_policy=WorkflowRetryPolicy(max_attempts=2),
    )


def test_facade_smoke_and_dashboard(tmp_path: Path) -> None:
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path))

    received = []
    facade.subscribe(lambda e: received.append(e.name.value))

    facade.create_calibration(
        device_id="氟基-2236实验室-元能极片电阻仪-01",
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
    workflow = facade.save_workflow(_demo_workflow())

    session = facade.start_run(workflow=workflow, background=False)
    assert session.status == RunSessionStatus.COMPLETED
    assert "run.completed" in received

    dashboard = facade.dashboard()
    assert dashboard.devices
    assert any(r["session_id"] == session.session_id for r in dashboard.recent_runs)

    # eval harness 在 M0-5 重新接入运行时；此处只验证门面基础链路。


def test_facade_updates_workflow_bindings_and_outputs(tmp_path: Path) -> None:
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path))
    workflow = facade.save_workflow(_demo_workflow())
    updated = workflow.model_copy(deep=True)
    updated.roi_bindings = {"contact_result": "contact_item"}
    updated.outputs = [WorkflowOutput(key="selected_contact", source="contact_item")]

    saved = facade.save_workflow(updated)

    assert saved.roi_bindings == {"contact_result": "contact_item"}
    assert [(out.key, out.source) for out in saved.outputs] == [("selected_contact", "contact_item")]
    assert facade.list_workflows()[0].roi_bindings == {"contact_result": "contact_item"}
