"""M0-4：失败归因器。

归因器是纯函数：输入 trace 记录和上下文信号，输出受控词表中的一类。
它决定了 RSI 会去优化哪个对象，所以「不知道」必须是合法答案。
"""

from __future__ import annotations

import pytest

from smartaccess.runtime.orchestration.failure_classifier import (
    SHORT_TIMEOUT_SECONDS,
    FailureClassification,
    classify_failure,
)
from smartaccess.shared.contracts import RunTraceRecord


def _record(**overrides) -> RunTraceRecord:
    payload = {
        "timestamp": "2026-11-30T09:30:12+08:00",
        "session_id": "run_1",
        "workflow_id": "wf_x",
        "step_id": "start_run",
        "anchor_id": "start_run",
        "action": {"type": "click", "value": None},
        "wait_strategy": {"type": "ocr_poll", "timeout_seconds": 10.0},
        "expected_text": "Running",
        "match_mode": "contains",
        "status": "timeout",
        "matched": False,
        "attempts": 3,
        "actual_text": None,
        "confidence": 0.0,
    }
    payload.update(overrides)
    return RunTraceRecord.model_validate(payload)


# ------------------------------------------------------------ permission


def test_safety_violation_is_permission_blocked() -> None:
    result = classify_failure(
        _record(status="failed", error={"type": "cancelled"}),
        incident_type="SafetyLimitViolation",
    )

    assert result.failure_class == "permission_blocked"
    assert result.confidence == "high"
    assert result.evidence["incident_type"] == "SafetyLimitViolation"


def test_cancelled_by_user_is_not_a_failure() -> None:
    """主动取消不是失败，不能当成 RSI 的负样本。"""

    result = classify_failure(
        _record(status="cancelled", error={"type": "cancelled", "message": "stopped by user"}),
        incident_type=None,
    )

    assert result.failure_class == "unknown"
    assert result.confidence == "high"


# ----------------------------------------------------------------- parse


def test_parse_error_type_maps_to_parse_error() -> None:
    result = classify_failure(
        _record(status="failed", error={"type": "parse_error", "message": "bad csv"}),
    )

    assert result.failure_class == "parse_error"
    assert result.confidence == "high"


# ------------------------------------------------------------ instrument


def test_device_popup_is_instrument_fault() -> None:
    result = classify_failure(
        _record(status="failed", error={"type": "device_popup", "message": "Error 0x42"}),
        incident_type="DevicePopup",
    )

    assert result.failure_class == "instrument_fault"
    assert result.confidence == "high"


def test_executor_error_is_instrument_fault() -> None:
    result = classify_failure(
        _record(status="failed", error={"type": "executor_error"}),
    )

    assert result.failure_class == "instrument_fault"


# ------------------------------------------------------------- ui_drift


@pytest.mark.parametrize("incident", ["WindowMissing", "AnchorMissing"])
def test_window_or_anchor_missing_is_ui_drift(incident: str) -> None:
    result = classify_failure(
        _record(status="failed", error={"type": incident}),
        incident_type=incident,
    )

    assert result.failure_class == "ui_drift"
    assert result.confidence == "high"


# --------------------------------------------------- anchor_misplacement


def test_failed_precheck_is_anchor_misplacement() -> None:
    result = classify_failure(
        _record(status="failed", error={"type": "precheck_failed"}),
        precheck_passed=False,
    )

    assert result.failure_class == "anchor_misplacement"
    assert result.confidence == "medium"


def test_empty_ocr_with_generous_timeout_is_anchor_misplacement() -> None:
    result = classify_failure(
        _record(actual_text=None, attempts=3),
        timeout_seconds=10.0,
    )

    assert result.failure_class == "anchor_misplacement"
    assert result.confidence == "low"
    assert result.evidence["actual_text_present"] is False


# -------------------------------------------------- observation_misread


def test_ocr_mismatch_with_text_is_observation_misread() -> None:
    result = classify_failure(
        _record(actual_text="Runnung", matched=False),
        timeout_seconds=10.0,
    )

    assert result.failure_class == "observation_misread"
    assert result.confidence == "medium"


def test_low_confidence_with_text_is_observation_misread() -> None:
    result = classify_failure(
        _record(actual_text="Running", matched=False, confidence=0.41),
        timeout_seconds=10.0,
    )

    assert result.failure_class == "observation_misread"


# ---------------------------------------------------------------- timing


def test_empty_ocr_with_short_timeout_is_timing() -> None:
    result = classify_failure(
        _record(actual_text=None, attempts=1),
        timeout_seconds=0.2,
    )

    assert result.failure_class == "timing"
    assert result.confidence == "low"
    assert result.evidence["timeout_seconds"] == 0.2


def test_short_timeout_boundary_is_inclusive() -> None:
    result = classify_failure(_record(actual_text=None), timeout_seconds=SHORT_TIMEOUT_SECONDS)

    assert result.failure_class == "timing"


# --------------------------------------------------------------- unknown


def test_success_record_is_unknown() -> None:
    result = classify_failure(_record(status="success", matched=True, actual_text="Running"))

    assert result.failure_class == "unknown"
    assert result.confidence == "high"


def test_missing_signals_is_unknown() -> None:
    result = classify_failure(
        _record(
            status="failed",
            error=None,
            actual_text=None,
            matched=None,
            attempts=0,
            wait_strategy={"type": "fixed_wait", "wait_seconds": 1.0},
        )
    )

    assert result.failure_class == "unknown"
    assert result.confidence == "low"


# -------------------------------------------------------------- evidence


def test_evidence_records_the_signals_used() -> None:
    result = classify_failure(
        _record(actual_text="Runnung", confidence=0.93, attempts=2),
        incident_type=None,
        precheck_passed=True,
        timeout_seconds=10.0,
    )

    assert result.evidence == {
        "status": "timeout",
        "error_type": None,
        "incident_type": None,
        "matched": False,
        "attempts": 2,
        "actual_text_present": True,
        "ocr_confidence": 0.93,
        "timeout_seconds": 10.0,
        "precheck_passed": True,
    }
    assert result.reason


def test_classification_is_a_frozen_value_object() -> None:
    result = classify_failure(_record(actual_text="Runnung"))

    assert isinstance(result, FailureClassification)
    with pytest.raises(Exception):
        result.failure_class = "ui_drift"  # type: ignore[misc]
