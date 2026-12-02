"""M3-9：进化页——列表 / 12 项校验 / 评测 / diff / 生命周期 / 灰度进度 / 按钮状态；无「生成候选」入口。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime" / "evolution"))

from test_evaluation_engine import Bench, _ScriptedEvaluator  # noqa: E402

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton  # noqa: E402

from smartaccess.desktop.pages.evolution_page import PAGE_HINT, EvolutionPage  # noqa: E402
from smartaccess.desktop.widgets.status_pill import StatusPill  # noqa: E402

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


def test_empty_state_and_no_candidate_generation_entry(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    page = EvolutionPage(bench.facade)

    assert page._list.count() == 0
    assert "尚无提案" in page._list_hint.text()
    assert page._rollout_pill.text() == "当前无灰度"
    for button in (
        page._reject_btn,
        page._evaluate_btn,
        page._validate_btn,
        page._approve_btn,
        page._canary_btn,
        page._rollback_btn,
        page._evidence_btn,
    ):
        assert button.isEnabled() is False
    texts = [b.text() for b in page.findChildren(QPushButton)] + [
        label.text() for label in page.findChildren(StatusPill)
    ]
    assert not any("生成" in text for text in texts)
    assert "无 RSI 智能" in PAGE_HINT
    page._vm.close()


def test_detail_renders_real_checks_metrics_and_diff(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    assert page._list.count() == 1
    page._list.setCurrentRow(0)

    assert "prop_ui_001" in page._title.text()
    assert page._status_pill.text() == "待评测"
    assert page._decision_pill.text() == "通过"
    # validation.json 落盘 11 项（第 12 项 persisted 只在 MCP 响应里追加）
    assert page._checks.rowCount() == 11
    assert all(page._checks.item(r, 1).text() == "✓" for r in range(11))
    assert page._metrics.rowCount() == 2  # task_success_rate / step_first_pass_rate
    assert page._metrics.item(0, 0).text() == "task_success_rate"
    assert page._metrics.item(0, 2).text() == "1"
    assert page._gates.rowCount() >= 2
    assert "wins 6" in page._stats.text() and "established" in page._stats.text()
    assert "expected_text" in page._diff.toPlainText()
    assert page._timeline.text().startswith("尚无迁移")
    assert page._validate_btn.isEnabled() and not page._approve_btn.isEnabled()
    page._vm.close()


def test_buttons_follow_lifecycle_through_canary_and_rollback(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    vm = page._vm

    vm.transition("prop_ui_001", "validated")
    page.refresh()
    assert page._status_pill.text() == "评测通过" and page._approve_btn.isEnabled()

    vm.transition("prop_ui_001", "approved", confirmed_high_risk=False)
    page.refresh()
    assert page._status_pill.text() == "已批准" and page._canary_btn.isEnabled()

    vm.transition("prop_ui_001", "canary")
    page.refresh()
    assert page._status_pill.text() == "灰度试用中"
    assert page._rollback_btn.isEnabled() and not page._canary_btn.isEnabled()
    assert page._rollout_pill.text().startswith("灰度试用中") and "0/5 次运行" in page._rollout_pill.text()
    assert "0/5 次真实运行" in page._canary.text()
    assert bench.facade.get_workflow(bench.workflow_id).content_revision == vm.detail("prop_ui_001")["target_revision"]
    assert "评测通过 → 已批准" in page._timeline.text()

    vm.transition("prop_ui_001", "rolled_back", reason="人工回退")
    page.refresh()
    assert page._status_pill.text() == "已回滚"
    assert not page._rollback_btn.isEnabled()
    assert "人工回退" in page._canary.text()
    assert bench.facade.get_workflow(bench.workflow_id).content_revision == bench.workflow_revision
    page._vm.close()


def test_human_review_requires_reason_and_records_override(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({"case_a": (False, True), "case_b": (True, True)}))
    intake = bench.service.submit(
        bench.proposal(proposal_id="prop_ui_review", evaluation_requirements={"min_cases": 2})
    )
    assert bench.service.engine.evaluate(intake.proposal_id).decision == "REQUIRES_HUMAN_REVIEW"
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    assert "需人工判断" in page._decision_pill.text()
    assert "样本不足" in page._stats.text()
    assert page._validate_btn.isEnabled()

    asked: list[str] = []

    def fake_get_text(*args, **kwargs):
        asked.append("asked")
        return ("已人工复核 2 次真机运行", True)

    monkeypatch.setattr(QInputDialog, "getText", fake_get_text)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)

    def wait(task_key="_task"):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            QApplication.processEvents()
            task = getattr(page, task_key)
            if task is not None and not task.isRunning():
                return
            time.sleep(0.02)
        raise AssertionError("background task did not finish")

    page._on_validate()
    wait()
    QApplication.processEvents()
    assert asked == ["asked"]
    assert bench.service.lifecycle.status(intake.proposal_id) == "validated"
    record = bench.service.lifecycle.history(intake.proposal_id)[0]
    assert record.details.get("human_override") is True
    assert page._status_pill.text() == "评测通过"
    page._vm.close()


def test_empty_reason_does_not_transition(tmp_path: Path, monkeypatch) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("   ", True))
    page._on_reject()
    assert bench.service.lifecycle.status("prop_ui_001") == "candidate"
    assert page._task is None
    page._vm.close()


def test_superseded_proposal_shows_reason_instead_of_diff(tmp_path: Path) -> None:
    _app()
    bench = _passing_bench(tmp_path)
    from smartaccess.shared.contracts import WorkflowContract

    doc = bench.workflow.model_dump(mode="json", exclude_none=True)
    doc["steps"][-1]["expected_text"] = "四十六"
    bench.facade.save_workflow(WorkflowContract.model_validate(doc))
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    text = page._diff.toPlainText()
    assert "moved on" in text
    page._vm.close()


def test_evaluate_runs_in_background_and_refreshes(tmp_path: Path) -> None:
    _app()
    bench = Bench(tmp_path)
    bench.service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    intake = bench.service.submit(bench.proposal(proposal_id="prop_ui_bg"))
    bench.service.queue.wait(intake.proposal_id, timeout=30)
    # 删掉落盘结果，逼页面用后台任务重新评测
    (bench.service.store.directory(intake.proposal_id) / "evaluation.json").unlink()
    page = EvolutionPage(bench.facade)
    page._list.setCurrentRow(0)
    assert page._decision_pill.text() == "未评测"

    page._on_evaluate()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if page._decision_pill.text() == "通过":
            break
        time.sleep(0.02)
    assert page._decision_pill.text() == "通过"
    assert page._validate_btn.isEnabled()
    page._vm.close()
