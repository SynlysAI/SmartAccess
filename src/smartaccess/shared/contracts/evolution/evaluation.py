"""Evaluation Result 契约：SmartAccess（Edge Evaluation）→ ScienceDiscovery。

这是**工程验证结论**（可复现、可审计），不是科研推理。SD 据此决定下一轮改进方向。
契约在 v1.5.0 定义；评测引擎随 M3-4 落地。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from ..base import ContractModel, NonEmptyStr
from ..run_trace import FailureClass
from .proposal import GateName, MetricName, RevisionStr

EVALUATION_SCHEMA_VERSION = 1

EvaluationDecision = Literal[
    "PASS",
    "FAIL",
    "INSUFFICIENT_EVIDENCE",
    "REQUIRES_HUMAN_REVIEW",
]
EVALUATION_DECISIONS: tuple[str, ...] = (
    "PASS",
    "FAIL",
    "INSUFFICIENT_EVIDENCE",
    "REQUIRES_HUMAN_REVIEW",
)


class MetricComparison(ContractModel):
    """单个指标的基线 / 候选 / 差值。"""

    baseline: float | None = None
    candidate: float | None = None
    delta: float | None = None


class RegressionFailure(ContractModel):
    """一个在候选上失败（或在基线上通过）的 case。"""

    case_id: NonEmptyStr
    failure_class: FailureClass | None = None
    detail: str = ""


class RegressionResults(ContractModel):
    """回归检查汇总。"""

    cases_evaluated: int = Field(ge=0)
    failures: list[RegressionFailure] = Field(default_factory=list)
    has_regression: bool = False


class SafetyGateResult(ContractModel):
    """一条安全门的结论。"""

    gate: GateName
    passed: bool
    detail: str = ""


class Evaluator(ContractModel):
    """谁给出的结论。"""

    system: Literal["smart_access"] = "smart_access"
    version: NonEmptyStr


class EvaluationResult(ContractModel):
    """对一个 candidate 的完整评价结果。"""

    schema_version: Literal[1] = EVALUATION_SCHEMA_VERSION  # type: ignore[assignment]
    proposal_id: NonEmptyStr
    baseline_revision: RevisionStr
    candidate_revision: RevisionStr
    evaluation_dataset_revision: RevisionStr
    metrics: dict[MetricName, MetricComparison] = Field(default_factory=dict)
    regression_results: RegressionResults
    safety_gate_results: list[SafetyGateResult] = Field(min_length=1)
    evidence_refs: list[dict[str, str]] = Field(default_factory=list)
    decision: EvaluationDecision
    decision_reasons: list[str] = Field(default_factory=list)
    evaluated_at: datetime
    evaluator: Evaluator

    @field_validator("evaluated_at")
    @classmethod
    def _evaluated_at_tz_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            raise ValueError("evaluated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _decision_consistent(self) -> EvaluationResult:
        """决策必须与安全门 / 回归事实一致，不能嘴上说 PASS。"""

        gates_failed = [gate.gate for gate in self.safety_gate_results if not gate.passed]
        if self.decision == "PASS" and gates_failed:
            raise ValueError(f"decision PASS but safety gates failed: {gates_failed}")
        if self.decision == "PASS" and self.regression_results.has_regression:
            raise ValueError("decision PASS but regression_results.has_regression is true")
        if self.decision == "FAIL" and not gates_failed and not self.regression_results.has_regression:
            raise ValueError("decision FAIL requires a failed safety gate or a regression")
        if self.decision in {"INSUFFICIENT_EVIDENCE", "REQUIRES_HUMAN_REVIEW"} and not self.decision_reasons:
            raise ValueError(f"decision {self.decision} requires decision_reasons")
        return self

