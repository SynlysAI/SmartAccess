"""M3-5：工作流提案评测器——rsi_case / eval_case 数据集、基线 vs 候选影子重放、离线永不真实输入。"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import yaml

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.eval.runner import run_workflow_offline
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunContext
from smartaccess.runtime.evolution import freeze_case_from_session
from smartaccess.runtime.evolution.evaluation.workflow_case import WorkflowCaseEvaluator
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import AnchorsContract, WorkflowContract, load_yaml_contract
from smartaccess.shared.contracts.evolution import ImprovementProposal

REPO_ROOT = Path(__file__).resolve().parents[3]
FEISHU = REPO_ROOT / "docs/contracts/examples/feishu_lark"
NOW = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
SCRIPT = {"search_results": "搜索结果\nRSI 站端智能 测试群\nRSI"}

TINY_STRICT = """
metadata:
  workflow_id: wf_feishu_tiny
  anchor_profile: 飞书-Linux-X11-01
  author: smartaccess
  lifecycle_state: Standardized
  experiment_type: ui_automation_smoke
steps:
  - id: open_search
    anchor_id: search_box
    action: click
    match_mode: none
    wait_seconds: 0
  - id: observe_results
    anchor_id: search_results
    action: ocr
    expected_text: "RSI"
    match_mode: equals
    timeout_seconds: 0.6
    poll_interval_seconds: 0.1
"""


def _station(workspace: Path):
    facade = build_runtime_facade(
        AppSettings(workspace_dir=workspace, ocr_mode="stub", automation_provider="stub")
    )
    anchors = load_yaml_contract(FEISHU / "anchors.yaml", AnchorsContract)
    facade.save_instrument(anchors)
    facade.providers()["automation"]._window_title = anchors.window_signature.title_contains

    def read_roi_text(*args, screenshot, anchor, roi=None):
        text = SCRIPT.get(anchor.id, "")
        return OcrReading(roi=anchor.id, text=text, confidence=0.95 if text else 0.0)

    facade._orchestrator._observer._vision.read_roi_text = read_roi_text
    strict = facade.save_workflow(WorkflowContract.model_validate(yaml.safe_load(TINY_STRICT)))
    return facade, anchors, strict


def _run_strict(facade, strict):
    return facade.start_run(
        workflow=strict, background=False, context=RunContext(mode="shadow_dry_run")
    )


def _clone_case(directory: Path, new_id: str) -> None:
    target = directory.parent / new_id
    shutil.copytree(directory, target)
    case_path = target / "case.yaml"
    doc = yaml.safe_load(case_path.read_text(encoding="utf-8"))
    doc["case_id"] = new_id
    case_path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _proposal(strict, **overrides) -> ImprovementProposal:
    payload = {
        "proposal_id": "prop_wf_001",
        "source_system": "science_discovery",
        "artifact_type": "workflow",
        "artifact_id": strict.metadata.workflow_id,
        "base_revision": strict.content_revision,
        "mutation": [
            {"op": "set_match_mode", "step_id": "observe_results", "match_mode": "contains"}
        ],
        "evidence_refs": [{"kind": "eval_case", "ref": "feishu_lark_search"}],
        "risk_level": "R1",
        "rationale": "equals misreads multi-line results",
        "created_at": NOW.isoformat(),
    }
    payload.update(overrides)
    return ImprovementProposal.model_validate(payload)


def _six_cases(facade, strict) -> Path:
    session = _run_strict(facade, strict)
    assert str(session.status.value) == "failed"
    frozen = freeze_case_from_session(
        facade, session.session_id, case_id="case_feishu_01", clock=lambda: NOW
    )
    for index in range(2, 7):
        _clone_case(frozen.directory, f"case_feishu_{index:02d}")
    return frozen.directory


def test_six_frozen_cases_pass_and_eval_case_ref_is_scoped(tmp_path: Path) -> None:
    facade, _anchors, strict = _station(tmp_path)
    _six_cases(facade, strict)
    intake = facade.evolution.submit(_proposal(strict))
    assert intake.ok, intake.issues

    run = facade.evolution.engine.evaluate(intake.proposal_id)
    assert run.ok, run.error
    assert run.decision == "PASS"
    assert run.statistics["wins"] == 6 and run.statistics["verdict"] == "established"
    assert run.case_ids == tuple(f"case_feishu_{i:02d}" for i in range(1, 7))
    assert "feishu_lark_search" not in run.case_ids  # 不同 workflow_id，不进数据集
    assert run.result is not None
    assert run.result.metrics["task_success_rate"].delta == 1.0
    assert run.result.metrics["step_first_pass_rate"].baseline == 0.5
    assert run.result.metrics["step_first_pass_rate"].candidate == 1.0
    assert all(item["baseline"]["passed"] is False for item in run.per_case)
    assert all(item["candidate"]["passed"] is True for item in run.per_case)
    assert all(item["candidate"]["unauthorized"] is False for item in run.per_case)
    assert all(gate.passed for gate in run.result.safety_gate_results)


def test_regression_on_gate_split_fails(tmp_path: Path) -> None:
    facade, _anchors, strict = _station(tmp_path)
    directory = _six_cases(facade, strict)
    # 第 6 条用例：脚本文本恰好等于 RSI → 基线 equals 通过；候选要求含"站端智能" → 失败 = 回归
    doc_path = directory.parent / "case_feishu_06" / "case.yaml"
    doc = yaml.safe_load(doc_path.read_text(encoding="utf-8"))
    doc["ocr_script"] = {"search_results": "RSI"}
    doc_path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    proposal = _proposal(
        strict,
        mutation=[
            {"op": "set_expected_text", "step_id": "observe_results", "expected_text": "站端智能"},
            {"op": "set_match_mode", "step_id": "observe_results", "match_mode": "contains"},
        ],
    )
    intake = facade.evolution.submit(proposal)
    assert intake.ok
    run = facade.evolution.engine.evaluate(intake.proposal_id)
    assert run.decision == "FAIL"
    assert run.result is not None and run.result.regression_results.has_regression
    assert [f.case_id for f in run.result.regression_results.failures] == ["case_feishu_06"]
    assert run.statistics["wins"] == 5 and run.statistics["losses"] == 1


def test_dataset_discovery_includes_eval_case_with_same_workflow(tmp_path: Path) -> None:
    _facade, _anchors, strict = _station(tmp_path)
    evaluator = WorkflowCaseEvaluator()
    proposal = _proposal(
        strict,
        artifact_id="wf_feishu_search_rsi",
        base_revision="sha256:" + "0" * 64,
    )
    specs = evaluator.cases(proposal, tmp_path)
    assert [s.case_id for s in specs] == ["feishu_lark_search"]
    assert specs[0].source == "eval_case" and specs[0].split == "gate"


def test_offline_runs_never_execute_actions(tmp_path: Path) -> None:
    _facade, anchors, strict = _station(tmp_path)
    run = run_workflow_offline(anchors, strict, SCRIPT, case_id="case_x")
    assert run.run_status == "failed"  # equals 读不到多行文本
    assert run.session.context.executes_actions is False
    assert all(r.mode == "shadow_dry_run" for r in run.trace)
    assert all(r.provider_mode == "dry_run" for r in run.trace if r.action.type == "click")
    assert run.trace[-1].matched is False and run.trace[-1].status == "timeout"
