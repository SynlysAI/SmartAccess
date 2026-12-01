"""按 artifact 白名单的确定性 mutation 应用。

三条硬规则：

1. **只认白名单 op**：``MUTATION_OPS_BY_ARTIFACT`` 之外的一律 ``MUTATION_OP_NOT_ALLOWED``；
2. **在字典投影上原子应用**：任一 op 失败，整条提案不产生候选；
3. **应用后必须复验**：anchor / workflow / parser 各自走既有契约加载器
   （自动继承 R3 拒绝、引用闭合、能力对齐、引擎配置模型等全部现有规则）。

这里没有任何模型调用、网络或设备 I/O；mutation 永远不会执行代码。
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from smartaccess.shared.contracts.anchors import AnchorsContract
from smartaccess.shared.contracts.capability import InstrumentCapability
from smartaccess.shared.contracts.evolution.proposal import (
    MUTATION_OPS_BY_ARTIFACT,
    RISK_ORDER,
)
from smartaccess.shared.contracts.workflow import WorkflowContract

from .anchor import apply_anchor_op
from .errors import MutationError
from .parser import apply_parser_op
from .workflow import apply_workflow_op


@dataclass(frozen=True, slots=True)
class MutationOutcome:
    """应用结果：候选文档、已应用的 op、被触碰的目标 ID。"""

    candidate: dict[str, Any]
    applied: tuple[dict[str, Any], ...]
    touched_ids: tuple[str, ...] = ()


@dataclass(slots=True)
class RevalidatedArtifact:
    """复验后的模型与其 revision。"""

    artifact_type: str
    model: Any
    revision: str
    issues: list[str] = field(default_factory=list)


_APPLIERS = {
    "anchor": apply_anchor_op,
    "workflow": apply_workflow_op,
    "parser": apply_parser_op,
}


def apply_mutation(
    artifact_type: str,
    document: Mapping[str, Any],
    ops: Sequence[Any],
) -> MutationOutcome:
    """按序把 op 应用到产物文档的副本上。

    Args:
        artifact_type: ``anchor`` / ``workflow`` / ``parser``。
        document: 当前产物的 ``model_dump(mode="json")`` 投影。
        ops: 已通过 pydantic 校验的 op 模型列表。

    Returns:
        候选文档与审计信息。

    Raises:
        MutationError: op 不在白名单、目标不存在、前置不满足或结果不可复验。
    """

    allowed = MUTATION_OPS_BY_ARTIFACT.get(artifact_type, ())
    applier = _APPLIERS.get(artifact_type)
    if applier is None:
        raise MutationError("MUTATION_OP_NOT_ALLOWED", f"unknown artifact_type {artifact_type!r}")

    candidate = copy.deepcopy(dict(document))
    applied: list[dict[str, Any]] = []
    touched: list[str] = []
    for op in ops:
        name = str(getattr(op, "op", ""))
        if name not in allowed:
            raise MutationError(
                "MUTATION_OP_NOT_ALLOWED",
                f"op '{name}' is not allowed on artifact_type '{artifact_type}'",
                {"op": name, "allowed": list(allowed)},
            )
        target_id = applier(candidate, op)
        if target_id and target_id not in touched:
            touched.append(target_id)
        applied.append(op.model_dump(mode="json", exclude_none=True))
    return MutationOutcome(candidate=candidate, applied=tuple(applied), touched_ids=tuple(touched))


def revalidate(
    artifact_type: str,
    candidate: Mapping[str, Any],
    *,
    anchors: AnchorsContract | None,
    capability: InstrumentCapability | None,
) -> RevalidatedArtifact:
    """用既有契约加载器复验候选文档，并返回其 revision。

    anchor / workflow 的 revision 是 ``content_revision``；parser 是 ``config_hash``。
    """

    try:
        if artifact_type == "anchor":
            model = AnchorsContract.model_validate(candidate)
            return RevalidatedArtifact("anchor", model, model.content_revision)
        if artifact_type == "workflow":
            from smartaccess.shared.contracts.validation import (
                validate_workflow_against_anchors,
            )
            from smartaccess.station.capability import (
                validate_workflow_against_capability,
            )

            model = WorkflowContract.model_validate(candidate)
            issues = list(validate_workflow_against_anchors(model, anchors))
            if capability is not None and anchors is not None:
                issues.extend(validate_workflow_against_capability(model, capability, anchors))
            if issues:
                raise MutationError(
                    "MUTATION_PRECONDITION_FAILED",
                    "mutated workflow no longer validates against anchors / capability",
                    {"issues": issues},
                )
            return RevalidatedArtifact("workflow", model, model.content_revision)
        if artifact_type == "parser":
            from smartaccess.data_intelligence.parser_registry import ParserSpec

            spec = ParserSpec.model_validate(candidate)
            return RevalidatedArtifact("parser", spec, spec.config_hash)
    except ValidationError as exc:
        raise MutationError(
            "MUTATION_PRECONDITION_FAILED",
            f"mutated {artifact_type} no longer satisfies its contract",
            {"errors": exc.errors(include_url=False)},
        ) from exc
    raise MutationError("MUTATION_OP_NOT_ALLOWED", f"unknown artifact_type {artifact_type!r}")


def check_invariants(
    artifact_type: str,
    base: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> list[str]:
    """安全不变量：即便 op 白名单被扩展，这些底线也不允许被突破。"""

    if artifact_type == "anchor":
        return _anchor_invariants(base, candidate)
    if artifact_type == "workflow":
        return _workflow_invariants(base, candidate)
    if artifact_type == "parser":
        return _parser_invariants(base, candidate)
    return [f"unknown artifact_type {artifact_type!r}"]


def effective_risk(
    artifact_type: str,
    candidate: Mapping[str, Any],
    touched_ids: Sequence[str],
    *,
    anchors: AnchorsContract | None,
    capability: InstrumentCapability | None,
) -> str:
    """服务端推算提案的有效风险级（声明值不得低于它）。"""

    if artifact_type == "anchor":
        by_id = {str(item.get("id")): item for item in candidate.get("anchors") or []}
        levels = [
            RISK_ORDER.get(str(by_id[i].get("risk_class", "R1")), 1)
            for i in touched_ids
            if i in by_id
        ]
        return f"R{max(levels) if levels else 1}"
    if artifact_type == "workflow":
        return _workflow_effective_risk(candidate, touched_ids, anchors=anchors, capability=capability)
    return "R0"


# ------------------------------------------------------------------ invariants


def _anchor_invariants(base: Mapping[str, Any], candidate: Mapping[str, Any]) -> list[str]:
    base_by_id = {str(item.get("id")): item for item in base.get("anchors") or []}
    cand_by_id = {str(item.get("id")): item for item in candidate.get("anchors") or []}
    problems: list[str] = []
    if set(base_by_id) != set(cand_by_id):
        problems.append("anchor set changed: anchors may only be retuned, not added or removed")
    for anchor_id, before in base_by_id.items():
        after = cand_by_id.get(anchor_id)
        if after is None:
            continue
        if before.get("precheck") is not None and after.get("precheck") is None:
            problems.append(f"anchor '{anchor_id}': precheck removed")
        problems.extend(_risk_problems(anchor_id, before, after))
    # views[].anchors 是同一批锚点的运行时投影，必须与顶层一致地遵守风险规则。
    for before_view, after_view in zip(base.get("views") or [], candidate.get("views") or [], strict=False):
        before_by_id = {str(item.get("id")): item for item in (before_view or {}).get("anchors") or []}
        for after in (after_view or {}).get("anchors") or []:
            anchor_id = str(after.get("id"))
            before = before_by_id.get(anchor_id)
            if before is not None:
                problems.extend(_risk_problems(f"{anchor_id}@{after_view.get('view_id')}", before, after))
    return problems


def _risk_problems(label: str, before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    before_risk = RISK_ORDER.get(str(before.get("risk_class", "R1")), 1)
    after_risk = RISK_ORDER.get(str(after.get("risk_class", "R1")), 1)
    problems: list[str] = []
    if after_risk < before_risk:
        problems.append(f"anchor '{label}': risk_class lowered R{before_risk} -> R{after_risk}")
    if after_risk == 3:
        problems.append(f"anchor '{label}': R3 is outside the autonomous set")
    return problems


_WORKFLOW_FROZEN_STEP_FIELDS = ("action", "anchor_id", "view_id", "value", "requires_confirmation")


def _workflow_invariants(base: Mapping[str, Any], candidate: Mapping[str, Any]) -> list[str]:
    before_steps = list(base.get("steps") or [])
    after_steps = list(candidate.get("steps") or [])
    if [str(s.get("id")) for s in before_steps] != [str(s.get("id")) for s in after_steps]:
        return ["workflow steps may only be retuned, not added, removed or reordered"]
    problems: list[str] = []
    for before, after in zip(before_steps, after_steps, strict=True):
        step_id = str(after.get("id"))
        for key in _WORKFLOW_FROZEN_STEP_FIELDS:
            if before.get(key) != after.get(key):
                problems.append(f"step '{step_id}': field '{key}' is not mutable by proposal")
        if bool(before.get("requires_confirmation")) and not bool(after.get("requires_confirmation")):
            problems.append(f"step '{step_id}': requires_confirmation cannot be turned off")
    return problems


_PARSER_FROZEN_FIELDS = ("id", "version", "kind", "schema_ref", "formats")


def _parser_invariants(base: Mapping[str, Any], candidate: Mapping[str, Any]) -> list[str]:
    return [
        f"parser field '{key}' is not mutable by proposal"
        for key in _PARSER_FROZEN_FIELDS
        if base.get(key) != candidate.get(key)
    ]


def _workflow_effective_risk(
    candidate: Mapping[str, Any],
    touched_ids: Sequence[str],
    *,
    anchors: AnchorsContract | None,
    capability: InstrumentCapability | None,
) -> str:
    from smartaccess.shared.contracts.workflow import WorkflowStep
    from smartaccess.station.capability import action_for_step, effective_risk_class

    steps = {str(step.get("id")): step for step in candidate.get("steps") or []}
    levels: list[int] = []
    for step_id in touched_ids:
        raw = steps.get(step_id)
        if raw is None:
            continue
        try:
            step = WorkflowStep.model_validate(raw)
        except ValidationError:
            levels.append(1)
            continue
        anchor = anchors.anchor_for_view(step.view_id, step.anchor_id) if anchors is not None else None
        if capability is not None:
            action = action_for_step(capability, step)
            level = (
                effective_risk_class(action, anchor)
                if action is not None
                else (anchor.risk_class if anchor is not None else "R1")
            )
            levels.append(RISK_ORDER.get(level, 1))
        else:
            levels.append(RISK_ORDER.get(anchor.risk_class if anchor else "R1", 1))
    return f"R{max(levels) if levels else 1}"

