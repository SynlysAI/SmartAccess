"""eval case 运行器。

把 ``ai/harness/evals/cases/*.yaml`` 从文档场景变成可重复执行的检查：

1. 解析 ``inputs.anchors`` / ``inputs.workflow`` 并加载契约；
2. 若两者都存在，做标准化校验；
3. 若提供 ``inputs.ocr_script``，用脚本化 OCR 真跑一遍工作流，收集 trace；
4. 逐条评估 ``pass_criteria``，输出 ``EvalResult``。

设计类场景（01-05）只做结构检查；能力类场景（06-07）带 ``ocr_script``，
会真实走一遍编排器，但 OCR 结果由脚本给定，不依赖真机。
"""

from __future__ import annotations

import tempfile
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from smartaccess.shared.contracts import (
    AnchorsContract,
    EvalCaseContract,
    RunTraceRecord,
    WorkflowContract,
    load_yaml_contract,
    validate_workflow_against_anchors,
)

from .criteria import CRITERIA, EvalContext

REPO_ROOT = Path(__file__).resolve().parents[3]
CASES_DIR = REPO_ROOT / "ai/harness/evals/cases"


@dataclass(frozen=True, slots=True)
class CriterionResult:
    """单条通过标准的结果。"""

    name: str
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class EvalResult:
    """一个 eval case 的完整结果。"""

    scenario_id: str
    title: str
    passed: bool
    checks: tuple[CriterionResult, ...]
    metrics: dict[str, Any] = field(default_factory=dict)
    duration_seconds: float = 0.0
    error: str | None = None

    @property
    def failed_checks(self) -> tuple[str, ...]:
        """未通过的通过标准名称。"""

        return tuple(check.name for check in self.checks if not check.passed)

    def to_dict(self) -> dict[str, Any]:
        """转成可 JSON 序列化的字典。"""

        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "passed": self.passed,
            "checks": [
                {"name": c.name, "passed": c.passed, "detail": c.detail}
                for c in self.checks
            ],
            "metrics": dict(self.metrics),
            "duration_seconds": self.duration_seconds,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class OfflineRun:
    """一次离线工作流运行的事实：会话、trace、事件名序列。"""

    session: Any
    trace: list[RunTraceRecord]
    events: tuple[str, ...]
    duration_seconds: float = 0.0

    @property
    def run_status(self) -> str:
        """会话终态（``completed`` / ``failed`` / …）。"""

        return str(getattr(self.session.status, "value", self.session.status))


def run_workflow_offline(
    anchors: AnchorsContract,
    workflow: WorkflowContract,
    ocr_script: Mapping[str, str],
    *,
    case_id: str | None = None,
) -> OfflineRun:
    """在临时 stub 站点上以 ``shadow_dry_run`` 跑一遍工作流，OCR 由脚本给定。

    这里是离线评测与 Edge Evaluation 的共同底座：任何环境下都不会产生真实输入——
    自动化 provider 强制 ``stub``，运行模式强制 ``shadow_dry_run``（非 wait/ocr 步骤跳过执行器），
    OCR 观测按 ``ocr_script[anchor_id]`` 返回。临时工作区随会话销毁。

    Args:
        anchors: 设备锚点配置。
        workflow: 工作流。
        ocr_script: ``anchor_id → 文本``；缺省的锚点返回空串。
        case_id: 写进 trace 的用例 ID。

    Returns:
        运行事实。
    """

    from smartaccess.bootstrap import build_runtime_facade
    from smartaccess.runtime.application.ports import OcrReading
    from smartaccess.runtime.domain.run_session import RunContext
    from smartaccess.shared.config.settings import AppSettings

    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        # 显式 stub：避免默认 local OCR / real 自动化去初始化外部依赖或触碰桌面。
        facade = build_runtime_facade(
            AppSettings(
                workspace_dir=Path(tmp),
                ocr_mode="stub",
                automation_provider="stub",
            )
        )
        facade.save_instrument(anchors)

        automation = facade.providers().get("automation")
        if automation is not None and hasattr(automation, "_window_title"):
            title = anchors.window_signature.title_contains
            if title:
                automation._window_title = title

        def read_roi_text(*args, screenshot, anchor, roi=None):
            text = ocr_script.get(anchor.id, "")
            return OcrReading(
                roi=anchor.id,
                text=text,
                confidence=0.95 if text else 0.0,
            )

        facade._orchestrator._observer._vision.read_roi_text = read_roi_text

        events: list[str] = []
        facade.subscribe(lambda event: events.append(event.name.value))
        saved = facade.save_workflow(workflow)
        session = facade.start_run(
            workflow=saved,
            background=False,
            context=RunContext(mode="shadow_dry_run", case_id=case_id),
        )
        trace = list(facade.get_trace(session.session_id))
        return OfflineRun(
            session=session,
            trace=trace,
            events=tuple(events),
            duration_seconds=round(time.monotonic() - started, 3),
        )


_DOC_EXAMPLES = {
    "anchors.yaml": ("anchors", "docs/contracts/examples/anchors.yaml"),
    "workflow.yaml": ("workflow", "docs/contracts/examples/workflow.yaml"),
}


def _resolve_doc_inputs(ctx: EvalContext, inputs: dict) -> dict:
    """把 ``required_docs`` 里的裸文件名解析成仓库样例路径。

    早期 case 只写了 ``required_docs: [anchors.yaml]``，没有显式 ``inputs.anchors``。
    这里按约定补上，避免为了跑评测去改历史 case。
    """

    resolved = dict(inputs)
    required = [str(item) for item in (inputs.get("required_docs") or [])]
    for doc in required:
        entry = _DOC_EXAMPLES.get(doc)
        if entry and not resolved.get(entry[0]):
            resolved[entry[0]] = entry[1]
    return resolved


def _load_inputs(ctx: EvalContext) -> None:
    inputs = _resolve_doc_inputs(ctx, ctx.case.inputs or {})
    anchors_rel = inputs.get("anchors")
    workflow_rel = inputs.get("workflow")
    if anchors_rel:
        ctx.anchors = load_yaml_contract(ctx.repo_root / str(anchors_rel), AnchorsContract)
    if workflow_rel:
        ctx.workflow = load_yaml_contract(ctx.repo_root / str(workflow_rel), WorkflowContract)
    if ctx.anchors is not None and ctx.workflow is not None:
        ctx.issues = validate_workflow_against_anchors(ctx.workflow, ctx.anchors)


def _run_workflow(ctx: EvalContext, ocr_script: Mapping[str, str]) -> None:
    """用脚本化 OCR 真跑一遍工作流，收集 trace 与事件。"""

    run = run_workflow_offline(ctx.anchors, ctx.workflow, ocr_script, case_id=ctx.case.scenario.id)
    ctx.session = run.session
    ctx.events = list(run.events)
    ctx.trace = run.trace
    ctx.metrics["run_status"] = run.run_status
    ctx.metrics["trace_records"] = len(run.trace)


def _prepare(ctx: EvalContext) -> None:
    _load_inputs(ctx)
    ocr_script = (ctx.case.inputs or {}).get("ocr_script")
    if ocr_script and ctx.anchors is not None and ctx.workflow is not None:
        _run_workflow(ctx, ocr_script)


def run_case(
    case_path: str | Path,
    *,
    repo_root: str | Path | None = None,
) -> EvalResult:
    """运行单个 eval case。

    Args:
        case_path: case YAML 路径。
        repo_root: 仓库根目录，用于解析 ``inputs`` 里的相对路径。

    Returns:
        评测结果。
    """

    started = time.monotonic()
    path = Path(case_path)
    root = Path(repo_root) if repo_root else REPO_ROOT
    case = load_yaml_contract(path, EvalCaseContract)
    ctx = EvalContext(case=case, case_path=path, repo_root=root)

    error: str | None = None
    try:
        _prepare(ctx)
    except Exception as exc:  # noqa: BLE001 - 单个 case 失败不应中断整套
        error = f"{type(exc).__name__}: {exc}"

    checks: list[CriterionResult] = []
    for name in case.pass_criteria:
        func = CRITERIA.get(name)
        if func is None:
            checks.append(CriterionResult(name, False, "未注册的通过标准"))
            continue
        try:
            passed, detail = func(ctx)
        except Exception as exc:  # noqa: BLE001
            passed, detail = False, f"{type(exc).__name__}: {exc}"
        checks.append(CriterionResult(name, passed, detail))

    return EvalResult(
        scenario_id=case.scenario.id,
        title=case.scenario.title or case.scenario.id,
        passed=error is None and all(check.passed for check in checks),
        checks=tuple(checks),
        metrics=dict(ctx.metrics),
        duration_seconds=round(time.monotonic() - started, 3),
        error=error,
    )


def run_all_cases(
    cases_dir: str | Path | None = None,
    *,
    repo_root: str | Path | None = None,
) -> list[EvalResult]:
    """运行目录下全部 eval case。

    Args:
        cases_dir: case 目录，默认 ``ai/harness/evals/cases``。
        repo_root: 仓库根目录。

    Returns:
        按文件名排序的结果列表。
    """

    directory = Path(cases_dir) if cases_dir else CASES_DIR
    return [run_case(path, repo_root=repo_root) for path in sorted(directory.glob("*.yaml"))]


def iter_case_paths(cases_dir: str | Path | None = None) -> Iterable[Path]:
    """返回全部 case 路径，供 pytest 参数化使用。"""

    directory = Path(cases_dir) if cases_dir else CASES_DIR
    return sorted(directory.glob("*.yaml"))
