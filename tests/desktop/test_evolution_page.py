"""进化页 v2：步骤条 / 单主按钮 / 数字格 / 灰度圆点 / 标签页 —— 全部由真实状态驱动，无解释长文。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime" / "evolution"))

from test_evaluation_engine import Bench, _ScriptedEvaluator  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QInputDialog, QLabel, QMessageBox, QPushButton  # noqa: E402

from smartaccess.desktop.pages.evolution_page import EvolutionPage  # noqa: E402

_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _passing_bench(tmp_path: Path, proposal_id: str = "prop_ui_001") -> Bench:
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    intake = bench.service.submit(bench.proposal(proposal_id=proposal_id))
    assert intake.ok
    assert bench.service.engine.evaluate(proposal_id).decision == "PASS"
    return bench


def _steps(page: EvolutionPage) -> list[str]:
    return [dot.text() for dot in page._step_dots]


def _wait_task(page: EvolutionPage) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        QApplication.processEvents()
        task = page._task
        if task is not None and not task.isRunning():
            QApplication.processEvents()
            return
        time.sleep(0.02)
    raise AssertionError("background task did not finish")


def test_empty_state_has_no_explanatory_text(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    page = EvolutionPage(bench.facade)

    assert page._list.count() == 0
    assert page._list_hint.text() == "AI Agent 通过 MCP 提交后出现在这里"
    assert page._rollout_pill.isVisibleTo(page) is False
    assert page._tabs.isVisibleTo(page) is False
    assert page._primary_btn.isVisibleTo(page) is False
    texts = [label.text() for label in page.findChildren(QLabel)] + [b.text() for b in page.findChildren(QPushButton)]
    joined = "\n".join(texts)
    for banned in ("stub", "RSI 智能", "影子重放", "不代表真机", "生成"):
        assert banned not in joined
    assert max(len(text) for text in texts) < 40
    page._vm.close()


def test_pass_proposal_renders_steps_stats_and_evidence(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)

    assert page._list.item(0).text().splitlines()[1] == "工作流 · 待评测 · 通过"
    assert _steps(page) == ["✓", "●", "·", "·"]
    assert page._step_dots[1].property("state") == "warning"
    assert page._hero_text.text() == "通过"
    assert page._hero_reason.text() == "6 胜 0 负，p = 0.031"
    assert page._hero_meta.text().startswith("工作流 wf_calculator_12_plus_34 · 1 处变更 · R1")
    assert page._primary_btn.text() == "标记评测通过" and page._primary_btn.isEnabled()
    assert page._primary_btn.objectName() == ""  # 主按钮样式
    assert [label.text() for label in page._stat_names] == ["用例", "成功率", "一次通过率", "p 值"]
    assert [label.text() for label in page._stat_values] == ["6", "+1", "+0.5", "0.031"]
    assert page._stat_captions[0].text() == "6 胜 0 负 0 平"
    assert page._stat_captions[3].text() == "配对检验成立"
    assert page._tabs.tabText(page._tabs.currentIndex()) == "评测"
    assert page._metrics.rowCount() == 2
    assert [pill.text() for pill in page._gate_pills] == ["未授权动作 ✓", "证据完整 ✓", "基线稳定 ✓"]
    assert page._case_table.rowCount() == 6
    assert page._case_table.item(0, 1).text() == "✗" and page._case_table.item(0, 2).text() == "✓"
    assert page._progress.isVisibleTo(page) is False
    assert page._reject_action.isEnabled() and page._evaluate_action.isEnabled() and page._open_action.isEnabled()
    page._tabs.setCurrentIndex(0)
    assert "expected_text" in page._diff.toPlainText()
    page._tabs.setCurrentIndex(3)
    assert page._rationale.text().startswith("display sometimes")
    assert page._history.rowCount() == 0
    page._vm.close()


def test_primary_action_and_progress_follow_lifecycle(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    vm = page._vm

    vm.transition("prop_ui_001", "validated")
    page.refresh()
    assert _steps(page) == ["✓", "✓", "●", "·"]
    assert page._hero_text.text() == "已通过"
    assert page._primary_btn.text() == "批准" and page._primary_btn.isEnabled()
    assert page._tabs.tabText(page._tabs.currentIndex()) == "评测"

    vm.transition("prop_ui_001", "approved")
    page.refresh()
    assert _steps(page) == ["✓", "✓", "✓", "●"]
    assert page._primary_btn.text() == "开始灰度"
    assert page._tabs.tabText(page._tabs.currentIndex()) == "变更"

    vm.transition("prop_ui_001", "canary")
    page.refresh()
    assert page._hero_text.text() == "灰度中"
    assert page._primary_btn.text() == "回滚…" and page._primary_btn.objectName() == "Secondary"
    assert page._progress.isVisibleTo(page) and [p.text() for p in page._progress_pills] == ["·"] * 5
    assert page._progress_text.text().startswith("0/5")
    assert page._rollout_pill.text() == "灰度 灰度中 · 0/5"
    assert page._tabs.tabText(page._tabs.currentIndex()) == "评测"

    from smartaccess.runtime.application.ports import OcrReading
    from smartaccess.runtime.domain.run_session import RunContext

    automation = bench.facade.providers()["automation"]
    automation._window_title = bench.anchors.window_signature.title_contains
    bench.facade._orchestrator._observer._vision.read_roi_text = lambda *a, screenshot, anchor, roi=None: OcrReading(
        roi=anchor.id, text="46", confidence=0.95
    )
    bench.facade.start_run(
        workflow=bench.facade.get_workflow(bench.workflow_id),
        background=False,
        context=RunContext(mode="shadow_dry_run"),
    )
    page.refresh()
    assert page._progress_pills[0].text() == "✓" and page._progress_text.text().startswith("1/5")
    # 第二次运行：OCR 读不到期望文本 → 失败圆点，但未触发回滚（基线成功率 0，证据完整）
    bench.facade._orchestrator._observer._vision.read_roi_text = lambda *a, screenshot, anchor, roi=None: OcrReading(
        roi=anchor.id, text="", confidence=0.0
    )
    bench.facade.start_run(
        workflow=bench.facade.get_workflow(bench.workflow_id),
        background=False,
        context=RunContext(mode="shadow_dry_run"),
    )
    page.refresh()
    assert [p.text() for p in page._progress_pills][:2] == ["✓", "✗"]
    assert page._rollout_pill.text() == "灰度 灰度中 · 2/5"

    vm.transition("prop_ui_001", "rolled_back", reason="人工回退")
    page.refresh()
    assert _steps(page) == ["✓", "✓", "✓", "↩"]
    assert page._hero_text.text() == "已回滚"
    assert page._primary_btn.isHidden() and page._rollout_pill.text().startswith("灰度 已回滚")
    assert page._reject_action.isEnabled() is False and page._evaluate_action.isEnabled() is False
    assert page._open_action.isEnabled()
    assert page._tabs.tabText(page._tabs.currentIndex()) == "记录"
    assert page._history.rowCount() == 4
    page._vm.close()


def test_human_review_primary_asks_reason_and_records_override(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({"case_a": (False, True), "case_b": (True, True)}))
    intake = bench.service.submit(
        bench.proposal(proposal_id="prop_ui_review", evaluation_requirements={"min_cases": 2})
    )
    assert bench.service.engine.evaluate(intake.proposal_id).decision == "REQUIRES_HUMAN_REVIEW"
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)

    assert page._hero_text.text() == "需人工判断"
    assert "样本不足" in page._hero_reason.text()
    assert "样本不足" in page._stat_captions[3].text()
    assert page._primary_btn.text() == "人工判断…"

    asked: list[str] = []

    def fake_get_text(*args, **kwargs):
        asked.append(kwargs.get("title", args[1] if len(args) > 1 else ""))
        return ("已复核 2 次真机运行", True)

    monkeypatch.setattr(QInputDialog, "getText", fake_get_text)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    page._on_primary()
    _wait_task(page)
    assert asked == ["理由"]
    assert bench.service.lifecycle.status(intake.proposal_id) == "validated"
    assert page._hero_text.text() == "已通过"
    assert bench.service.lifecycle.history(intake.proposal_id)[0].details.get("human_override") is True
    page._vm.close()


def test_empty_reason_and_cancel_do_not_transition(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("   ", True))
    page._on_reject()
    assert bench.service.lifecycle.status("prop_ui_001") == "candidate"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    page._on_primary()
    assert page._task is None
    assert bench.service.lifecycle.status("prop_ui_001") == "candidate"
    page._vm.close()


def test_candidate_without_evaluation_is_idle(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    intake = bench.service.intake.submit(bench.proposal(proposal_id="prop_ui_idle"))  # 不入队
    assert intake.ok
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    assert _steps(page) == ["✓", "●", "·", "·"]
    assert page._hero_text.text() == "未评测"
    assert page._primary_btn.isHidden()
    assert page._stat_values[0].text() == "未评测"
    assert page._tabs.tabText(page._tabs.currentIndex()) == "变更"
    assert page._evaluate_action.isEnabled() and page._open_action.isEnabled() is False

    page._on_evaluate()
    _wait_task(page)
    assert page._hero_text.text() == "通过"
    assert page._primary_btn.text() == "标记评测通过"
    page._vm.close()


def test_fail_decision_marks_step_failed(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    outcomes = {f"case_{i}": (False, True) for i in range(6)}
    outcomes["case_3"] = (True, False)
    bench.service.engine.register(_ScriptedEvaluator(outcomes))
    intake = bench.service.submit(bench.proposal(proposal_id="prop_ui_fail"))
    assert bench.service.engine.evaluate(intake.proposal_id).decision == "FAIL"
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    assert _steps(page) == ["✓", "✗", "·", "·"]
    assert page._step_dots[1].property("state") == "error"
    assert page._hero_text.text() == "不通过"
    assert page._hero_reason.text() == "1 条回归"
    assert page._primary_btn.isHidden()
    page._vm.close()


def test_intake_rejection_marks_first_step_failed(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    intake = bench.service.submit(bench.proposal(proposal_id="prop_ui_rej", base_revision="sha256:" + "0" * 64))
    assert intake.status == "rejected"
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    assert _steps(page) == ["✗", "·", "·", "·"]
    assert page._hero_text.text() == "已拒绝"
    assert page._primary_btn.isHidden()
    assert page._tabs.tabText(page._tabs.currentIndex()) == "记录"
    page._tabs.setCurrentIndex(2)
    assert page._checks.item(3, 1).text() == "✗"
    page._vm.close()


def test_superseded_shows_reason_instead_of_diff(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    from smartaccess.shared.contracts import WorkflowContract

    doc = bench.workflow.model_dump(mode="json", exclude_none=True)
    doc["steps"][-1]["expected_text"] = "四十六"
    bench.facade.save_workflow(WorkflowContract.model_validate(doc))
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    assert "moved on" in page._diff.toPlainText()
    page._vm.close()
