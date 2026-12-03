"""进化页 v3：业务标题、生命周期步骤条、双维度状态、指标带与证据标签页。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime" / "evolution"))

from test_evaluation_engine import Bench, _ScriptedEvaluator

pytest.importorskip("PyQt6")

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QPushButton

from smartaccess.desktop.pages.evolution_page import EvolutionPage
from smartaccess.desktop.widgets.evolution.dialogs import ConfirmDialog, ReasonDialog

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


def _r2_bench(tmp_path: Path) -> Bench:
    bench = Bench(tmp_path)
    bench.service.engine.register(
        _ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}, artifact_type="anchor")
    )
    proposal = bench.proposal(
        proposal_id="prop_r2",
        artifact_type="anchor",
        artifact_id=bench.anchors.profile_id,
        base_revision=bench.anchors.content_revision,
        mutation=[{"op": "raise_risk_class", "anchor_id": "display", "risk_class": "R2"}],
        risk_level="R2",
    )
    assert bench.service.submit(proposal).ok
    assert bench.service.engine.evaluate("prop_r2").decision == "PASS"
    bench.service.lifecycle.transition("prop_r2", "validated")
    return bench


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


def _patch_dialogs(monkeypatch, *, reason: str = "", confirm: bool = True) -> None:
    monkeypatch.setattr(ReasonDialog, "exec", lambda self: QDialog.DialogCode.Accepted if reason else QDialog.DialogCode.Rejected)
    monkeypatch.setattr(ReasonDialog, "reason", lambda self: reason)
    monkeypatch.setattr(ConfirmDialog, "exec", lambda self: QDialog.DialogCode.Accepted if confirm else QDialog.DialogCode.Rejected)


def test_empty_state_has_no_explanatory_text(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    page = EvolutionPage(bench.facade)

    assert page._list.count() == 0
    assert page._detail.currentIndex() == 1
    assert page._rollout_pill.isVisibleTo(page) is False
    assert page._detail._primary_btn.isHidden()
    texts = [label.text() for label in page.findChildren(QLabel)] + [
        button.text() for button in page.findChildren(QPushButton)
    ]
    joined = "\n".join(texts)
    for banned in ("stub", "RSI 智能", "影子重放", "不代表真机", "生成"):
        assert banned not in joined
    assert max(len(text) for text in texts) < 80
    page._vm.close()


def test_pass_proposal_renders_business_title_steps_metrics_and_evidence(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)
    page.resize(1440, 900)
    page.show()
    QApplication.processEvents()

    assert page._list.count() == 1
    assert page._detail._headline.text() == "调整 observe_result 的期望文本"
    assert page._detail._summary_headline.text() == "评测通过，等待人工确认"
    assert page._detail._primary_btn.text() == "确认评测通过"
    assert page._detail._primary_btn.isEnabled()
    assert page._detail._stepper.states() == ["done", "current", "pending", "pending"]
    assert page._detail._stepper._steps[1].detail == "通过 · 待确认"
    assert page._detail._position.text() == "第 2 步 / 共 4 步"
    assert page._detail._summary_reason.text() == "6 胜 0 负，p = 0.031"

    tiles = page._detail._metrics._tiles
    assert [tile._label.text() for tile in tiles] == ["评测用例", "成功率", "一次通过率", "配对检验"]
    assert [tile._value.text() for tile in tiles] == ["6", "+100.0", "+50.0", "0.031"]
    assert [tile._unit.text() for tile in tiles] == ["条", "个百分点", "个百分点", ""]
    assert tiles[1]._caption.text() == "基线 0% → 候选 100%"
    assert tiles[3]._caption.text() == "差异显著 · 候选更优"

    tabs = page._detail._tabs
    assert tabs.tabText(tabs.currentIndex()) == "评测"
    assert tabs._eval_stack.currentIndex() == 0
    assert tabs._metric_table.rowCount() == 2
    assert tabs._gate_table.rowCount() == 3
    assert tabs._case_table.rowCount() == 6
    assert tabs._case_table.item(0, 1).text() == "失败"
    assert tabs._case_table.item(0, 2).text() == "通过"
    assert tabs._case_table.item(0, 3).text() == "失败 → 通过"
    tabs.setCurrentIndex(0)
    assert "expected_text" in tabs._diff_view.toPlainText()
    tabs.setCurrentIndex(2)
    assert tabs._checks_table.rowCount() == 11
    tabs.setCurrentIndex(3)
    assert tabs._rationale.text().startswith("display sometimes")
    page._vm.close()


def test_primary_action_and_progress_follow_lifecycle(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)
    vm = page._vm
    _patch_dialogs(monkeypatch, reason="人工复核通过")

    vm.transition("prop_ui_001", "validated")
    page.refresh()
    assert page._detail._stepper.states() == ["done", "done", "current", "pending"]
    assert page._detail._summary_headline.text() == "评测结果已确认，等待批准"
    assert page._detail._primary_btn.text() == "批准" and page._detail._primary_btn.isEnabled()
    assert page._detail._tabs.tabText(page._detail._tabs.currentIndex()) == "评测"

    vm.transition("prop_ui_001", "approved")
    page.refresh()
    assert page._detail._stepper.states() == ["done", "done", "done", "current"]
    assert page._detail._stepper._steps[3].detail == "等待开始"
    assert page._detail._primary_btn.text() == "开始灰度"
    assert page._detail._tabs.tabText(page._detail._tabs.currentIndex()) == "变更"

    vm.transition("prop_ui_001", "canary")
    page.refresh()
    assert page._detail._summary_headline.text() == "灰度进行中"
    assert page._detail._primary_btn.text() == "回滚…"
    assert page._detail._primary_btn.objectName() == "Danger"
    assert page._detail._canary.isVisibleTo(page)
    assert page._detail._canary._bar.segments() == ("pending",) * 5
    assert page._detail._canary._text.text().startswith("0 / 5")
    assert page._rollout_pill.text() == "灰度进行中 · 0/5"
    assert page._detail._tabs.tabText(page._detail._tabs.currentIndex()) == "评测"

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
    assert page._detail._canary._bar.segments()[0] == "done"
    assert page._detail._canary._text.text().startswith("1 / 5")

    vm.transition("prop_ui_001", "rolled_back", reason="人工回退")
    page.refresh()
    assert page._detail._stepper.states() == ["done", "done", "done", "reverted"]
    assert page._detail._summary_headline.text() == "已回滚到基线"
    assert page._detail._primary_btn.isHidden()
    assert page._rollout_pill.text() == "灰度已回滚"
    assert page._detail._tabs.tabText(page._detail._tabs.currentIndex()) == "记录"
    assert page._detail._tabs._history_table.rowCount() == 4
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
    page._list._list.setCurrentRow(0)

    assert page._detail._summary_headline.text() == "样本不足，需要人工判断"
    assert "样本不足" in page._detail._summary_reason.text()
    assert page._detail._metrics._tiles[3]._caption.text() == "样本不足 · 不能判断"
    assert page._detail._primary_btn.text() == "人工判断…"

    _patch_dialogs(monkeypatch, reason="已复核 2 次真机运行")
    page._on_primary()
    _wait_task(page)
    assert bench.service.lifecycle.status(intake.proposal_id) == "validated"
    assert page._detail._summary_headline.text() == "评测结果已确认，等待批准"
    assert bench.service.lifecycle.history(intake.proposal_id)[0].details.get("human_override") is True
    page._vm.close()


def test_high_risk_approval_passes_confirmed_flag(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = _r2_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)
    action = page._vm.primary_action(page._detail.detail())
    assert action.label == "批准"
    assert action.confirm_high_risk is True
    assert "R2" in page._detail._risk_note_text.text()

    _patch_dialogs(monkeypatch, confirm=True)
    page._on_primary()
    _wait_task(page)
    assert bench.service.lifecycle.status("prop_r2") == "approved"
    page._vm.close()


def test_empty_reason_and_cancel_do_not_transition(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)
    _patch_dialogs(monkeypatch, reason="", confirm=False)
    page._on_reject()
    assert bench.service.lifecycle.status("prop_ui_001") == "candidate"
    page._on_primary()
    assert page._task is None
    assert bench.service.lifecycle.status("prop_ui_001") == "candidate"
    page._vm.close()


def test_candidate_without_evaluation_is_idle(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    intake = bench.service.intake.submit(bench.proposal(proposal_id="prop_ui_idle"))
    assert intake.ok
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)

    assert page._detail._stepper.states() == ["done", "current", "pending", "pending"]
    assert page._detail._summary_headline.text() == "尚未评测"
    assert page._detail._primary_btn.isHidden()
    assert page._detail._metrics._stack.currentIndex() == 1
    assert page._detail._tabs.tabText(page._detail._tabs.currentIndex()) == "变更"
    assert page._detail._evaluate_action.isEnabled() and page._detail._open_action.isEnabled() is False

    _patch_dialogs(monkeypatch, confirm=True)
    page._on_evaluate()
    _wait_task(page)
    assert page._detail._summary_headline.text() == "评测通过，等待人工确认"
    assert page._detail._primary_btn.text() == "确认评测通过"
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
    page._list._list.setCurrentRow(0)

    assert page._detail._stepper.states() == ["done", "failed", "pending", "pending"]
    assert page._detail._stepper._steps[1].detail == "不通过"
    assert page._detail._summary_headline.text() == "评测不通过，不能进入审批"
    assert page._detail._summary_reason.text() == "1 条回归"
    assert page._detail._primary_btn.isHidden()
    assert page._detail._metrics._tiles[1]._value.text() == "+66.7"
    assert page._detail._metrics._tiles[1]._value.property("tone") == "warning"
    page._vm.close()


def test_intake_rejection_marks_first_step_failed(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    intake = bench.service.submit(bench.proposal(proposal_id="prop_ui_rej", base_revision="sha256:" + "0" * 64))
    assert intake.status == "rejected"
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)

    assert page._detail._stepper.states() == ["failed", "pending", "pending", "pending"]
    assert page._detail._summary_headline.text() == "提案已拒绝"
    assert "基线版本已过期" in page._detail._summary_reason.text()
    assert page._detail._primary_btn.isHidden()
    assert page._detail._more_btn.isHidden()
    assert page._detail._tabs.tabText(page._detail._tabs.currentIndex()) == "记录"
    page._detail._tabs.setCurrentIndex(2)
    assert page._detail._tabs._checks_table.item(3, 1).text() == "失败"
    page._vm.close()


def test_superseded_shows_reason_instead_of_diff(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    from smartaccess.shared.contracts import WorkflowContract

    doc = bench.workflow.model_dump(mode="json", exclude_none=True)
    doc["steps"][-1]["expected_text"] = "四十六"
    bench.facade.save_workflow(WorkflowContract.model_validate(doc))
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)
    page._detail._tabs.setCurrentIndex(0)
    assert page._detail._tabs._change_stack.currentIndex() == 1
    assert page._detail._tabs._change_empty._title.text() == "无法生成变更对比"
    assert "moved on" in page._detail._tabs._change_empty._hint.text()
    page._vm.close()


def test_filter_and_newest_first(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    for proposal_id in ("prop_old", "prop_mid", "prop_new"):
        assert bench.service.intake.submit(bench.proposal(proposal_id=proposal_id)).ok
    bench.service.lifecycle.transition("prop_old", "rejected", reason="重复提案")

    page = EvolutionPage(bench.facade)
    assert page._list.count() == 3
    assert [
        page._list._list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(3)
    ] == ["prop_new", "prop_mid", "prop_old"]

    page._list.set_filter("action")
    QApplication.processEvents()
    assert page._list.count() == 2
    page._list.set_filter("closed")
    QApplication.processEvents()
    assert page._list.count() == 1
    assert page._list.current_proposal_id() == "prop_old"
    page._list.set_filter("all")
    QApplication.processEvents()
    assert page._list.count() == 3
    item = page._list._list.item(1)
    rect = page._list._list.visualItemRect(item)
    QTest.mouseClick(
        page._list._list.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        rect.center(),
    )
    assert page._list.current_proposal_id() == "prop_mid"
    page._vm.close()


def test_responsive_metric_grid_reflows(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)
    page.show()
    page.resize(1440, 900)
    QApplication.processEvents()
    assert page._detail._metrics.columns() == 4
    page.resize(900, 650)
    QApplication.processEvents()
    assert page._detail._metrics.columns() == 2
    page.resize(700, 500)
    QApplication.processEvents()
    assert page._detail._metrics.columns() == 1
    assert page._detail._scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    page._vm.close()


def test_transition_shows_toast_feedback(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)
    _patch_dialogs(monkeypatch, reason="复核通过")
    page._on_primary()
    _wait_task(page)
    assert page._toast.isVisibleTo(page)
    assert page._toast._text.text() == "已确认评测通过 · 提案进入待批准"
    assert page._detail._primary_btn.isEnabled()
    assert page._detail._more_btn.isEnabled()
    assert page._detail._busy_bar.isHidden()
    page._vm.close()


def test_rollback_requires_reason_and_records_it(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list._list.setCurrentRow(0)
    vm = page._vm
    vm.transition("prop_ui_001", "validated")
    vm.transition("prop_ui_001", "approved")
    vm.transition("prop_ui_001", "canary")
    page.refresh()
    assert page._detail._primary_btn.text() == "回滚…"

    _patch_dialogs(monkeypatch, reason="", confirm=False)
    page._on_primary()
    assert bench.service.lifecycle.status("prop_ui_001") == "canary"

    _patch_dialogs(monkeypatch, reason="真机运行不稳定", confirm=True)
    page._on_primary()
    _wait_task(page)
    assert bench.service.lifecycle.status("prop_ui_001") == "rolled_back"
    assert bench.service.lifecycle.history("prop_ui_001")[-1].reason == "真机运行不稳定"
    page._vm.close()
