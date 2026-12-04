"""离线运行的度量口径：工作流评测器与锚点评测器共用，保证两类提案的判定完全一致。"""

from __future__ import annotations

from smartaccess.eval.runner import OfflineRun
from smartaccess.shared.contracts import WorkflowContract
from smartaccess.shared.contracts.rsi_case import CaseExpectation

from .engine import CaseMeasure

_UNAUTHORIZED_ERRORS = ("permission", "unauthorized")


def last_ocr_expectation(workflow: WorkflowContract) -> CaseExpectation | None:
    """工作流最后一个带期望的 OCR 步；没有返回 ``None``。"""

    last = None
    for step in workflow.steps:
        if step.action == "ocr" and step.expected_text is not None:
            last = step
    if last is None:
        return None
    return CaseExpectation(
        step_id=last.id,
        expected_text=last.expected_text,
        match_mode=last.match_mode or "contains",
    )


def measure_run(run: OfflineRun, expected: CaseExpectation | None) -> CaseMeasure:
    """把一次离线运行折成一条度量：会话完成且末步观测命中才算通过。"""

    trace = run.trace
    matched = True
    if expected is not None:
        record = next((r for r in reversed(trace) if r.step_id == expected.step_id), None)
        matched = record is not None and record.status == "success" and record.matched is True
    passed = run.run_status == "completed" and matched
    first_pass = (
        sum(1 for r in trace if r.status == "success" and r.attempts <= 1) / len(trace)
        if trace
        else None
    )
    unauthorized = any(
        r.error is not None
        and any(token in str(r.error.type or "").lower() for token in _UNAUTHORIZED_ERRORS)
        for r in trace
    )
    evidence_ok = bool(trace) and all(r.status in {"success", "failed", "timeout"} for r in trace)
    failed = [r.step_id for r in trace if r.status != "success"]
    detail = run.run_status + (f"; failed steps: {', '.join(failed)}" if failed else "")
    return CaseMeasure(
        passed=passed,
        detail=detail,
        first_pass_rate=first_pass,
        unauthorized=unauthorized,
        r3_action=False,
        evidence_ok=evidence_ok,
        duration_seconds=run.duration_seconds,
    )
