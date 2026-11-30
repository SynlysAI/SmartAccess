"""失败归因：把一次步骤失败映射到受控词表。

归因决定了 RSI 会去优化哪个对象。归错比不归更糟——把 OCR 误读判成锚点偏移，
会让搜索去改一个本来就正确的框。因此这里坚持三条：

1. **证据优先**：`IncidentType` 和 `error.type` 是系统自己发出的结构化信号，
   优先于任何启发式；
2. **允许不知道**：证据不足时返回 ``unknown``，而不是挑一个看起来合理的类；
3. **可审计**：每条结论都带 ``evidence``，写明依据了哪些信号。

判定顺序从具体到泛化，命中即返回：

```text
success/cancelled -> unknown   (不是失败，不参与归因)
权限/安全      -> permission_blocked
解析           -> parse_error
设备异常       -> instrument_fault
窗口/锚点丢失  -> ui_drift
执行前校验失败 -> anchor_misplacement
观测到文本     -> observation_misread
超时过短       -> timing
其余           -> unknown
```
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from smartaccess.shared.contracts.run_trace import FailureClass, RunTraceRecord

#: 低于该超时仍读到空内容，更可能是「没等到」而不是「框错了」。
SHORT_TIMEOUT_SECONDS = 1.0

Confidence = Literal["high", "medium", "low"]

_PERMISSION_INCIDENTS = frozenset({"SafetyLimitViolation"})
_PERMISSION_ERRORS = frozenset(
    {"confirmation_rejected", "permission_denied", "permission_blocked"}
)
_PARSE_ERROR_PREFIX = "parse"
_INSTRUMENT_INCIDENTS = frozenset({"DevicePopup"})
_INSTRUMENT_ERRORS = frozenset(
    {"device_popup", "executor_error", "instrument_fault", "device_error"}
)
_UI_DRIFT_INCIDENTS = frozenset({"WindowMissing", "AnchorMissing"})
_UI_DRIFT_ERRORS = frozenset({"window_missing", "anchor_missing", "anchor_not_found"})


@dataclass(frozen=True, slots=True)
class FailureClassification:
    """一次归因的结论与依据。"""

    failure_class: FailureClass
    confidence: Confidence
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)


def _error_type(record: RunTraceRecord) -> str | None:
    if record.error is None:
        return None
    return record.error.type


def _evidence(
    record: RunTraceRecord,
    *,
    incident_type: str | None,
    precheck_passed: bool | None,
    timeout_seconds: float | None,
) -> dict[str, Any]:
    return {
        "status": record.status,
        "error_type": _error_type(record),
        "incident_type": incident_type,
        "matched": record.matched,
        "attempts": record.attempts,
        "actual_text_present": bool((record.actual_text or "").strip()),
        "ocr_confidence": record.confidence,
        "timeout_seconds": timeout_seconds,
        "precheck_passed": precheck_passed,
    }


def classify_failure(
    record: RunTraceRecord,
    *,
    incident_type: str | None = None,
    precheck_passed: bool | None = None,
    timeout_seconds: float | None = None,
) -> FailureClassification:
    """归因一次步骤失败。

    Args:
        record: 该步骤的 trace 记录。
        incident_type: 编排器记录的 ``IncidentType``；比 trace 的 error 更具体。
        precheck_passed: 动作前视觉校验是否通过。
        timeout_seconds: 该步骤配置的观测超时。

    Returns:
        归因结论，包含类别、置信度、理由与证据。
    """

    error_type = _error_type(record)
    incident = incident_type or None
    evidence = _evidence(
        record,
        incident_type=incident,
        precheck_passed=precheck_passed,
        timeout_seconds=timeout_seconds,
    )

    if record.status == "success":
        return FailureClassification(
            "unknown", "high", "记录状态为 success，没有可归因的失败。", evidence
        )

    if record.status == "cancelled":
        # 主动取消不是失败，不该进入 RSI 的负样本。
        return FailureClassification(
            "unknown", "high", "运行被主动取消，不参与失败归因。", evidence
        )

    if incident in _PERMISSION_INCIDENTS or error_type in _PERMISSION_ERRORS:
        return FailureClassification(
            "permission_blocked",
            "high",
            "命中权限或安全类信号，执行被策略拦截。",
            evidence,
        )

    if error_type and error_type.startswith(_PARSE_ERROR_PREFIX):
        return FailureClassification(
            "parse_error", "high", "解析器报错，文件存在但无法解析。", evidence
        )

    if incident in _INSTRUMENT_INCIDENTS or error_type in _INSTRUMENT_ERRORS:
        return FailureClassification(
            "instrument_fault", "high", "设备侧异常或执行器报错。", evidence
        )

    if incident in _UI_DRIFT_INCIDENTS or error_type in _UI_DRIFT_ERRORS:
        return FailureClassification(
            "ui_drift",
            "high",
            "窗口或锚点定位失败，界面可能已变化。",
            evidence,
        )

    if precheck_passed is False:
        return FailureClassification(
            "anchor_misplacement",
            "medium",
            "执行前视觉校验未通过，锚点区域与当前界面不符。",
            evidence,
        )

    # 只有确实做过 OCR 轮询，才谈得上「观测」层面的归因。
    if record.matched is False and record.wait_strategy.type == "ocr_poll":
        if evidence["actual_text_present"]:
            return FailureClassification(
                "observation_misread",
                "medium",
                "观测到文本但与期望不符，怀疑 OCR 误读或期望值不准。",
                evidence,
            )
        if timeout_seconds is not None and timeout_seconds <= SHORT_TIMEOUT_SECONDS:
            return FailureClassification(
                "timing",
                "low",
                "超时过短且未读到内容，怀疑等待不足。",
                evidence,
            )
        return FailureClassification(
            "anchor_misplacement",
            "low",
            "多次观测均为空且超时充足，怀疑观测区框错。",
            evidence,
        )

    return FailureClassification(
        "unknown", "low", "信号不足，无法归因。", evidence
    )
