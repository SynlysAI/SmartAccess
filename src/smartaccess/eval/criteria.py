"""eval case 的通过标准实现。

每个 criterion 是一个纯函数：``(EvalContext) -> (passed, detail)``。
设计类场景（01-05）检查契约与结构；能力类场景（06-07）由 runner 真跑一遍
工作流后检查 trace 事实。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from smartaccess.shared.contracts import (
    AnchorsContract,
    EvalCaseContract,
    RunTraceRecord,
    WorkflowContract,
    load_jsonl_contracts,
    load_yaml_contract,
    validate_workflow_against_anchors,
)
from smartaccess.shared.contracts.workflow import EXECUTABLE_WORKFLOW_ACTIONS

_ALLOWED_ACTIONS = frozenset(EXECUTABLE_WORKFLOW_ACTIONS) | {"ocr", "wait"}


@dataclass
class EvalContext:
    """一次评测的共享上下文。"""

    case: EvalCaseContract
    case_path: Path
    repo_root: Path
    anchors: AnchorsContract | None = None
    workflow: WorkflowContract | None = None
    issues: list[str] = field(default_factory=list)
    session: Any | None = None
    events: list[str] = field(default_factory=list)
    trace: list[RunTraceRecord] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


Criterion = Callable[[EvalContext], "tuple[bool, str]"]

CRITERIA: dict[str, Criterion] = {}


def criterion(name: str) -> Callable[[Criterion], Criterion]:
    """注册一个通过标准。"""

    def decorator(func: Criterion) -> Criterion:
        CRITERIA[name] = func
        return func

    return decorator


def _anchor_map(anchors: AnchorsContract) -> dict[str, Any]:
    return {anchor.id: anchor for anchor in anchors.anchors}


def _has_observe_region(anchor: Any) -> bool:
    return getattr(anchor, "observe_region", None) is not None


def _load_example_trace(repo_root: Path, relative: str) -> list[RunTraceRecord]:
    return load_jsonl_contracts(repo_root / relative, RunTraceRecord)


def _fixture_paths(case: EvalCaseContract, key: str) -> list[str]:
    values = (case.fixtures or {}).get(key) or []
    return [str(value) for value in values]


# ------------------------------------------------------------------ 01 接入


@criterion("anchors_contains_window_signature")
def _anchors_contains_window_signature(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.anchors is None:
        return False, "anchors.yaml 未加载"
    signature = ctx.anchors.window_signature
    ok = bool(signature.title_contains or signature.process_name)
    return ok, f"title_contains={signature.title_contains!r}, process_name={signature.process_name!r}"


@criterion("anchors_include_supported_actions")
def _anchors_include_supported_actions(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.anchors is None:
        return False, "anchors.yaml 未加载"
    missing = [
        anchor.id
        for anchor in ctx.anchors.anchors
        if not getattr(anchor, "supported_actions", None)
    ]
    return not missing, f"缺少 supported_actions: {missing}" if missing else "全部锚点均已声明动作"


@criterion("regions_include_pixel_and_normalized_coordinates")
def _regions_include_both_coordinates(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.anchors is None:
        return False, "anchors.yaml 未加载"
    problems: list[str] = []
    for anchor in ctx.anchors.anchors:
        regions = [("action_region", anchor.action_region)]
        observe = getattr(anchor, "observe_region", None)
        if observe:
            regions.append(("observe_region", observe))
        for label, region in regions:
            pixel = getattr(region, "pixel", None) or (region.get("pixel") if isinstance(region, dict) else None)
            normalized = getattr(region, "normalized", None) or (
                region.get("normalized") if isinstance(region, dict) else None
            )
            if not pixel or not normalized:
                problems.append(f"{anchor.id}.{label}")
    return not problems, f"缺少双坐标: {problems}" if problems else "全部区域同时含 pixel 与 normalized"


@criterion("related_agents_defined")
def _related_agents_defined(ctx: EvalContext) -> tuple[bool, str]:
    paths = _fixture_paths(ctx.case, "related_agents")
    if not paths:
        return True, "该场景未声明 related_agents"
    missing = [path for path in paths if not (ctx.repo_root / path).is_file()]
    return not missing, f"缺失文件: {missing}" if missing else f"全部存在: {paths}"


# ------------------------------------------------------------ 02 工作流生成


@criterion("workflow_steps_use_known_primitives")
def _steps_use_known_primitives(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.workflow is None:
        return False, "workflow.yaml 未加载"
    unknown = [step.action for step in ctx.workflow.steps if step.action not in _ALLOWED_ACTIONS]
    return not unknown, f"未知动作: {unknown}" if unknown else "全部步骤使用已注册动作原语"


@criterion("each_action_supported_by_anchor")
def _each_action_supported(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.workflow is None or ctx.anchors is None:
        return False, "workflow 或 anchors 未加载"
    anchors = _anchor_map(ctx.anchors)
    problems: list[str] = []
    for step in ctx.workflow.steps:
        anchor = anchors.get(step.anchor_id or "")
        if anchor is None:
            problems.append(f"{step.id}: 未知锚点 {step.anchor_id}")
            continue
        if step.action in {"ocr", "wait"}:
            continue
        supported = getattr(anchor, "supported_actions", None) or []
        if step.action not in supported:
            problems.append(f"{step.id}: {step.action} 不在 {anchor.id} 的 {list(supported)} 内")
    return not problems, "; ".join(problems) if problems else "每个动作都在锚点能力内"


@criterion("ocr_steps_have_observe_region")
def _ocr_steps_have_observe_region(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.workflow is None or ctx.anchors is None:
        return False, "workflow 或 anchors 未加载"
    anchors = _anchor_map(ctx.anchors)
    problems = [
        f"{step.id}: 锚点 {step.anchor_id} 缺少 observe_region"
        for step in ctx.workflow.steps
        if step.action == "ocr"
        and not _has_observe_region(anchors.get(step.anchor_id or ""))
    ]
    return not problems, "; ".join(problems) if problems else "所有 ocr 步骤都有观测区"


@criterion("no_manual_result_fields_declared")
def _no_manual_result_fields(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.workflow is None:
        return False, "workflow.yaml 未加载"
    outputs = list(ctx.workflow.outputs)
    return not outputs, f"仍声明手工结果: {[o.key for o in outputs]}" if outputs else "未声明手工结果字段"


# ------------------------------------------------------------ 03 运行时观测


@criterion("observer_has_defined_inputs_and_trace_facts")
def _observer_has_inputs_and_facts(ctx: EvalContext) -> tuple[bool, str]:
    observer = ctx.repo_root / "src/smartaccess/runtime/orchestration/observer.py"
    if not observer.is_file():
        return False, "缺少 observer.py"
    source = observer.read_text(encoding="utf-8")
    if "def observe_anchor" not in source:
        return False, "observer 未定义 observe_anchor"
    missing = [
        name
        for name in ("expected_text", "actual_text", "matched", "screenshot_path")
        if name not in RunTraceRecord.model_fields
    ]
    return not missing, f"trace 缺少字段: {missing}" if missing else "观测输入与 trace 事实字段齐备"


@criterion("ocr_hit_success_path_defined")
def _ocr_hit_success_path(ctx: EvalContext) -> tuple[bool, str]:
    try:
        records = _load_example_trace(ctx.repo_root, "docs/contracts/examples/run_trace.jsonl")
    except Exception as exc:  # noqa: BLE001
        return False, f"加载样例 trace 失败: {exc}"
    hit = next((r for r in records if r.matched is True), None)
    if hit is None:
        return False, "样例 trace 中没有 matched=true 的记录"
    return True, f"{hit.step_id}: expected={hit.expected_text!r}, actual={hit.actual_text!r}"


@criterion("ocr_timeout_failure_path_defined")
def _ocr_timeout_failure_path(ctx: EvalContext) -> tuple[bool, str]:
    try:
        records = _load_example_trace(
            ctx.repo_root, "docs/contracts/examples/run_trace.station.jsonl"
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"加载样例 trace 失败: {exc}"
    timed_out = next((r for r in records if r.status == "timeout"), None)
    if timed_out is None:
        return False, "样例 trace 中没有 timeout 记录"
    return True, f"{timed_out.step_id}: failure_class={timed_out.failure_class}"


@criterion("default_wait_without_observe_region_defined")
def _default_wait_defined(ctx: EvalContext) -> tuple[bool, str]:
    workflow = ctx.workflow
    if workflow is None:
        workflow = load_yaml_contract(
            ctx.repo_root / "docs/contracts/examples/workflow.yaml", WorkflowContract
        )
    fixed = [
        step.id
        for step in workflow.steps
        if step.match_mode == "none" and (step.wait_seconds or 0) > 0
    ]
    return bool(fixed), f"固定等待步骤: {fixed}" if fixed else "没有无观测的固定等待步骤"


# ------------------------------------------------------------ 04 异常恢复


@criterion("recovery_policy_referenced")
def _recovery_policy_referenced(ctx: EvalContext) -> tuple[bool, str]:
    memory = ctx.repo_root / "ai/memory/product/failure-recovery-rules.md"
    if not memory.is_file():
        return False, "缺少 failure-recovery-rules.md"
    from smartaccess.runtime.orchestration.recovery import RecoveryEngine

    if not hasattr(RecoveryEngine, "decide"):
        return False, "RecoveryEngine 未定义 decide"
    return True, "恢复规则 memory 与 RecoveryEngine.decide 均存在"


@criterion("manual_confirmation_path_defined")
def _manual_confirmation_path(ctx: EvalContext) -> tuple[bool, str]:
    from smartaccess.runtime.domain.incident import DEFAULT_RECOVERY, RecoveryAction

    manual = [
        incident.value
        for incident, action in DEFAULT_RECOVERY.items()
        if action == RecoveryAction.MANUAL_CONFIRM
    ]
    if not manual:
        return False, "没有 IncidentType 映射到人工确认"
    return True, f"人工确认路径: {manual}"


# ------------------------------------------------------------ 05 平台同步


@criterion("endpoint_map_present")
def _endpoint_map_present(ctx: EvalContext) -> tuple[bool, str]:
    from smartaccess.shared.contracts import PlatformAdapterContract, load_yaml_contract

    path = ctx.repo_root / "docs/contracts/examples/platform_adapter.yaml"
    adapter = load_yaml_contract(path, PlatformAdapterContract)
    endpoints = adapter.endpoint_map.model_dump(exclude_none=True)
    return bool(endpoints), f"endpoint_map 键: {sorted(endpoints)}"


@criterion("field_map_present")
def _field_map_present(ctx: EvalContext) -> tuple[bool, str]:
    from smartaccess.shared.contracts import PlatformAdapterContract, load_yaml_contract

    path = ctx.repo_root / "docs/contracts/examples/platform_adapter.yaml"
    adapter = load_yaml_contract(path, PlatformAdapterContract)
    return bool(adapter.field_map), f"field_map 键: {sorted(adapter.field_map)}"


@criterion("retry_policy_present")
def _retry_policy_present(ctx: EvalContext) -> tuple[bool, str]:
    from smartaccess.shared.contracts import PlatformAdapterContract, load_yaml_contract

    path = ctx.repo_root / "docs/contracts/examples/platform_adapter.yaml"
    adapter = load_yaml_contract(path, PlatformAdapterContract)
    return adapter.retry_policy is not None, f"retry_policy={adapter.retry_policy}"


@criterion("template_sync_endpoints_present")
def _template_sync_endpoints(ctx: EvalContext) -> tuple[bool, str]:
    from smartaccess.shared.contracts import PlatformAdapterContract, load_yaml_contract

    path = ctx.repo_root / "docs/contracts/examples/platform_adapter.yaml"
    adapter = load_yaml_contract(path, PlatformAdapterContract)
    required = {"fetch_task", "fetch_template", "publish_template", "upload_status", "upload_trace"}
    endpoints = adapter.endpoint_map.model_dump(exclude_none=True)
    missing = sorted(required - set(endpoints))
    return not missing, f"缺少端点: {missing}" if missing else "模板同步端点齐备"


@criterion("results_derived_from_run_trace")
def _results_derived_from_trace(ctx: EvalContext) -> tuple[bool, str]:
    try:
        records = _load_example_trace(ctx.repo_root, "docs/contracts/examples/run_trace.jsonl")
    except Exception as exc:  # noqa: BLE001
        return False, f"加载样例 trace 失败: {exc}"
    facts = [r for r in records if r.actual_text is not None and r.screenshot_path]
    return bool(facts), f"含 OCR 事实与截图的记录数: {len(facts)}"


# ------------------------------------------------------- 06 / 07 能力场景


@criterion("serial_udp_anchor_profile_loads")
def _serial_profile_loads(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.anchors is None:
        return False, "anchors.yaml 未加载"
    ok = ctx.anchors.profile_id == "serial_debug_assistant_udp"
    return ok, f"profile_id={ctx.anchors.profile_id!r}"


@criterion("calculator_anchor_profile_loads")
def _calculator_profile_loads(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.anchors is None:
        return False, "anchors.yaml 未加载"
    ok = ctx.anchors.profile_id == "通用-演示环境-Windows计算器-01"
    return ok, f"profile_id={ctx.anchors.profile_id!r}"


@criterion("workflow_standardization_passes")
def _workflow_standardization_passes(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.workflow is None or ctx.anchors is None:
        return False, "workflow 或 anchors 未加载"
    issues = validate_workflow_against_anchors(ctx.workflow, ctx.anchors)
    return not issues, "; ".join(issues) if issues else "标准化检查通过"


@criterion("open_service_step_uses_ocr_observe_region")
def _open_service_uses_observe_region(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.workflow is None or ctx.anchors is None:
        return False, "workflow 或 anchors 未加载"
    anchors = _anchor_map(ctx.anchors)
    step = next((s for s in ctx.workflow.steps if s.expected_text == "UDP"), None)
    if step is None:
        return False, "找不到期望 UDP 的步骤"
    anchor = anchors.get(step.anchor_id or "")
    ok = step.action == "ocr" and anchor is not None and _has_observe_region(anchor)
    return ok, f"{step.id}: action={step.action}, anchor={step.anchor_id}"


@criterion("send_step_records_payload_ocr_fact")
def _send_step_records_payload(ctx: EvalContext) -> tuple[bool, str]:
    if not ctx.trace:
        return False, "没有运行 trace（需要 ocr_script 与可运行的 workflow）"
    record = next((r for r in ctx.trace if r.expected_text == "SmartAccess UDP validation"), None)
    if record is None:
        return False, "trace 中没有发送步骤的 OCR 事实"
    ok = record.matched is True and bool(record.actual_text)
    return ok, f"{record.step_id}: expected={record.expected_text!r}, actual={record.actual_text!r}"


@criterion("final_step_expected_text_is_46")
def _final_step_expects_46(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.workflow is None:
        return False, "workflow.yaml 未加载"
    last = ctx.workflow.steps[-1] if ctx.workflow.steps else None
    if last is None:
        return False, "workflow 没有步骤"
    ok = str(last.expected_text) == "46"
    return ok, f"{last.id}: expected_text={last.expected_text!r}"


@criterion("final_step_uses_ocr_observe_region")
def _final_step_uses_observe_region(ctx: EvalContext) -> tuple[bool, str]:
    if ctx.workflow is None or ctx.anchors is None:
        return False, "workflow 或 anchors 未加载"
    anchors = _anchor_map(ctx.anchors)
    last = ctx.workflow.steps[-1] if ctx.workflow.steps else None
    if last is None:
        return False, "workflow 没有步骤"
    anchor = anchors.get(last.anchor_id or "")
    ok = last.action == "ocr" and anchor is not None and _has_observe_region(anchor)
    return ok, f"{last.id}: action={last.action}, anchor={last.anchor_id}"


# ------------------------------------------------------------ 通用：末步期望文本由 case 声明


@criterion("final_step_expected_text_observed")
def _final_step_expected_text_observed(ctx: EvalContext) -> tuple[bool, str]:
    """末步 OCR 的期望文本取自 ``inputs.expected_final_text``，并要求 trace 中真实观测到。

    与 ``final_step_expected_text_is_46`` 等按场景写死的判据不同，任何 case 只要在
    ``inputs`` 里声明 ``expected_final_text`` 即可复用；未声明视为判据配置错误。
    """

    expected = (ctx.case.inputs or {}).get("expected_final_text")
    if not expected:
        return False, "case 未声明 inputs.expected_final_text"
    if ctx.workflow is None or not ctx.workflow.steps:
        return False, "workflow.yaml 未加载或没有步骤"
    last = ctx.workflow.steps[-1]
    if last.action != "ocr" or str(last.expected_text) != str(expected):
        return False, f"{last.id}: action={last.action}, expected_text={last.expected_text!r}"
    if not ctx.trace:
        return False, "没有运行 trace（需要 ocr_script 与可运行的 workflow）"
    record = next((r for r in ctx.trace if r.step_id == last.id), None)
    if record is None:
        return False, f"trace 中没有步骤 {last.id} 的记录"
    ok = record.matched is True and bool(record.actual_text)
    return ok, f"{record.step_id}: expected={record.expected_text!r}, actual={record.actual_text!r}"
