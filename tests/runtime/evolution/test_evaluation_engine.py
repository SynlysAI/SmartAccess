"""M3-4：Scorecard + 配对符号检验 + 评测引擎 + 队列 + MCP ``get_evaluation_result``。

引擎用合成 win/loss 矩阵（脚本化评测器）验证决策规则；真实工作流重放评测器随 M3-5 另测。
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.evolution import (
    CaseMeasure,
    CaseSpec,
    WorkspaceArtifactResolver,
    aggregate,
    freeze_hash,
    normalize,
    paired_sign_test,
)
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import (
    AnchorsContract,
    RunTraceRecord,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.shared.contracts.evolution import ImprovementProposal
from smartaccess.station.evidence import pack_evidence_bundle
from smartaccess.station.mcp_server import register_tools
from smartaccess.station.mcp_tools import StationToolError, StationToolset

REPO_ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = REPO_ROOT / "docs/contracts/examples"
CALC = "通用-演示环境-Windows计算器-01"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


class _ScriptedEvaluator:
    """合成 win/loss 矩阵：每个 case 给定 (基线是否通过, 候选是否通过)。"""

    def __init__(
        self, outcomes: dict[str, tuple[bool, bool]], *, artifact_type: str = "workflow"
    ) -> None:
        self.outcomes = outcomes
        self.calls = 0
        self.artifact_type = artifact_type

    def cases(self, proposal, workspace_dir: Path) -> list[CaseSpec]:
        return [CaseSpec(case_id, "gate", "rsi_case") for case_id in self.outcomes]

    def measure(
        self, case: CaseSpec, proposal, *, baseline, candidate, snapshot, workspace_dir: Path
    ) -> tuple[CaseMeasure, CaseMeasure]:
        self.calls += 1
        base_pass, cand_pass = self.outcomes[case.case_id]
        return (
            CaseMeasure(base_pass, "scripted baseline", first_pass_rate=1.0 if base_pass else 0.5),
            CaseMeasure(cand_pass, "scripted candidate", first_pass_rate=1.0 if cand_pass else 0.5),
        )


class Bench:
    """计算器工作台：真实门面 + 可校验证据 + intake。"""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.facade = build_runtime_facade(
            AppSettings(workspace_dir=tmp_path, ocr_mode="stub", automation_provider="stub")
        )
        self.anchors = load_yaml_contract(EXAMPLES / "windows_calculator/anchors.yaml", AnchorsContract)
        self.facade.save_instrument(self.anchors)
        cap_dir = tmp_path / "anchors" / self.anchors.profile_id
        cap_dir.mkdir(parents=True, exist_ok=True)
        (cap_dir / "instrument_capability.yaml").write_bytes(
            (EXAMPLES / "windows_calculator/instrument_capability.yaml").read_bytes()
        )
        self.workflow: WorkflowContract = self.facade.save_workflow(
            load_yaml_contract(EXAMPLES / "windows_calculator/workflow.yaml", WorkflowContract)
        )
        record = RunTraceRecord.model_validate(
            {
                "timestamp": NOW.isoformat(),
                "session_id": "run_eval_0001",
                "workflow_id": self.workflow.metadata.workflow_id,
                "step_id": "observe_result",
                "anchor_id": "display",
                "action": {"type": "ocr", "value": None},
                "wait_strategy": {"type": "ocr_poll", "timeout_seconds": 5.0},
                "expected_text": "46",
                "actual_text": "46",
                "match_mode": "contains",
                "matched": True,
                "status": "success",
            }
        )
        self.bundle = pack_evidence_bundle(
            session_id="run_eval_0001",
            trace=[record],
            artifacts={"derived/summary.json": b"{}"},
            output_dir=tmp_path / "bundles",
        )
        self.service = self.facade.evolution

    @property
    def workflow_id(self) -> str:
        return self.workflow.metadata.workflow_id

    @property
    def workflow_revision(self) -> str:
        return self.facade.get_workflow(self.workflow_id).content_revision

    def proposal(self, **overrides) -> ImprovementProposal:
        payload = {
            "proposal_id": "prop_eval_001",
            "source_system": "science_discovery",
            "artifact_type": "workflow",
            "artifact_id": self.workflow_id,
            "base_revision": self.workflow_revision,
            "mutation": [
                {"op": "set_expected_text", "step_id": "observe_result", "expected_text": ["46", "四十六"]}
            ],
            "evidence_refs": [
                {"kind": "evidence_bundle", "ref": self.bundle.bundle_hash},
                {"kind": "eval_case", "ref": "windows_calculator_ocr"},
            ],
            "risk_level": "R1",
            "rationale": "display sometimes reads 四十六",
            "created_at": NOW.isoformat(),
        }
        payload.update(overrides)
        return ImprovementProposal.model_validate(payload)


def test_sign_test_golden_values() -> None:
    established = paired_sign_test(6, 0)
    assert established.p_value == pytest.approx(0.03125)
    assert established.verdict == "established" and not established.underpowered
    assert paired_sign_test(0, 6).verdict == "refuted"
    flat = paired_sign_test(3, 3)
    assert flat.p_value == 1.0 and flat.verdict == "inconclusive"
    small = paired_sign_test(2, 0)
    assert small.underpowered and small.verdict == "inconclusive"
    assert paired_sign_test(0, 0).p_value == 1.0


def test_scorecard_normalize_aggregate_freeze() -> None:
    assert normalize("task_success", 0.8) == 0.8
    assert normalize("task_success", 1.7) == 1.0
    assert normalize("human_intervention", 0.25) == 0.75
    assert normalize("median_duration", 2.0, budget=4.0) == 0.5
    assert normalize("parser_accuracy", None) is None
    full = aggregate({"task_success": 1.0, "step_first_pass": 0.5})
    assert full == pytest.approx((0.3 + 0.1) / 0.5)
    assert aggregate({"task_success": 1.0}, vetoed=["no_r3_action"]) == -math.inf
    assert freeze_hash() == freeze_hash() and freeze_hash().startswith("sha256:")


def test_engine_pass_on_six_wins_and_persists(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    evaluator = _ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)})
    bench.service.engine.register(evaluator)
    intake = bench.service.submit(bench.proposal())
    assert intake.ok

    run = bench.service.queue.wait(intake.proposal_id, timeout=30)
    assert run is not None and run.ok
    assert run.decision == "PASS"
    assert run.result is not None
    assert run.statistics["wins"] == 6 and run.statistics["verdict"] == "established"
    assert run.result.metrics["task_success_rate"].candidate == 1.0
    assert run.result.metrics["task_success_rate"].baseline == 0.0
    assert run.result.metrics["step_first_pass_rate"].delta == pytest.approx(0.5)
    assert all(gate.passed for gate in run.result.safety_gate_results)
    assert run.scorecard["ref"] == "station_v1" and run.scorecard["freeze_hash"] == freeze_hash()
    assert run.path is not None and run.path.name == "evaluation.json"
    history = (run.path.parent / "evaluation-history.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(history) == 1 and json.loads(history[0])["decision"] == "PASS"
    assert evaluator.calls == 12  # 6 case × 2 次调用（第二次只取基线重复用于稳定性门）

    # 幂等：同一数据集、同一候选 → 不再重跑，直接返回已落盘结果
    again = bench.service.engine.evaluate(intake.proposal_id)
    assert again.evaluated_at == run.evaluated_at and evaluator.calls == 12


def test_engine_underpowered_requires_human_review(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({"case_a": (False, True), "case_b": (True, True)}))
    intake = bench.service.submit(
        bench.proposal(evaluation_requirements={"min_cases": 2})
    )
    run = bench.service.engine.evaluate(intake.proposal_id)
    assert run.decision == "REQUIRES_HUMAN_REVIEW"
    assert run.result is not None
    assert run.statistics["underpowered"] is True
    assert any("underpowered" in reason for reason in run.result.decision_reasons)


def test_engine_regression_fails_even_with_wins(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    outcomes = {f"case_{i}": (False, True) for i in range(6)}
    outcomes["case_3"] = (True, False)
    bench.service.engine.register(_ScriptedEvaluator(outcomes))
    intake = bench.service.submit(bench.proposal())
    run = bench.service.engine.evaluate(intake.proposal_id)
    assert run.decision == "FAIL"
    assert run.result is not None and run.result.regression_results.has_regression
    assert [f.case_id for f in run.result.regression_results.failures] == ["case_3"]


def test_engine_insufficient_evidence_below_min_cases(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({"case_a": (True, True), "case_b": (True, True)}))
    intake = bench.service.submit(bench.proposal())
    run = bench.service.engine.evaluate(intake.proposal_id)
    assert run.decision == "INSUFFICIENT_EVIDENCE"
    assert run.statistics["wins"] == 0 and run.statistics["ties"] == 2


def test_engine_superseded_when_artifact_moved_on(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({"case_a": (False, True)}))
    intake = bench.service.submit(bench.proposal())
    doc = bench.workflow.model_dump(mode="json", exclude_none=True)
    doc["steps"][-1]["expected_text"] = "四十六"
    bench.facade.save_workflow(WorkflowContract.model_validate(doc))
    run = bench.service.engine.evaluate(intake.proposal_id)
    assert run.status == "superseded" and "moved on" in (run.error or "")


def test_engine_not_applicable_for_rejected(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    proposal = bench.proposal(base_revision="sha256:" + "0" * 64)
    intake = bench.service.submit(proposal)
    assert intake.status == "rejected"
    assert bench.service.queue.status(intake.proposal_id) == "not_found"
    run = bench.service.engine.evaluate(intake.proposal_id)
    assert run.status == "not_applicable"


def test_mcp_get_evaluation_result_round_trip(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    intake = bench.service.submit(bench.proposal())
    toolset = StationToolset(facade=bench.facade, grant_secret="s")

    pending = toolset.get_evaluation_result(intake.proposal_id)
    assert pending["evaluation_status"] in {"pending", "running", "done"}
    assert bench.service.queue.wait(intake.proposal_id, timeout=30) is not None
    done = toolset.get_evaluation_result(intake.proposal_id)
    assert done["evaluation"]["decision"] == "PASS"
    assert done["evaluation"]["result"]["decision"] == "PASS"
    assert done["lifecycle_status"] == "candidate"
    assert done["canary"] is None
    with pytest.raises(StationToolError) as exc:
        toolset.get_evaluation_result("prop_missing")
    assert exc.value.code == "NOT_FOUND"
    with pytest.raises(StationToolError):
        toolset.get_evaluation_result("")


def test_tool_surface_registers_fifteen_tools(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    toolset = StationToolset(facade=bench.facade, grant_secret="s")

    class _Server:
        def __init__(self) -> None:
            self.tools: list[dict[str, Any]] = []

        def add_tool(self, fn, *, name, annotations, description):
            self.tools.append({"name": name, "annotations": annotations})

    server = _Server()
    names = register_tools(server, toolset)  # type: ignore[arg-type]
    assert len(names) == 15 and "get_evaluation_result" in names
    by_name = {t["name"]: t for t in server.tools}
    assert by_name["get_evaluation_result"]["annotations"].readOnlyHint is True


def test_cli_list_and_show_reflect_real_evaluation(tmp_path: Path, capsys) -> None:
    from smartaccess.cli import evolution as cli

    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    intake = bench.service.submit(bench.proposal())
    assert bench.service.queue.wait(intake.proposal_id, timeout=30) is not None

    assert cli.entrypoint(["--workspace", str(tmp_path), "list"]) == 0
    out = capsys.readouterr().out
    assert intake.proposal_id in out and "PASS" in out
    assert cli.entrypoint(["--workspace", str(tmp_path), "show", intake.proposal_id, "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["evaluation"]["decision"] == "PASS"
    assert payload["lifecycle_status"] == "candidate"
    assert cli.entrypoint(["--workspace", str(tmp_path), "show", "prop_missing"]) == 1
