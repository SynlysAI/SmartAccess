"""M3-8：锚点评测器——按 profile 挑带帧用例、在录制截图上重放基线 / 候选观测区、stub OCR 如实失败。"""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import TypeAdapter

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.eval.frame_oracle import FrameOracleVision, TextBox, render_frame
from smartaccess.runtime.adapters.vision_stub import StubVisionProvider
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunContext
from smartaccess.runtime.evolution import apply_mutation, freeze_case_from_session
from smartaccess.runtime.evolution.evaluation.anchor_case import (
    ANCHOR_OCR_UNAVAILABLE,
    AnchorCaseEvaluator,
)
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import (
    AnchorsContract,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.shared.contracts.evolution import ImprovementProposal, MutationOp

REPO_ROOT = Path(__file__).resolve().parents[3]
FEISHU = REPO_ROOT / "docs/contracts/examples/feishu_lark"
NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)

RESULTS_RECT = (0.3027, 0.0950, 0.4000, 0.3989)  # search_results 真实的观测区
NAV_RECT = (0.0081, 0.0978, 0.0854, 0.0285)  # 校准错了：盖住了左侧「消息」
BOXES = (
    TextBox("搜索结果\nRSI 站端智能 测试群\nRSI", RESULTS_RECT),
    TextBox("消息", NAV_RECT),
)
FRAME = render_frame(BOXES)

TINY = """
metadata:
  workflow_id: wf_feishu_anchor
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
    match_mode: contains
    timeout_seconds: 0.3
    poll_interval_seconds: 0.1
"""


_OP = TypeAdapter(MutationOp)


def _anchors(observe_rect) -> AnchorsContract:
    baseline = load_yaml_contract(FEISHU / "anchors.yaml", AnchorsContract)
    x, y, w, h = observe_rect

    outcome = apply_mutation(
        "anchor",
        baseline.model_dump(mode="json", exclude_none=True),
        [
            _OP.validate_python(
                {
                    "op": "set_observe_region",
                    "anchor_id": "search_results",
                    "region": {"x": x, "y": y, "width": w, "height": h},
                }
            )
        ],
    )
    return AnchorsContract.model_validate(outcome.candidate)


class Station:
    """基线观测区盖错了位置的飞书站点；自动化截图返回录制帧，方便 freeze 出带帧的用例。"""

    def __init__(self, workspace: Path) -> None:
        self.facade = build_runtime_facade(
            AppSettings(workspace_dir=workspace, ocr_mode="stub", automation_provider="stub")
        )
        self.anchors = _anchors(NAV_RECT)
        self.facade.save_instrument(self.anchors)
        automation = self.facade.providers()["automation"]
        automation._window_title = self.anchors.window_signature.title_contains
        automation.screenshot = lambda label: FRAME
        self.facade._orchestrator._observer._vision.read_roi_text = lambda *a, **k: OcrReading(
            roi="search_results", text=BOXES[0].text, confidence=0.95
        )
        self.workflow = self.facade.save_workflow(WorkflowContract.model_validate(yaml.safe_load(TINY)))
        self.service = self.facade.evolution

    def freeze(self, case_id: str) -> Path:
        session = self.facade.start_run(
            workflow=self.workflow,
            background=False,
            context=RunContext(mode="shadow_dry_run"),
        )
        return freeze_case_from_session(
            self.facade, session.session_id, case_id=case_id, clock=lambda: NOW
        ).directory

    def proposal(self, proposal_id: str, **overrides: Any) -> ImprovementProposal:
        payload = {
            "proposal_id": proposal_id,
            "source_system": "science_discovery",
            "artifact_type": "anchor",
            "artifact_id": self.anchors.profile_id,
            "base_revision": self.anchors.content_revision,
            "mutation": [
                {
                    "op": "set_observe_region",
                    "anchor_id": "search_results",
                    "region": dict(zip(("x", "y", "width", "height"), RESULTS_RECT)),
                }
            ],
            "evidence_refs": [{"kind": "eval_case", "ref": "feishu_lark_search"}],
            "risk_level": "R1",
            "rationale": "observe region was calibrated over the navigation bar",
            "created_at": NOW.isoformat(),
        }
        payload.update(overrides)
        return ImprovementProposal.model_validate(payload)

    def evaluate(self, vision: Any, proposal_id: str, **overrides: Any):
        self.service.engine.register(AnchorCaseEvaluator(vision=vision))
        intake = self.service.submit(self.proposal(proposal_id, **overrides))
        assert intake.ok, intake.issues
        self.service.queue.wait(proposal_id, timeout=120)
        return self.service.engine.load(proposal_id)


def test_candidate_region_fixes_replay_while_baseline_reads_the_nav_bar(tmp_path: Path) -> None:
    station = Station(tmp_path)
    station.freeze("case_anchor_01")
    run = station.evaluate(FrameOracleVision(BOXES), "prop_anchor_01")

    assert run is not None and run.status == "done", run
    assert run.decision == "INSUFFICIENT_EVIDENCE"  # 只有 1 条用例：如实说证据不够
    assert run.statistics["wins"] == 1 and run.statistics["underpowered"] is True
    case = run.per_case[0]
    assert case["baseline"]["passed"] is False and case["candidate"]["passed"] is True
    assert case["baseline"]["detail"].startswith("failed")
    assert run.result.metrics["task_success_rate"].baseline == 0.0
    assert run.result.metrics["task_success_rate"].candidate == 1.0


def test_six_replayable_cases_make_the_verdict_established(tmp_path: Path) -> None:
    station = Station(tmp_path)
    first = station.freeze("case_anchor_01")
    for index in range(2, 7):
        target = first.parent / f"case_anchor_{index:02d}"
        shutil.copytree(first, target)
        doc = yaml.safe_load((target / "case.yaml").read_text(encoding="utf-8"))
        doc["case_id"] = target.name
        (target / "case.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")

    run = station.evaluate(FrameOracleVision(BOXES), "prop_anchor_02")
    assert run is not None and run.status == "done", run
    assert run.decision == "PASS"
    assert run.statistics["verdict"] == "established"
    assert run.statistics["wins"] == 6


def test_dataset_only_takes_cases_of_this_profile_with_frames(tmp_path: Path) -> None:
    station = Station(tmp_path)
    first = station.freeze("case_anchor_01")
    other = first.parent / "case_other_profile"
    shutil.copytree(first, other)
    doc = yaml.safe_load((other / "case.yaml").read_text(encoding="utf-8"))
    doc["case_id"] = "case_other_profile"
    doc["instrument_id"] = "别的设备-01"
    (other / "case.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    legacy = first.parent / "case_no_frames"
    shutil.copytree(first, legacy)
    shutil.rmtree(legacy / "frames")
    doc = yaml.safe_load((legacy / "case.yaml").read_text(encoding="utf-8"))
    doc["case_id"] = "case_no_frames"
    doc["seed"].pop("frames")
    (legacy / "case.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")

    evaluator = AnchorCaseEvaluator(vision=FrameOracleVision(BOXES))
    specs = evaluator.cases(station.proposal("prop_anchor_03"), tmp_path)
    assert [spec.case_id for spec in specs] == ["case_anchor_01"]


def test_stub_ocr_fails_honestly_with_a_stable_code(tmp_path: Path) -> None:
    station = Station(tmp_path)
    station.freeze("case_anchor_01")
    run = station.evaluate(StubVisionProvider(), "prop_anchor_04")
    assert run is not None and run.status == "failed"
    assert run.error is not None and run.error.startswith(ANCHOR_OCR_UNAVAILABLE)


def test_engine_reports_missing_evaluator_with_a_stable_code(tmp_path: Path) -> None:
    station = Station(tmp_path)
    station.freeze("case_anchor_01")
    station.service.engine._evaluators.pop("anchor", None)
    intake = station.service.submit(station.proposal("prop_anchor_05"))
    assert intake.ok, intake.issues
    station.service.queue.wait("prop_anchor_05", timeout=60)
    run = station.service.engine.load("prop_anchor_05")
    assert run is not None and run.status == "failed"
    assert run.error is not None and run.error.startswith("EVALUATOR_UNAVAILABLE")
