"""能力描述的加载、校验与参数检查。

加载一份 ``instrument_capability.yaml`` 要过三道关：

1. 契约形状（pydantic）：字段、类型、ID 唯一；
2. 引用闭合：动作 / 前置 / 后置引用的锚点必须在 ``anchors.yaml`` 里存在，
   数据产物的 ``produced_by`` 必须是已声明动作；
3. 自主集边界：R3 动作不得声明；``safety.excluded_actions`` 里的动作不得同时出现在
   ``actions`` 里。

任一失败都抛 ``CapabilityError``，并把全部问题一次列出来，避免逐条试错。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from smartaccess.shared.contracts.anchors import AnchorDefinition, AnchorsContract, RiskClass
from smartaccess.shared.contracts.capability import (
    CAPABILITY_SCHEMA_VERSION,
    WINDOW_SIGNATURE_REF,
    CapabilityAction,
    InstrumentCapability,
    ParameterSpec,
)
from smartaccess.shared.contracts.io import dump_yaml_contract, load_yaml_contract
from smartaccess.shared.contracts.workflow import WorkflowContract, WorkflowStep

CAPABILITY_FILE = "instrument_capability.yaml"
RISK_ORDER: dict[str, int] = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}
_STEP_KIND: dict[str, str] = {
    "type": "parameter",
    "click": "command",
    "double_click": "command",
    "hotkey": "command",
    "press_enter": "command",
    "ocr": "query",
}


class CapabilityError(ValueError):
    """能力描述不合法；``issues`` 给出全部问题。"""

    def __init__(self, issues: Sequence[str]) -> None:
        self.issues = list(issues)
        super().__init__("; ".join(self.issues) or "invalid instrument capability")


@dataclass(frozen=True, slots=True)
class LoadedCapability:
    """加载结果：模型与来源路径。"""

    capability: InstrumentCapability
    path: Path | None = None


def effective_risk_class(
    action: CapabilityAction,
    anchor: AnchorDefinition | None,
) -> RiskClass:
    """返回动作在当前锚点上的生效风险级，取两者中较高者。"""

    level = RISK_ORDER.get(action.risk_class, 1)
    if anchor is not None:
        level = max(level, RISK_ORDER.get(anchor.risk_class, 1))
    return f"R{level}"  # type: ignore[return-value]


def action_for_step(
    capability: InstrumentCapability,
    step: WorkflowStep,
) -> CapabilityAction | None:
    """返回工作流步骤对应的 capability 动作。

    先按 ``anchor_id`` 找候选，再按步骤动作类型匹配 ``kind``
    （``type``→parameter、点击/按键→command、``ocr``→query）；
    类型不匹配但该锚点只暴露了一个动作时，退回该动作。
    """

    candidates = capability.actions_for_anchor(step.anchor_id)
    if not candidates:
        return None
    kind = _STEP_KIND.get(step.action)
    if kind is not None:
        for candidate in candidates:
            if candidate.kind == kind:
                return candidate
    return candidates[0] if len(candidates) == 1 else None


def check_parameter_value(spec: ParameterSpec, value: Any) -> list[str]:
    """按参数规格检查单个值，返回问题列表。"""

    label = f"parameter '{spec.name}'"
    if spec.type == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return [f"{label}: expected number, got {type(value).__name__}"]
        try:
            number = float(value)
        except (TypeError, ValueError):
            return [f"{label}: '{value}' is not a number"]
        if spec.range is not None and not (spec.range[0] <= number <= spec.range[1]):
            unit = spec.unit or ""
            return [
                f"{label}: {number:g}{unit} out of range "
                f"[{spec.range[0]:g}, {spec.range[1]:g}]"
            ]
        return []
    if spec.type == "boolean":
        if isinstance(value, bool):
            return []
        if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
            return []
        return [f"{label}: expected boolean, got {value!r}"]
    if not isinstance(value, str):
        return [f"{label}: expected string, got {type(value).__name__}"]
    if spec.allowed_values and value not in spec.allowed_values:
        return [
            f"{label}: '{value}' not in allowed values {spec.allowed_values}"
        ]
    return []


def check_parameters(
    action: CapabilityAction,
    values: Mapping[str, Any],
) -> list[str]:
    """按动作的参数规格检查一组参数值。

    Args:
        action: capability 动作。
        values: 以参数名为键的取值。

    Returns:
        问题列表：缺必填、类型不符、越界、未知参数；为空表示通过。
    """

    issues: list[str] = []
    known = {spec.name for spec in action.parameters}
    for spec in action.parameters:
        if spec.name not in values:
            if spec.required:
                issues.append(
                    f"action '{action.id}': parameter '{spec.name}' is required"
                )
            continue
        issues.extend(
            f"action '{action.id}': {problem}"
            for problem in check_parameter_value(spec, values[spec.name])
        )
    for name in values:
        if name not in known:
            issues.append(f"action '{action.id}': unknown parameter '{name}'")
    return issues


def validate_capability(
    capability: InstrumentCapability,
    anchors: AnchorsContract | None = None,
) -> list[str]:
    """校验能力描述的引用闭合与自主集边界。

    Args:
        capability: 能力描述。
        anchors: 对应的锚点配置；为空时跳过锚点引用检查。

    Returns:
        问题列表；为空表示通过。
    """

    issues: list[str] = []
    if capability.schema_version != CAPABILITY_SCHEMA_VERSION:
        issues.append(
            f"unsupported schema_version {capability.schema_version} "
            f"(expected {CAPABILITY_SCHEMA_VERSION})"
        )
    anchor_ids = set(anchors.anchor_map()) if anchors is not None else set()
    if anchors is not None and capability.instrument_id != anchors.profile_id:
        issues.append(
            f"instrument_id '{capability.instrument_id}' does not match "
            f"anchors.profile_id '{anchors.profile_id}'"
        )
    for action in capability.actions:
        if action.risk_class == "R3":
            issues.append(
                f"action '{action.id}': R3 actions are excluded from the "
                "autonomous set and must not be declared in instrument_capability"
            )
        if anchors is not None and action.anchor_id not in anchor_ids:
            issues.append(
                f"action '{action.id}': unknown anchor_id '{action.anchor_id}'"
            )
        for spec in action.parameters:
            if spec.default is not None:
                issues.extend(
                    f"action '{action.id}': {problem}"
                    for problem in check_parameter_value(spec, spec.default)
                )
        for ref in (*action.preconditions, *action.postconditions):
            if anchors is not None and ref.anchor_id not in anchor_ids:
                issues.append(
                    f"action '{action.id}': precondition/postcondition references "
                    f"unknown anchor_id '{ref.anchor_id}'"
                )
    action_ids = set(capability.action_map())
    for product in capability.data_products:
        if product.produced_by not in action_ids:
            issues.append(
                f"data_product '{product.id}': produced_by '{product.produced_by}' "
                "is not a declared action"
            )
    for excluded in capability.safety.excluded_actions:
        if excluded in action_ids:
            issues.append(
                f"safety.excluded_actions: '{excluded}' is also declared as an "
                "executable action"
            )
    if anchors is not None:
        issues.extend(_check_window_signature_ref(capability, anchors))
    return issues


def _check_window_signature_ref(
    capability: InstrumentCapability,
    anchors: AnchorsContract,
) -> list[str]:
    ref = capability.instrument.window_signature_ref
    if ref == WINDOW_SIGNATURE_REF:
        return []
    prefix = "anchors.yaml#views."
    view_id = ref[len(prefix) :] if ref.startswith(prefix) else None
    if view_id and view_id in anchors.view_map():
        return []
    return [
        f"instrument.window_signature_ref '{ref}' must be "
        f"'{WINDOW_SIGNATURE_REF}' or 'anchors.yaml#views.<view_id>'"
    ]


def load_capability(
    path: str | Path,
    *,
    anchors: AnchorsContract | None = None,
) -> InstrumentCapability:
    """读取并校验一份能力描述，回填内容哈希。

    Args:
        path: YAML 文件路径。
        anchors: 对应的锚点配置；提供时做引用闭合检查。

    Returns:
        已校验、带 ``revision`` 的能力描述。

    Raises:
        CapabilityError: 契约、引用或自主集边界不合法。
    """

    try:
        capability = load_yaml_contract(path, InstrumentCapability)
    except ValueError as exc:
        raise CapabilityError([f"{path}: {exc}"]) from exc
    revision = capability.content_revision
    issues: list[str] = []
    if capability.revision is not None and capability.revision != revision:
        issues.append(
            f"revision mismatch: file says {capability.revision} but content hashes "
            f"to {revision}; remove the field or regenerate the file"
        )
    issues.extend(validate_capability(capability, anchors))
    if issues:
        raise CapabilityError(issues)
    return capability.model_copy(update={"revision": revision})


def capability_path(workspace_dir: str | Path, instrument_id: str) -> Path:
    """返回某仪器能力描述文件的标准路径。"""

    return Path(workspace_dir) / "anchors" / instrument_id / CAPABILITY_FILE


def save_capability(
    capability: InstrumentCapability,
    path: str | Path,
    *,
    anchors: AnchorsContract | None = None,
) -> InstrumentCapability:
    """校验并写入能力描述，回填 ``revision``。

    Args:
        capability: 能力描述（``revision`` 可为空）。
        path: 输出路径。
        anchors: 对应的锚点配置；提供时做引用闭合检查。

    Returns:
        已写入、带 ``revision`` 的能力描述。

    Raises:
        CapabilityError: 校验不通过。
    """

    issues = validate_capability(capability, anchors)
    if issues:
        raise CapabilityError(issues)
    stamped = capability.model_copy(update={"revision": capability.content_revision})
    dump_yaml_contract(stamped, path)
    return stamped


def activate_capability(
    path: str | Path,
    *,
    anchors: AnchorsContract | None = None,
) -> InstrumentCapability:
    """把一份 ``draft`` 能力描述转为 ``active`` 并写回。

    「跑通 3 次回归才能激活」是产品层的门禁，由调用方（UI / 治理流程）把关；
    这里只做状态流转与重新校验、重新哈希。

    Args:
        path: 能力描述文件路径。
        anchors: 对应的锚点配置。

    Returns:
        激活后的能力描述。

    Raises:
        CapabilityError: 当前不是 ``draft``，或校验不通过。
    """

    capability = load_capability(path, anchors=anchors)
    if capability.lifecycle != "draft":
        raise CapabilityError(
            [f"only draft capabilities can be activated (current: {capability.lifecycle})"]
        )
    activated = capability.model_copy(update={"lifecycle": "active", "revision": None})
    return save_capability(activated, path, anchors=anchors)


def validate_workflow_against_capability(
    workflow: WorkflowContract,
    capability: InstrumentCapability,
    anchors: AnchorsContract,
) -> list[str]:
    """校验工作流是否只使用能力描述中已暴露的动作。

    Args:
        workflow: 工作流契约。
        capability: 能力描述。
        anchors: 锚点配置，用于计算生效风险级。

    Returns:
        问题列表；为空表示通过。
    """

    issues: list[str] = []
    if workflow.metadata.anchor_profile != capability.instrument_id:
        issues.append(
            "workflow.metadata.anchor_profile must match capability.instrument_id "
            f"'{capability.instrument_id}'"
        )
    for step in workflow.steps:
        if step.action == "wait":
            continue
        action = action_for_step(capability, step)
        if action is None:
            if capability.actions_for_anchor(step.anchor_id):
                issues.append(
                    f"step {step.id}: action '{step.action}' on anchor "
                    f"'{step.anchor_id}' is not exposed by the capability "
                    "(kind mismatch)"
                )
            else:
                issues.append(
                    f"step {step.id}: anchor '{step.anchor_id}' is not exposed "
                    "as a capability action"
                )
            continue
        anchor = anchors.anchor_for_view(step.view_id, step.anchor_id)
        risk = effective_risk_class(action, anchor)
        if risk == "R3":
            issues.append(
                f"step {step.id}: action '{action.id}' resolves to R3 and is "
                "outside the autonomous set"
            )
        # 只有会触碰仪器的步骤才需要对齐确认栅栏；OCR 观测步骤只是读。
        if (
            action.requires_confirmation
            and step.action != "ocr"
            and not step.requires_confirmation
        ):
            issues.append(
                f"step {step.id}: action '{action.id}' requires confirmation; "
                "set requires_confirmation: true on the step"
            )
        if step.action == "type" and action.parameters:
            issues.extend(_check_step_value(step, action))
    return issues


def _check_step_value(step: WorkflowStep, action: CapabilityAction) -> list[str]:
    """用动作的（单）参数规格检查 ``type`` 步骤的字面值；占位符留给 prepare 阶段。"""

    spec = action.parameters[0]
    value = step.value
    if isinstance(value, str) and "{" in value:
        return []
    if spec.type == "number" and isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return [
                f"step {step.id}: value '{value}' is not a number for "
                f"parameter '{spec.name}'"
            ]
    return [
        f"step {step.id}: {problem}"
        for problem in check_parameter_value(spec, value)
    ]


class CapabilityStore:
    """扫描工作区中每台仪器目录下的能力描述。"""

    def __init__(self, workspace_dir: str | Path) -> None:
        """初始化能力描述存储。

        Args:
            workspace_dir: 工作区目录。
        """

        self._workspace_dir = Path(workspace_dir)
        self._capabilities: dict[str, InstrumentCapability] = {}
        self._errors: dict[str, str] = {}

    @property
    def root(self) -> Path:
        """返回能力描述所在目录（``<workspace>/anchors``）。"""

        return self._workspace_dir / "anchors"

    def load_all(self) -> None:
        """加载全部能力描述；单个坏文件不阻断启动，错误记入 ``errors``。"""

        self._capabilities.clear()
        self._errors.clear()
        for path in sorted(self.root.glob(f"*/{CAPABILITY_FILE}")):
            try:
                capability = load_capability(path)
            except CapabilityError as exc:
                self._errors[str(path)] = "; ".join(exc.issues)
                continue
            self._capabilities[capability.instrument_id] = capability

    def get(self, instrument_id: str | None) -> InstrumentCapability | None:
        """返回指定仪器的能力描述；未编写时返回 None。"""

        return self._capabilities.get(instrument_id or "")

    def all(self) -> dict[str, InstrumentCapability]:
        """返回全部能力描述（按仪器 ID 索引的副本）。"""

        return dict(self._capabilities)

    @property
    def errors(self) -> dict[str, str]:
        """返回加载失败文件到原因的映射。"""

        return dict(self._errors)
