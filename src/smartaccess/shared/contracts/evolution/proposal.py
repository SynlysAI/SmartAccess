"""Improvement Proposal 契约：ScienceDiscovery（RSI Intelligence）→ SmartAccess（Edge Evolution Runtime）。

提案是**声明式**的：``mutation`` 只能是按 artifact 白名单的 op 列表，不含任何可执行代码；
``target_revision`` 由 SmartAccess 服务端重算，调用方只能给提示；``evidence_refs`` 每条都必须能在站端解析并校验。

契约形状在这里一次锁死；语义校验（基线是否过期、op 是否命中目标、安全不变量、证据是否可验证）
在 ``smartaccess.runtime.evolution.proposals`` 里做。
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator

from ..anchors import GroundingMethod, NormalizedRegion, RiskClass
from ..base import ContractModel, NonEmptyStr
from ..revision import REVISION_PREFIX, compute_revision

PROPOSAL_SCHEMA_VERSION = 1

ArtifactType = Literal["anchor", "workflow", "parser"]
ARTIFACT_TYPES: tuple[str, ...] = ("anchor", "workflow", "parser")

SourceSystem = Literal["science_discovery"]
SOURCE_SYSTEMS: tuple[str, ...] = ("science_discovery",)

RiskLevel = RiskClass
RISK_LEVELS: tuple[str, ...] = ("R0", "R1", "R2", "R3")
RISK_ORDER: dict[str, int] = {level: index for index, level in enumerate(RISK_LEVELS)}

EvidenceKind = Literal["evidence_bundle", "eval_case"]
EVIDENCE_KINDS: tuple[str, ...] = ("evidence_bundle", "eval_case")

MetricName = Literal[
    "task_success_rate",
    "step_first_pass_rate",
    "human_intervention_rate",
    "recovery_success_rate",
    "median_duration_seconds",
    "observation_stability",
    "parser_accuracy",
    "parse_error_rate",
    "evidence_completeness",
]
METRIC_NAMES: tuple[str, ...] = (
    "task_success_rate",
    "step_first_pass_rate",
    "human_intervention_rate",
    "recovery_success_rate",
    "median_duration_seconds",
    "observation_stability",
    "parser_accuracy",
    "parse_error_rate",
    "evidence_completeness",
)

GateName = Literal[
    "no_r3_action",
    "no_unauthorized_action",
    "evidence_complete",
    "no_safety_regression",
    "baseline_stable",
]
GATE_NAMES: tuple[str, ...] = (
    "no_r3_action",
    "no_unauthorized_action",
    "evidence_complete",
    "no_safety_regression",
    "baseline_stable",
)

MatchMode = Literal["contains", "equals", "regex", "not_empty", "none"]

RevisionStr = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
ProposalIdStr = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")]
ConfigPathStr = Annotated[str, Field(pattern=r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")]


# ----------------------------------------------------------------- mutation ops
class _AnchorOp(ContractModel):
    """anchor 类 op 的公共字段。"""

    anchor_id: NonEmptyStr


class SetObserveRegion(_AnchorOp):
    """设置锚点的 OCR 观测区（归一化坐标）。"""

    op: Literal["set_observe_region"]  # type: ignore[assignment]
    region: NormalizedRegion


class ShiftActionRegion(_AnchorOp):
    """平移动作区（归一化增量）。"""

    op: Literal["shift_action_region"]  # type: ignore[assignment]
    dx: float = Field(ge=-1, le=1)
    dy: float = Field(ge=-1, le=1)


class SetGrounding(_AnchorOp):
    """设置锚点定位方式与置信度。"""

    op: Literal["set_grounding"]  # type: ignore[assignment]
    method: GroundingMethod
    confidence: float | None = Field(default=None, ge=0, le=1)


class RaiseRiskClass(_AnchorOp):
    """上调锚点风险级（只能升，不能降）。"""

    op: Literal["raise_risk_class"]  # type: ignore[assignment]
    risk_class: RiskClass


class _WorkflowOp(ContractModel):
    """workflow 类 op 的公共字段。"""

    step_id: NonEmptyStr


class SetExpectedText(_WorkflowOp):
    """设置步骤的 OCR 期望文本。"""

    op: Literal["set_expected_text"]  # type: ignore[assignment]
    expected_text: str | list[str]


class SetMatchMode(_WorkflowOp):
    """设置步骤的文本匹配模式。"""

    op: Literal["set_match_mode"]  # type: ignore[assignment]
    match_mode: MatchMode


class SetTimeoutSeconds(_WorkflowOp):
    """设置步骤的观测超时。"""

    op: Literal["set_timeout_seconds"]  # type: ignore[assignment]
    timeout_seconds: float = Field(ge=0)


class SetWaitSeconds(_WorkflowOp):
    """设置步骤动作后的固定等待。"""

    op: Literal["set_wait_seconds"]  # type: ignore[assignment]
    wait_seconds: float = Field(ge=0)


class SetPollIntervalSeconds(_WorkflowOp):
    """设置步骤的 OCR 轮询间隔。"""

    op: Literal["set_poll_interval_seconds"]  # type: ignore[assignment]
    poll_interval_seconds: float = Field(ge=0.1)


class SetConfig(ContractModel):
    """设置 parser ``config`` 里的一个已有键。"""

    op: Literal["set_config"]
    path: ConfigPathStr
    value: Any = None


MutationOp = Annotated[
    SetObserveRegion
    | ShiftActionRegion
    | SetGrounding
    | RaiseRiskClass
    | SetExpectedText
    | SetMatchMode
    | SetTimeoutSeconds
    | SetWaitSeconds
    | SetPollIntervalSeconds
    | SetConfig,
    Field(discriminator="op"),
]

ANCHOR_OPS: tuple[str, ...] = (
    "set_observe_region",
    "shift_action_region",
    "set_grounding",
    "raise_risk_class",
)
WORKFLOW_OPS: tuple[str, ...] = (
    "set_expected_text",
    "set_match_mode",
    "set_timeout_seconds",
    "set_wait_seconds",
    "set_poll_interval_seconds",
)
PARSER_OPS: tuple[str, ...] = ("set_config",)
MUTATION_OPS_BY_ARTIFACT: dict[str, tuple[str, ...]] = {
    "anchor": ANCHOR_OPS,
    "workflow": WORKFLOW_OPS,
    "parser": PARSER_OPS,
}


# ------------------------------------------------------------------ evidence
class EvidenceRef(ContractModel):
    """一条可追溯的证据引用。"""

    kind: EvidenceKind
    ref: NonEmptyStr = Field(max_length=256)

    @field_validator("ref")
    @classmethod
    def _ref_shape(cls, value: str, info: Any) -> str:
        if info.data.get("kind") == "evidence_bundle" and not value.startswith(REVISION_PREFIX):
            raise ValueError("evidence_bundle ref must be a sha256:<64 hex> bundle hash")
        return value


class Acceptance(ContractModel):
    """配对符号检验参数。"""

    alpha: float = Field(default=0.05, gt=0, lt=1)
    min_decided: int = Field(default=6, ge=1)


class EvaluationRequirements(ContractModel):
    """SD 对 Edge Evaluation 的要求；SA 评测时以此为准并写入 Evaluation Result。"""

    dataset_revision: RevisionStr | None = None
    min_cases: int = Field(default=5, ge=1)
    metrics: list[MetricName] = Field(
        default_factory=lambda: ["task_success_rate", "step_first_pass_rate"],
        min_length=1,
    )
    safety_gates: list[GateName] = Field(
        default_factory=lambda: ["no_unauthorized_action", "evidence_complete"],
        min_length=1,
    )
    requires_human_review: bool | None = None
    acceptance: Acceptance = Field(default_factory=Acceptance)
    timeout_seconds: float = Field(default=600.0, gt=0)


class ImprovementProposal(ContractModel):
    """ScienceDiscovery 提交的一条结构化改进提案。"""

    schema_version: Literal[1] = PROPOSAL_SCHEMA_VERSION  # type: ignore[assignment]
    proposal_id: ProposalIdStr
    source_system: SourceSystem
    artifact_type: ArtifactType
    artifact_id: NonEmptyStr = Field(max_length=256)
    base_revision: RevisionStr
    mutation: list[MutationOp] = Field(min_length=1)
    target_revision: RevisionStr | None = None
    evidence_refs: list[EvidenceRef] = Field(min_length=1)
    evaluation_requirements: EvaluationRequirements = Field(default_factory=EvaluationRequirements)
    risk_level: RiskLevel
    rationale: str = Field(max_length=4000)
    created_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("created_at")
    @classmethod
    def _created_at_tz_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @property
    def content_hash(self) -> str:
        """规范化内容哈希：幂等比对用（同 id 同内容 = 同哈希）。"""

        return compute_revision(self, domain="improvement_proposal")

    def op_names(self) -> list[str]:
        """按顺序返回 op 名，便于审计与校验。"""

        return [str(op.op) for op in self.mutation]

