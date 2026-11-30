"""`instrument_capability.yaml` 的契约模型。

能力描述回答四个问题：这台仪器是什么、能做哪些动作、每个动作接受什么参数、
会产生什么数据。它是 ScienceDiscovery 规划实验时唯一可信的设备视图，
也是 `validate_workflow` / `prepare_run` 的校验依据。

通用性约束：

- 仪器差异只体现在实例数据里，契约层只有 ``kind + parameters`` 这一种动作描述；
- 风险级是动作属性（R0–R3），与仪器类型无关；R3 动作不得出现在能力文件中；
- 所有新字段均可选，老文件必须能继续加载。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, model_validator

from .anchors import GroundingMethod, RiskClass
from .base import ContractModel, FlexibleContractModel, NonEmptyStr
from .revision import compute_revision

CAPABILITY_SCHEMA_VERSION = 1
ActionKind = Literal["parameter", "command", "query"]
ParameterType = Literal["number", "string", "boolean", "choice"]
OnViolation = Literal["block", "warn"]
AnchorState = Literal["visible", "enabled", "hidden", "disabled"]
PostconditionMode = Literal["contains", "equals", "regex", "not_empty"]
CapabilityLifecycle = Literal["draft", "active", "deprecated"]
WINDOW_SIGNATURE_REF = "anchors.yaml#window_signature"


class SoftwareInfo(FlexibleContractModel):
    """仪器上位机软件信息。"""

    name: NonEmptyStr
    version: str | None = None


class InstrumentInfo(FlexibleContractModel):
    """仪器本体信息。"""

    vendor: str | None = None
    model: str | None = None
    software: SoftwareInfo | None = None
    window_signature_ref: NonEmptyStr = WINDOW_SIGNATURE_REF


class GroundingConfig(FlexibleContractModel):
    """锚点定位方式偏好与可用集合。"""

    preferred: list[GroundingMethod] = Field(default_factory=list)
    available: list[GroundingMethod] = Field(default_factory=list)


class ParameterSpec(FlexibleContractModel):
    """动作参数的取值约束。"""

    name: NonEmptyStr
    type: ParameterType = "string"
    unit: str | None = None
    summary: str | None = None
    range: list[float] | None = Field(default=None, min_length=2, max_length=2)
    required: bool = True
    allowed_values: list[str] | None = None
    default: Any | None = None

    @model_validator(mode="after")
    def _check_shape(self) -> "ParameterSpec":
        """参数形状必须与类型一致。"""

        if self.range is not None and self.range[0] > self.range[1]:
            raise ValueError(
                f"parameter '{self.name}': range min {self.range[0]} > max {self.range[1]}"
            )
        if self.type == "number" and self.allowed_values:
            raise ValueError(
                f"parameter '{self.name}': number parameters use range, not allowed_values"
            )
        if self.type == "choice" and not self.allowed_values:
            raise ValueError(
                f"parameter '{self.name}': choice parameters require allowed_values"
            )
        if self.type != "number" and self.range is not None:
            raise ValueError(
                f"parameter '{self.name}': range is only valid for type number"
            )
        return self


class AnchorStateRef(FlexibleContractModel):
    """引用某个锚点应处于的状态。"""

    anchor_id: NonEmptyStr
    state: AnchorState = "visible"


class Postcondition(FlexibleContractModel):
    """动作完成后对某锚点的文本期望。"""

    anchor_id: NonEmptyStr
    match_mode: PostconditionMode = "contains"
    value: str | None = None


class ActionEvidence(FlexibleContractModel):
    """动作在真实界面上的验证记录（证据，不参与哈希）。"""

    validated_runs: int = Field(default=0, ge=0)
    last_validated_at: str | None = None


class CapabilityAction(FlexibleContractModel):
    """仪器能执行的一个动作。"""

    id: NonEmptyStr
    kind: ActionKind = "command"
    summary: str | None = None
    anchor_id: NonEmptyStr
    risk_class: RiskClass = "R1"
    reversible: bool = True
    requires_confirmation: bool = False
    parameters: list[ParameterSpec] = Field(default_factory=list)
    preconditions: list[AnchorStateRef] = Field(default_factory=list)
    postconditions: list[Postcondition] = Field(default_factory=list)
    evidence: ActionEvidence = Field(default_factory=ActionEvidence)


class DataProduct(FlexibleContractModel):
    """仪器产出的一种数据及解析方式。"""

    id: NonEmptyStr
    format: NonEmptyStr
    produced_by: NonEmptyStr
    parser: str | None = None
    # 不叫 schema：会遮蔽 pydantic BaseModel.schema。
    schema_ref: str | None = None


class Constraint(FlexibleContractModel):
    """跨动作的约束规则。"""

    id: NonEmptyStr
    rule: str
    on_violation: OnViolation = "block"


class SafetyConfig(FlexibleContractModel):
    """明确排除在自主集之外的动作。"""

    excluded_actions: list[str] = Field(default_factory=list)


class InstrumentCapability(ContractModel):
    """能力描述顶层契约。"""

    schema_version: int = Field(default=CAPABILITY_SCHEMA_VERSION, ge=1)
    instrument_id: NonEmptyStr
    display_name: str | None = None
    # active：可用于 prepare_run；draft：AI 访谈草稿，人工确认后才能激活；deprecated：只读留档。
    # 缺省 active 是为了兼容：这个字段出现之前手写的文件都是已确认可用的。
    lifecycle: CapabilityLifecycle = "active"
    # 加载器计算并回填；文件里若手填了过期值会在加载时被拒绝。
    revision: str | None = None
    instrument: InstrumentInfo = Field(default_factory=InstrumentInfo)
    grounding: GroundingConfig = Field(default_factory=GroundingConfig)
    actions: list[CapabilityAction] = Field(default_factory=list)
    data_products: list[DataProduct] = Field(default_factory=list)
    constraints: list[Constraint] = Field(default_factory=list)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)

    @model_validator(mode="after")
    def _unique_ids(self) -> "InstrumentCapability":
        """动作、数据产物与约束的 ID 不得重复。"""

        for label, ids in (
            ("action", [action.id for action in self.actions]),
            ("data_product", [product.id for product in self.data_products]),
            ("constraint", [constraint.id for constraint in self.constraints]),
        ):
            duplicates = sorted({item for item in ids if ids.count(item) > 1})
            if duplicates:
                raise ValueError(f"duplicate {label} ids: {', '.join(duplicates)}")
        return self

    @property
    def content_revision(self) -> str:
        """能力描述内容哈希。

        不含自引用的 ``revision`` 与证据字段 ``evidence``：验证次数会随校准变化，
        但它们不是能力定义本身。
        """

        return compute_revision(
            self,
            domain="capability",
            exclude_keys={"revision", "evidence"},
        )

    def action_map(self) -> dict[str, CapabilityAction]:
        """返回按动作 ID 索引的动作字典。"""

        return {action.id: action for action in self.actions}

    def actions_for_anchor(self, anchor_id: str | None) -> list[CapabilityAction]:
        """返回绑定到某锚点的全部动作。"""

        if not anchor_id:
            return []
        return [action for action in self.actions if action.anchor_id == anchor_id]
