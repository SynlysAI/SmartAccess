"""M3-8：parser 评测器——golden 集离线重算，逐字段比对；样例篡改走安全门；golden 损坏整次失败。"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.data_intelligence.service import compute_parse
from smartaccess.runtime.evolution.evaluation.parser_case import (
    PARSER_GOLDEN_INVALID,
    ParserCaseEvaluator,
)
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts.evolution import ImprovementProposal

NOW = datetime(2026, 12, 4, 9, 30, tzinfo=UTC)
PARSER = "spectrum.csv@1.0.0"
CANDIDATE_CONFIG = {"delimiter": ";"}


def _sample(index: int) -> str:
    return (
        "# Instrument: Demo\n"
        "Raman Shift;Intensity\n"
        f"200.0;{100 + index}.5\n220.0;{90 + index}.25\n240.0;{80 + index}.0\n260.0;{70 + index}.75\n"
    )


class Station:
    """内置 spectrum.csv@1.0.0 + 工作区里一份用分号分隔的 golden 集（基线按逗号解析必然失败）。"""

    def __init__(self, workspace: Path, *, goldens: int = 1, install: bool = True) -> None:
        self.workspace = workspace
        self.facade = build_runtime_facade(AppSettings(workspace_dir=workspace, ocr_mode="stub"))
        self.registry = self.facade.data_intelligence.registry
        self.spec = self.registry.get("spectrum.csv", "1.0.0")
        assert self.spec is not None
        self.version_dir = workspace / "parsers" / self.spec.id / self.spec.version
        if install:
            self.registry.install(self.version_dir.parents[1], self.spec)
        self.service = self.facade.evolution
        self.golden_paths: list[Path] = []
        for index in range(goldens):
            self.golden_paths.append(self._write_golden(index))

    def _write_golden(self, index: int, *, tamper_hash: bool = False) -> Path:
        sample = _sample(index)
        sample_path = self.version_dir / "samples" / f"demo_{index}.csv"
        sample_path.parent.mkdir(parents=True, exist_ok=True)
        sample_path.write_text(sample, encoding="utf-8")
        candidate = self.spec.model_copy(update={"config": {**self.spec.config, **CANDIDATE_CONFIG}})
        output, qc, _ = compute_parse(sample.encode("utf-8"), candidate)
        golden = {
            "sample": f"samples/demo_{index}.csv",
            "raw_sha256": (
                "0" * 64 if tamper_hash else hashlib.sha256(sample.encode("utf-8")).hexdigest()
            ),
            "qc_status": qc.status,
            "n_points": output["n_points"],
            "peaks": output["peaks"],
        }
        golden_dir = self.version_dir / "golden"
        golden_dir.mkdir(parents=True, exist_ok=True)
        path = golden_dir / f"demo_{index}.json"
        path.write_text(json.dumps(golden, indent=2), encoding="utf-8")
        return path

    def proposal(self, proposal_id: str, **overrides: Any) -> ImprovementProposal:
        payload = {
            "proposal_id": proposal_id,
            "source_system": "science_discovery",
            "artifact_type": "parser",
            "artifact_id": PARSER,
            "base_revision": self.spec.config_hash,
            "mutation": [{"op": "set_config", "path": "delimiter", "value": ";"}],
            "evidence_refs": [{"kind": "eval_case", "ref": "windows_calculator_ocr"}],
            "risk_level": "R1",
            "rationale": "the instrument exports semicolon-separated CSV",
            "created_at": NOW.isoformat(),
        }
        payload.update(overrides)
        return ImprovementProposal.model_validate(payload)

    def evaluate(self, proposal_id: str, **overrides: Any):
        intake = self.service.submit(self.proposal(proposal_id, **overrides))
        assert intake.ok, intake.issues
        self.service.queue.wait(proposal_id, timeout=120)
        return self.service.engine.load(proposal_id)


def test_candidate_parses_the_semicolon_sample_the_baseline_cannot(tmp_path: Path) -> None:
    station = Station(tmp_path)
    run = station.evaluate("prop_parser_01")

    assert run is not None and run.status == "done", run
    assert run.decision == "INSUFFICIENT_EVIDENCE"  # 1 条 golden：证据不够，如实说
    assert run.statistics["wins"] == 1 and run.statistics["losses"] == 0
    case = run.per_case[0]
    assert case["source"] == "golden" and case["split"] == "gate"
    assert case["baseline"]["passed"] is False
    assert case["baseline"]["detail"].startswith("parse error")
    assert case["candidate"]["passed"] is True and case["candidate"]["detail"] == "golden matched"
    assert run.result.metrics["task_success_rate"].baseline == 0.0
    assert run.result.metrics["task_success_rate"].candidate == 1.0


def test_six_goldens_make_the_verdict_established(tmp_path: Path) -> None:
    station = Station(tmp_path, goldens=6)
    run = station.evaluate("prop_parser_02")
    assert run is not None and run.status == "done", run
    assert run.decision == "PASS" and run.statistics["verdict"] == "established"
    assert run.statistics["wins"] == 6


def test_tampered_sample_trips_the_evidence_gate(tmp_path: Path) -> None:
    station = Station(tmp_path)
    station._write_golden(0, tamper_hash=True)
    run = station.evaluate("prop_parser_03")
    assert run is not None and run.status == "done", run
    assert run.decision == "FAIL"
    gates = {gate.gate: gate.passed for gate in run.result.safety_gate_results}
    assert gates["evidence_complete"] is False
    case = run.per_case[0]
    assert case["candidate"]["passed"] is False and case["candidate"]["evidence_ok"] is False


def test_candidate_regression_fails_on_golden(tmp_path: Path) -> None:
    """基线本来能对上 golden 时，把候选改坏 → gate split 回归 → FAIL。"""

    station = Station(tmp_path, goldens=1)
    # 把 golden 改成基线（逗号）口径：样例换成逗号分隔，期望就是基线的输出
    sample = _sample(0).replace(";", ",")
    sample_path = station.version_dir / "samples" / "demo_0.csv"
    sample_path.write_text(sample, encoding="utf-8")
    output, qc, _ = compute_parse(sample.encode("utf-8"), station.spec)
    golden_path = station.version_dir / "golden" / "demo_0.json"
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    golden.update(
        raw_sha256=hashlib.sha256(sample.encode("utf-8")).hexdigest(),
        qc_status=qc.status,
        n_points=output["n_points"],
        peaks=output["peaks"],
    )
    golden_path.write_text(json.dumps(golden), encoding="utf-8")

    run = station.evaluate("prop_parser_04")  # 候选把分隔符改成 ; → 解析失败 → 回归
    assert run is not None and run.status == "done", run
    assert run.decision == "FAIL"
    case = run.per_case[0]
    assert case["baseline"]["passed"] is True and case["candidate"]["passed"] is False


def test_no_goldens_is_insufficient_evidence(tmp_path: Path) -> None:
    station = Station(tmp_path)
    for path in station.golden_paths:
        path.unlink()
    run = station.evaluate("prop_parser_05")
    assert run is not None and run.status == "done", run
    assert run.case_ids == () and run.decision == "INSUFFICIENT_EVIDENCE"


def test_broken_golden_fails_the_whole_evaluation(tmp_path: Path) -> None:
    station = Station(tmp_path)
    station.golden_paths[0].write_text("{not json", encoding="utf-8")
    run = station.evaluate("prop_parser_06")
    assert run is not None and run.status == "failed"
    assert run.error is not None and run.error.startswith(PARSER_GOLDEN_INVALID)


def test_builtin_version_falls_back_to_the_repo_golden(tmp_path: Path) -> None:
    """没在工作区安装 golden 时，内置版本用仓库样例目录的 golden；此时基线本就通过。"""

    station = Station(tmp_path, goldens=0, install=False)
    evaluator = ParserCaseEvaluator(registry=station.registry, workspace_dir=tmp_path)
    proposal = station.proposal("prop_parser_07")
    specs = evaluator.cases(proposal, tmp_path)
    assert [spec.case_id for spec in specs] == ["raman_shift_demo"]
    document = station.spec.model_dump(mode="json")
    baseline, candidate = evaluator.measure(
        specs[0], proposal, baseline=document, candidate=document, snapshot=None, workspace_dir=tmp_path
    )
    assert baseline.passed and candidate.passed  # 内置版本自己就能对上仓库 golden
