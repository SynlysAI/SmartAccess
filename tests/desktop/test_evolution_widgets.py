"""进化页组件：步骤条、指标带、列表项、空状态、对话框与 Diff。"""

from __future__ import annotations

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication, QWidget

from smartaccess.desktop.viewmodels.evolution_vm import (
    MetricTile,
    ProposalRow,
    StatusView,
    StepView,
)
from smartaccess.desktop.widgets.empty_state import EmptyState
from smartaccess.desktop.widgets.evolution.dialogs import (
    ConfirmDialog,
    ReasonDialog,
    Toast,
)
from smartaccess.desktop.widgets.evolution.diff_view import DiffView
from smartaccess.desktop.widgets.evolution.lifecycle_stepper import LifecycleStepper
from smartaccess.desktop.widgets.evolution.metric_strip import MetricStrip
from smartaccess.desktop.widgets.evolution.proposal_list import ProposalListItem

_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _tiles() -> list[MetricTile]:
    return [
        MetricTile("cases", "评测用例", "", "6", "条", "6 胜 · 0 负", "有效配对 6 / 6", "neutral"),
        MetricTile("rate", "成功率", "", "+100.0", "个百分点", "基线 0% → 候选 100%", "候选 6 / 6", "ok"),
        MetricTile("first", "一次通过率", "", "+50.0", "个百分点", "基线 50% → 候选 100%", "步骤比例", "ok"),
        MetricTile("p", "配对检验", "p =", "0.031", "", "差异显著", "α = 0.05", "ok"),
    ]


def test_lifecycle_stepper_states_and_responsive_height() -> None:
    _app()
    stepper = LifecycleStepper()
    stepper.set_steps(
        (
            StepView("校验", "done", "11/11 通过"),
            StepView("评测", "current", "通过 · 待确认"),
            StepView("审批", "pending", "未开始"),
            StepView("灰度", "pending", "未开始"),
        )
    )
    assert stepper.states() == ["done", "current", "pending", "pending"]
    assert stepper.heightForWidth(600) == 64
    assert stepper.heightForWidth(400) == 52
    stepper.resize(800, 76)
    stepper.show()
    QApplication.processEvents()
    assert not stepper.grab().isNull()


def test_metric_strip_reflows_4_2_1() -> None:
    _app()
    strip = MetricStrip()
    strip.set_tiles(_tiles())
    strip.resize(900, 200)
    strip.show()
    QApplication.processEvents()
    assert strip.columns() == 4
    strip.resize(600, 200)
    QApplication.processEvents()
    assert strip.columns() == 2
    strip.resize(350, 400)
    QApplication.processEvents()
    assert strip.columns() == 1
    strip.set_empty("尚未评测", "等待评测")
    assert strip._stack.currentIndex() == 1


def test_proposal_list_item_shows_title_and_dual_status() -> None:
    _app()
    row = ProposalRow(
        proposal_id="prop_1",
        title="调整 observe_result 的期望文本",
        artifact_label="工作流",
        artifact_id="wf_demo",
        lifecycle=StatusView("待评测", "warning"),
        evaluation=StatusView("通过", "ok"),
        risk=StatusView("R1 · 低风险", "neutral"),
        received_text="12-03 11:00",
        received_sort="2026-12-03T11:00:00",
    )
    item = ProposalListItem(row)
    item.resize(300, 76)
    item.show()
    QApplication.processEvents()
    assert item._lifecycle_pill.text() == "阶段 待评测"
    assert item._evaluation_pill.text() == "评测 通过"
    assert "prop_1" in item._title.toolTip()
    item.set_selected(True)
    assert item.property("selected") == "true"
    assert item._accent.property("selected") == "true"


def test_empty_state_and_diff_view() -> None:
    _app()
    empty = EmptyState("还没有改进提案", "等待 ScienceDiscovery 提交。")
    assert empty._title.text() == "还没有改进提案"
    diff = DiffView()
    diff.set_diff("--- a\n+++ b\n@@ -1 +1 @@\n-old\n+new\n", "1 处变更")
    html = diff.toHtml()
    assert "old" in html and "new" in html
    assert "#ECFDF5" in html or "#ecfdf5" in html


def test_reason_dialog_requires_text() -> None:
    _app()
    dialog = ReasonDialog("拒绝原因", "理由写入审计。")
    assert not dialog._ok.isEnabled()
    dialog._editor.setPlainText("重复提案")
    assert dialog._ok.isEnabled()
    assert dialog.reason() == "重复提案"


def test_high_risk_confirm_requires_checkbox() -> None:
    _app()
    dialog = ConfirmDialog("批准？", "高风险。", high_risk=True)
    assert not dialog._ok.isEnabled()
    dialog._ack.setChecked(True)
    assert dialog._ok.isEnabled()


def test_toast_text_and_visibility() -> None:
    _app()
    parent = QWidget()
    parent.resize(800, 600)
    parent.show()
    toast = Toast(parent)
    toast.show_message("已批准", "ok")
    assert toast._text.text() == "已批准"
    assert not toast.isHidden()
