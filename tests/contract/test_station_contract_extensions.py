"""M0-1：站端契约扩展字段测试。

覆盖三件事：
1. 新字段可写、可读、可 round-trip；
2. 不带新字段的旧数据仍然能加载（向后兼容）；
3. 非法枚举值被拒绝（契约不是自由字典）。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from smartaccess.shared.contracts import (
    AnchorDefinition,
    load_jsonl_contracts,
    AnchorsContract,
    RunTraceRecord,
    TraceRevisions,
    WorkflowContract,
    WorkflowMetadata,
)
from smartaccess.shared.contracts.anchors import AnchorGrounding, AnchorValidation

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "docs/contracts/examples"


def _trace_record(**overrides) -> RunTraceRecord:
    payload = {
        "timestamp": "2026-11-30T09:30:12Z",
        "session_id": "run_20261130_0007",
        "workflow_id": "wf_eis_v1",
        "step_id": "start_run",
        "anchor_id": "start_run",
        "action": {"type": "click", "value": None},
        "wait_strategy": {"type": "ocr_poll", "timeout_seconds": 10.0},
        "expected_text": "Running",
        "actual_text": "Status: Running",
        "match_mode": "contains",
        "matched": True,
        "status": "success",
    }
    payload.update(overrides)
    return RunTraceRecord.model_validate(payload)


# ---------------------------------------------------------------- run_trace


def test_trace_record_accepts_station_fields_and_round_trips() -> None:
    record = _trace_record(
        case_id="case_eis_0012",
        experiment_id="exp_20261130_003",
        revisions={
            "anchors": "sha256:aaa",
            "workflow": "sha256:bbb",
            "parser": "eis.csv@1.2.0",
        },
        failure_class=None,
        evidence_bundle="sha256:ccc",
        mode="shadow_replay",
    )

    assert record.case_id == "case_eis_0012"
    assert record.experiment_id == "exp_20261130_003"
    assert record.revisions == TraceRevisions(
        anchors="sha256:aaa", workflow="sha256:bbb", parser="eis.csv@1.2.0"
    )
    assert record.evidence_bundle == "sha256:ccc"
    assert record.mode == "shadow_replay"
    assert record.failure_class is None

    dumped = record.model_dump(mode="json", exclude_none=True)
    reloaded = RunTraceRecord.model_validate(dumped)
    assert reloaded.model_dump(mode="json", exclude_none=True) == dumped


def test_trace_record_without_station_fields_defaults_to_none() -> None:
    record = _trace_record()

    assert record.case_id is None
    assert record.experiment_id is None
    assert record.revisions is None
    assert record.failure_class is None
    assert record.evidence_bundle is None
    assert record.mode is None
    assert record.effective_mode == "live"


def test_trace_record_effective_mode_returns_explicit_mode() -> None:
    assert _trace_record(mode="shadow_dry_run").effective_mode == "shadow_dry_run"


def test_trace_record_rejects_unknown_failure_class() -> None:
    with pytest.raises(ValidationError):
        _trace_record(failure_class="alien_interference")


def test_trace_record_rejects_unknown_mode() -> None:
    with pytest.raises(ValidationError):
        _trace_record(mode="turbo")


# ------------------------------------------------------------------- anchors


def test_anchor_definition_defaults_risk_class_to_r1() -> None:
    anchor = AnchorDefinition.model_validate(
        {
            "id": "start_run",
            "action_region": {
                "pixel": {"x": 1, "y": 2, "width": 3, "height": 4},
                "normalized": {"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4},
            },
        }
    )

    assert anchor.risk_class == "R1"
    assert anchor.grounding is None
    assert anchor.validation is None


def test_anchor_definition_accepts_grounding_and_validation() -> None:
    anchor = AnchorDefinition.model_validate(
        {
            "id": "start_run",
            "action_region": {
                "pixel": {"x": 1, "y": 2, "width": 3, "height": 4},
                "normalized": {"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4},
            },
            "grounding": {"method": "uia", "confidence": 0.86},
            "validation": {
                "count": 37,
                "last_at": "2026-11-20",
                "window_sizes": ["1280x900", "1920x1080"],
            },
            "risk_class": "R2",
        }
    )

    assert anchor.grounding == AnchorGrounding(method="uia", confidence=0.86)
    assert anchor.validation == AnchorValidation(
        count=37,
        last_at="2026-11-20",
        window_sizes=["1280x900", "1920x1080"],
    )
    assert anchor.risk_class == "R2"

    reloaded = AnchorDefinition.model_validate(
        anchor.model_dump(mode="json", exclude_none=True)
    )
    assert reloaded == anchor


def test_anchor_definition_rejects_unknown_risk_class() -> None:
    with pytest.raises(ValidationError):
        AnchorDefinition.model_validate(
            {
                "id": "start_run",
                "action_region": {
                    "pixel": {"x": 1, "y": 2, "width": 3, "height": 4},
                    "normalized": {"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4},
                },
                "risk_class": "R9",
            }
        )


# ----------------------------------------------------------------- workflow


def test_workflow_metadata_defaults_station_fields_to_none() -> None:
    metadata = WorkflowMetadata.model_validate(
        {
            "workflow_id": "wf_x",
            "anchor_profile": "dev-1",
            "author": "tester",
            "lifecycle_state": "Draft",
        }
    )

    assert metadata.revision is None
    assert metadata.experiment_id is None
    assert metadata.failure_policy is None


def test_workflow_metadata_accepts_station_fields() -> None:
    metadata = WorkflowMetadata.model_validate(
        {
            "workflow_id": "wf_x",
            "anchor_profile": "dev-1",
            "author": "tester",
            "lifecycle_state": "Draft",
            "revision": "sha256:abc",
            "experiment_id": "exp_1",
            "failure_policy": "recovery.default",
        }
    )

    assert metadata.revision == "sha256:abc"
    assert metadata.experiment_id == "exp_1"
    assert metadata.failure_policy == "recovery.default"


def test_workflow_contract_round_trips_station_fields() -> None:
    contract = WorkflowContract.model_validate(
        {
            "metadata": {
                "workflow_id": "wf_x",
                "anchor_profile": "dev-1",
                "author": "tester",
                "lifecycle_state": "Draft",
                "revision": "sha256:abc",
                "experiment_id": "exp_1",
                "failure_policy": "recovery.default",
            },
            "steps": [
                {
                    "id": "s1",
                    "anchor_id": "a1",
                    "action": "click",
                    "match_mode": "none",
                }
            ],
        }
    )

    reloaded = WorkflowContract.model_validate(
        contract.model_dump(mode="json", exclude_none=True)
    )
    assert reloaded.metadata.revision == "sha256:abc"
    assert reloaded.metadata.experiment_id == "exp_1"
    assert reloaded.metadata.failure_policy == "recovery.default"


# ------------------------------------------------------- 向后兼容（旧样例）


def test_legacy_examples_still_load_without_station_fields() -> None:
    anchors = AnchorsContract.model_validate(
        __import__("yaml").safe_load((EXAMPLES / "anchors.yaml").read_text("utf-8"))
    )
    assert all(anchor.risk_class == "R1" for anchor in anchors.anchors)
    assert all(anchor.grounding is None for anchor in anchors.anchors)

    workflow = WorkflowContract.model_validate(
        __import__("yaml").safe_load((EXAMPLES / "workflow.yaml").read_text("utf-8"))
    )
    assert workflow.metadata.revision is None

    trace = RunTraceRecord.model_validate_json(
        (EXAMPLES / "run_trace.jsonl").read_text("utf-8").splitlines()[0]
    )
    assert trace.case_id is None
    assert trace.mode is None
    assert trace.effective_mode == "live"
    assert trace.timestamp.tzinfo is not None or trace.timestamp.year == 2026


def test_station_trace_example_loads() -> None:
    records = load_jsonl_contracts(
        EXAMPLES / "run_trace.station.jsonl", RunTraceRecord
    )

    assert len(records) == 2
    assert records[0].case_id == "case_eis_0012"
    assert records[0].revisions.parser == "eis.csv@1.2.0"
    assert records[0].mode == "live"
    assert records[1].failure_class == "observation_misread"
    assert records[1].effective_mode == "shadow_replay"
