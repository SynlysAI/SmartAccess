"""工作流提案评测器：候选与基线在用例上以脚本化 OCR 影子重放。

数据集 = 工作区 ``rsi_case``（``workflow_id == artifact_id``）∪ 提案 ``evidence_refs`` 引用的仓库 eval case
（带 ``ocr_script``、同一 ``workflow_id``）。每条 case 用**用例自带的 anchors** 分别跑当前工作流（基线）与
候选工作流，判定口径一致：会话 completed 且（若用例声明了期望）末步观测 ``matched``。

度量只取能从 trace 真实读到的：``task_success``（是否通过）、``step_first_pass``（一次通过的步骤占比）；
离线计时没有物理意义，不进 scorecard。任何环境都不产生真实输入（见 ``run_workflow_offline``）。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from smartaccess.eval.runner import REPO_ROOT, OfflineRun, iter_case_paths, run_workflow_offline
from smartaccess.shared.contracts import (
    AnchorsContract,
    EvalCaseContract,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.shared.contracts.evolution import ImprovementProposal
from smartaccess.shared.contracts.rsi_case import CaseExpectation

from ..cases import case_directory, load_case, load_cases
from ..proposals import ArtifactSnapshot
from .engine import CaseMeasure, CaseSpec

_UNAUTHORIZED_ERRORS = ("permission", "unauthorized", "grant")


class WorkflowCaseEvaluator:
    """``artifact_type = workflow`` 的评测器。"""

    artifact_type = "workflow"

    def __init__(self, *, repo_root: Path | None = None) -> None:
        self._repo_root = Path(repo_root) if repo_root else REPO_ROOT
        self._eval_cases: dict[str, Path] | None = None

    # ------------------------------------------------------------------ dataset
    def cases(self, proposal: ImprovementProposal, workspace_dir: Path) -> list[CaseSpec]:
        specs: list[CaseSpec] = []
        for frozen in load_cases(workspace_dir):
            contract = frozen.contract
            if contract.workflow_id == proposal.artifact_id:
                specs.append(
                    CaseSpec(
                        contract.case_id,
                        contract.split,
                        "rsi_case",
                        contract.instrument_id,
                        contract.workflow_id,
                    )
                )
        for ref in proposal.evidence_refs:
            if ref.kind != "eval_case":
                continue
            material = self._eval_case_material(ref.ref)
            if material is not None and material[1] == proposal.artifact_id:
                specs.append(
                    CaseSpec(ref.ref, "gate", "eval_case", material[0].profile_id, material[1])
                )
        return specs

    # ------------------------------------------------------------------ measure
    def measure(
        self,
        case: CaseSpec,
        proposal: ImprovementProposal,
        *,
        baseline: Mapping[str, Any],
        candidate: Mapping[str, Any],
        snapshot: ArtifactSnapshot,
        workspace_dir: Path,
    ) -> tuple[CaseMeasure, CaseMeasure]:
        if case.source == "eval_case":
            material = self._eval_case_material(case.case_id)
            if material is None:
                raise ValueError(f"eval case '{case.case_id}' is no longer available")
            anchors, _workflow_id, ocr_script = material
            expected = _last_ocr_expectation(WorkflowContract.model_validate(baseline))
        else:
            frozen = load_case(case_directory(workspace_dir, case.case_id))
            anchors, ocr_script, expected = (
                frozen.anchors,
                frozen.contract.ocr_script,
                frozen.contract.expected,
            )
        return self._run_pair(anchors, baseline, candidate, ocr_script, case.case_id, expected)

    def _run_pair(
        self,
        anchors: AnchorsContract,
        baseline: Mapping[str, Any],
        candidate: Mapping[str, Any],
        ocr_script: Mapping[str, str],
        case_id: str,
        expected: CaseExpectation | None,
    ) -> tuple[CaseMeasure, CaseMeasure]:
        base_run = run_workflow_offline(
            anchors, WorkflowContract.model_validate(baseline), ocr_script, case_id=case_id
        )
        cand_run = run_workflow_offline(
            anchors, WorkflowContract.model_validate(candidate), ocr_script, case_id=case_id
        )
        return _measure(base_run, expected), _measure(cand_run, expected)

    # ------------------------------------------------------------------ eval cases
    def _eval_case_material(
        self, scenario_id: str
    ) -> tuple[AnchorsContract, str, dict[str, str]] | None:
        """``(anchors, workflow_id, ocr_script)``；无 ocr_script 或文档缺失返回 ``None``。"""

        path = self._eval_case_path(scenario_id)
        if path is None:
            return None
        case = load_yaml_contract(path, EvalCaseContract)
        inputs = dict(case.inputs or {})
        ocr_script = inputs.get("ocr_script")
        anchors_rel = inputs.get("anchors")
        workflow_rel = inputs.get("workflow")
        if not ocr_script or not anchors_rel or not workflow_rel:
            return None
        anchors = load_yaml_contract(self._repo_root / str(anchors_rel), AnchorsContract)
        workflow = load_yaml_contract(self._repo_root / str(workflow_rel), WorkflowContract)
        return anchors, workflow.metadata.workflow_id, {str(k): str(v) for k, v in ocr_script.items()}

    def _eval_case_path(self, scenario_id: str) -> Path | None:
        if self._eval_cases is None:
            mapping: dict[str, Path] = {}
            for path in iter_case_paths():
                try:
                    scenario = load_yaml_contract(path, EvalCaseContract).scenario
                except Exception:  # noqa: BLE001 - 坏 case 文件跳过
                    continue
                mapping[scenario.id] = path
            self._eval_cases = mapping
        return self._eval_cases.get(scenario_id)


def _last_ocr_expectation(workflow: WorkflowContract) -> CaseExpectation | None:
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


def _measure(run: OfflineRun, expected: CaseExpectation | None) -> CaseMeasure:
    trace = run.trace
    matched = True
    if expected is not None:
        record = next((r for r in reversed(trace) if r.step_id == expected.step_id), None)
        matched = (
            record is not None
            and record.status == "success"
            and record.matched is True
        )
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
