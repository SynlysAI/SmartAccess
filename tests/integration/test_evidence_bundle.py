"""M0-3：真实运行 → 收集产物 → 打包 → 校验。"""

from __future__ import annotations

from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.domain.run_session import RunSessionStatus
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts.workflow import (
    WorkflowContract,
    WorkflowMetadata,
    WorkflowStep,
)
from smartaccess.station.evidence import (
    collect_session_artifacts,
    pack_evidence_bundle,
    verify_evidence_bundle,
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


def test_pack_bundle_from_real_run(tmp_path: Path) -> None:
    facade = _facade(tmp_path)
    workflow = facade.save_workflow(
        WorkflowContract(
            metadata=WorkflowMetadata(
                workflow_id="wf_evidence",
                author="test",
                anchor_profile=DEVICE_ID,
                lifecycle_state="Draft",
            ),
            steps=[
                WorkflowStep(
                    id="start",
                    action="click",
                    anchor_id="status_button",
                    match_mode="none",
                    wait_seconds=0.0,
                ),
                WorkflowStep(
                    id="observe",
                    action="ocr",
                    anchor_id="status_button",
                    expected_text="Running",
                    match_mode="contains",
                    timeout_seconds=2,
                ),
            ],
        )
    )

    session = facade.start_run(workflow=workflow, background=False)
    assert session.status == RunSessionStatus.COMPLETED

    trace = facade.get_trace(session.session_id)
    assert len(trace) == 2

    artifacts = collect_session_artifacts(tmp_path, session.session_id)
    assert any(key.startswith("screenshots/") for key in artifacts)

    bundle = pack_evidence_bundle(
        session_id=session.session_id,
        trace=trace,
        artifacts=artifacts,
        output_dir=tmp_path / "bundles",
    )

    assert bundle.file_count == 1 + len(artifacts)
    assert bundle.manifest["trace"]["records"] == 2

    result = verify_evidence_bundle(bundle.path)
    assert result.ok, result.errors
    assert result.bundle_hash == bundle.bundle_hash


def test_bundle_hash_stays_stable_across_repacks(tmp_path: Path) -> None:
    facade = _facade(tmp_path)
    workflow = facade.save_workflow(
        WorkflowContract(
            metadata=WorkflowMetadata(
                workflow_id="wf_evidence",
                author="test",
                anchor_profile=DEVICE_ID,
                lifecycle_state="Draft",
            ),
            steps=[
                WorkflowStep(
                    id="observe",
                    action="ocr",
                    anchor_id="status_button",
                    expected_text="Running",
                    match_mode="contains",
                    timeout_seconds=2,
                )
            ],
        )
    )
    session = facade.start_run(workflow=workflow, background=False)
    trace = facade.get_trace(session.session_id)
    artifacts = collect_session_artifacts(tmp_path, session.session_id)

    first = pack_evidence_bundle(
        session_id=session.session_id,
        trace=trace,
        artifacts=artifacts,
        output_dir=tmp_path / "bundles",
    )
    second = pack_evidence_bundle(
        session_id=session.session_id,
        trace=trace,
        artifacts=artifacts,
        output_dir=tmp_path / "bundles",
    )

    assert first.bundle_hash == second.bundle_hash
