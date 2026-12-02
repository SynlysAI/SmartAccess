"""进化页：步骤条引导 · 单主按钮 · 四个数字格 · 灰度圆点 · 标签页。

所有状态判断都在 ``EvolutionViewModel``（步骤条 / 主按钮 / 数字格 / 圆点 / 默认标签），
页面只负责排版与人工确认对话框。页面内没有 RSI 智能，也没有 AI 生成文字。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.widgets.background_worker import BackgroundTask
from smartaccess.desktop.widgets.cards import create_card
from smartaccess.desktop.widgets.status_pill import StatusPill
from smartaccess.desktop.widgets.table_style import configure_data_table
from smartaccess.desktop.shell.theme import DANGER, SUCCESS, SURFACE
from smartaccess.desktop.viewmodels.evolution_vm import (
    ARTIFACT_LABELS,
    CANARY_RUNS,
    GATE_LABELS,
    METRIC_LABELS,
    STEP_LABELS,
    EvolutionViewModel,
    decision_label,
    status_label,
)
from smartaccess.desktop.viewmodels.evolution_vm import _fmt, _signed
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.runtime.evolution.lifecycle import LifecycleError

_STEP_SYMBOL = {"done": "✓", "current": "●", "pending": "·", "failed": "✗", "reverted": "↩"}
_STEP_KIND = {"done": "ok", "current": "warning", "failed": "error"}
_STEP_NUMBER = ("1", "2", "3", "4")
_STATUS_KIND = {
    "active": "active",
    "canary": "warning",
    "validated": "ok",
    "approved": "ok",
    "rejected": "error",
    "rolled_back": "error",
    "superseded": "warning",
    "restore_failed": "error",
}
_DECISION_KIND = {"PASS": "ok", "FAIL": "error", "REQUIRES_HUMAN_REVIEW": "warning"}
_REASONS = {
    "validated": "写明放行理由（写入审计）：",
    "rolled_back": "回滚原因（写入审计）：",
    "rejected": "拒绝原因（写入审计）：",
}


class EvolutionPage(QWidget):
    """Edge Evolution Runtime 的桌面入口。"""

    def __init__(self, facade: RuntimeFacade, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vm = EvolutionViewModel(facade, self)
        self._vm.changed.connect(self.refresh)
        self._task: BackgroundTask | None = None
        self._selected: str | None = None
        self._detail: dict[str, Any] | None = None
        self._rows: list[dict[str, Any]] = []
        self._tab_key: tuple[str, str] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addLayout(self._build_header())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_list())
        splitter.addWidget(self._build_detail())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 1000])
        root.addWidget(splitter, 1)
        self.refresh()

    # ------------------------------------------------------------------ build
    def _build_header(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        title = QLabel("进化")
        title.setObjectName("PageTitle")
        self._count = QLabel("")
        self._count.setObjectName("PageHint")
        self._rollout_pill = StatusPill("")
        self._rollout_pill.setVisible(False)
        self._refresh_btn = QPushButton("刷新")
        self._refresh_btn.setObjectName("Secondary")
        self._refresh_btn.clicked.connect(self.refresh)
        layout.addWidget(title)
        layout.addWidget(self._count)
        layout.addStretch(1)
        layout.addWidget(self._rollout_pill)
        layout.addWidget(self._refresh_btn)
        return layout

    def _build_list(self) -> QWidget:
        card, layout = create_card(margins=(12, 12, 12, 12), spacing=8)
        layout.addWidget(self._section("改进提案"))
        self._list = QListWidget()
        self._list.setObjectName("ProposalList")
        self._list.setFixedWidth(300)
        self._list.currentItemChanged.connect(self._on_select)
        layout.addWidget(self._list, 1)
        self._list_hint = QLabel("")
        self._list_hint.setObjectName("PageHint")
        self._list_hint.setWordWrap(True)
        layout.addWidget(self._list_hint)
        return card

    def _build_detail(self) -> QWidget:
        card, layout = create_card(margins=(16, 14, 16, 14), spacing=14)
        layout.addLayout(self._build_stepper())
        layout.addLayout(self._build_hero())
        layout.addLayout(self._build_stats())
        self._progress = self._build_progress()
        layout.addWidget(self._progress)
        layout.addWidget(self._build_tabs(), 1)
        return card

    def _build_stepper(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(12)
        self._step_dots: list[StatusPill] = []
        self._step_labels: list[QLabel] = []
        for index, label in enumerate(STEP_LABELS):
            step = QVBoxLayout()
            step.setSpacing(6)
            dot = StatusPill(f" {_STEP_NUMBER[index]} ")
            dot.setMinimumWidth(34)
            name = QLabel(label)
            name.setObjectName("PageHint")
            name.setAlignment(Qt.AlignmentFlag.AlignCenter)
            step.addWidget(dot, 0, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            step.addWidget(name)
            self._step_dots.append(dot)
            self._step_labels.append(name)
            layout.addLayout(step, 1)
        return layout

    def _build_hero(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(4)
        self._hero_meta = QLabel("")
        self._hero_meta.setObjectName("PageHint")
        self._hero_text = QLabel("")
        self._hero_text.setObjectName("PageTitle")
        self._hero_reason = QLabel("")
        self._hero_reason.setObjectName("PageHint")
        self._hero_reason.setWordWrap(True)
        left.addWidget(self._hero_meta)
        left.addWidget(self._hero_text)
        left.addWidget(self._hero_reason)
        layout.addLayout(left, 1)

        self._primary_btn = QPushButton("")
        self._primary_btn.setMinimumWidth(140)
        self._primary_btn.clicked.connect(self._on_primary)
        self._more_btn = QPushButton("更多")
        self._more_btn.setObjectName("Secondary")
        self._more_menu = QMenu(self._more_btn)
        self._reject_action = self._more_menu.addAction("拒绝…", self._on_reject)
        self._evaluate_action = self._more_menu.addAction("重新评测", self._on_evaluate)
        self._more_menu.addSeparator()
        self._open_action = self._more_menu.addAction("打开评测文件", self._on_open_evaluation)
        self._more_btn.setMenu(self._more_menu)
        layout.addWidget(self._primary_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._more_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        return layout

    def _build_stats(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setSpacing(16)
        self._stat_values: list[QLabel] = []
        self._stat_names: list[QLabel] = []
        self._stat_captions: list[QLabel] = []
        for column in range(4):
            cell = QVBoxLayout()
            cell.setSpacing(2)
            value = QLabel("-")
            value.setObjectName("PageTitle")
            name = QLabel("")
            name.setObjectName("PageHint")
            caption = QLabel("")
            caption.setObjectName("PageHint")
            for widget in (name, value, caption):
                cell.addWidget(widget)
            grid.addLayout(cell, 0, column)
            grid.setColumnStretch(column, 1)
            grid.setColumnMinimumWidth(column, 150)
            self._stat_values.append(value)
            self._stat_names.append(name)
            self._stat_captions.append(caption)
        return grid

    def _build_progress(self) -> QWidget:
        box = QWidget()
        box.setStyleSheet(f"background-color: {SURFACE};")
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        title = QLabel("灰度")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        self._progress_pills: list[StatusPill] = []
        for _ in range(CANARY_RUNS):
            pill = StatusPill("·")
            pill.setFixedWidth(28)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(pill)
            self._progress_pills.append(pill)
        self._progress_text = QLabel("")
        self._progress_text.setObjectName("PageHint")
        layout.addWidget(self._progress_text)
        layout.addStretch(1)
        box.setVisible(False)
        return box

    def _build_tabs(self) -> QTabWidget:
        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_change_tab(), "变更")
        self._tabs.addTab(self._build_eval_tab(), "评测")
        self._tabs.addTab(self._build_checks_tab(), "校验")
        self._tabs.addTab(self._build_history_tab(), "记录")
        return self._tabs

    def _build_change_tab(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet(f"background-color: {SURFACE};")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)
        self._diff_meta = QLabel("")
        self._diff_meta.setObjectName("PageHint")
        self._diff = QPlainTextEdit()
        self._diff.setReadOnly(True)
        self._diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self._diff_meta)
        layout.addWidget(self._diff, 1)
        return page

    def _build_eval_tab(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet(f"background-color: {SURFACE};")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)
        self._metrics = self._table(("指标", "基线 → 候选", "Δ"))
        self._metrics.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._metrics)
        self._gates_row = QHBoxLayout()
        self._gates_row.setSpacing(6)
        self._gate_pills: list[StatusPill] = []
        layout.addLayout(self._gates_row)
        layout.addWidget(self._section("逐用例"))
        self._case_table = self._table(("用例", "基线", "候选", "耗时"))
        self._case_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._case_table, 1)
        return page

    def _build_checks_tab(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet(f"background-color: {SURFACE};")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)
        self._checks = self._table(("校验", "结果", "说明"))
        self._checks.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._checks, 1)
        return page

    def _build_history_tab(self) -> QWidget:
        page = QWidget()
        page.setStyleSheet(f"background-color: {SURFACE};")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.addWidget(self._section("提案理由"))
        self._rationale = QLabel("")
        self._rationale.setObjectName("PageHint")
        self._rationale.setWordWrap(True)
        self._rationale.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._rationale)
        layout.addWidget(self._section("迁移记录"))
        self._history = self._table(("时间", "迁移", "操作人", "理由"))
        self._history.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self._history, 1)
        return page

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("SectionTitle")
        return label

    @staticmethod
    def _table(headers: tuple[str, ...]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        configure_data_table(table, row_height=30, stretch_last=True)
        return table

    @staticmethod
    def _mark(item: QTableWidgetItem, passed: bool) -> None:
        item.setText("✓" if passed else "✗")
        item.setForeground(QColor(SUCCESS if passed else DANGER))

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        self._rows = self._vm.proposals()
        current = self._selected
        self._list.blockSignals(True)
        self._list.clear()
        for row in self._rows:
            item = QListWidgetItem(
                f"{row['proposal_id']}\n{ARTIFACT_LABELS.get(row['artifact_type'], row['artifact_type'])} · "
                f"{status_label(row['lifecycle_status'])}"
                + (
                    f" · {decision_label(row['decision'])}"
                    if row.get("decision") and row["lifecycle_status"] == "candidate"
                    else ""
                )
            )
            item.setData(Qt.ItemDataRole.UserRole, row["proposal_id"])
            self._list.addItem(item)
            if row["proposal_id"] == current:
                self._list.setCurrentItem(item)
        self._list.blockSignals(False)
        self._count.setText(f"{len(self._rows)} 条提案" if self._rows else "")
        self._list_hint.setText("" if self._rows else "AI Agent 通过 MCP 提交后出现在这里")

        rollout = self._vm.rollout_current()
        if rollout is None:
            self._rollout_pill.setVisible(False)
        else:
            done = len(rollout.get("runs") or [])
            self._rollout_pill.setVisible(True)
            self._rollout_pill.set_state(
                f"灰度 {status_label(rollout.get('state'))} · {done}/{rollout.get('canary_min_runs', CANARY_RUNS)}",
                _STATUS_KIND.get(str(rollout.get("state")), "warning"),
            )
        if self._selected is None and self._rows:
            self._list.setCurrentRow(0)
        elif self._selected is not None:
            self._load_detail(self._selected)
        else:
            self._clear_detail()

    def _on_select(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        self._selected = str(current.data(Qt.ItemDataRole.UserRole))
        self._tab_key = None
        self._load_detail(self._selected)

    def _clear_detail(self) -> None:
        self._detail = None
        self._hero_meta.setText("")
        self._hero_text.setText("选择左侧提案")
        self._hero_reason.setText("")
        self._primary_btn.setVisible(False)
        self._more_btn.setVisible(False)
        self._progress.setVisible(False)
        self._tabs.setVisible(False)

    def _load_detail(self, proposal_id: str) -> None:
        detail = self._vm.detail(proposal_id)
        if detail is None:
            self._clear_detail()
            return
        self._detail = detail
        self._tabs.setVisible(True)
        proposal = detail["proposal"]
        status = detail["lifecycle_status"]

        for index, state in enumerate(self._vm.step_states(detail)):
            self._step_dots[index].set_state(_STEP_SYMBOL[state], _STEP_KIND.get(state))
            font = self._step_labels[index].font()
            font.setBold(state == "current")
            self._step_labels[index].setFont(font)

        self._hero_meta.setText(
            f"{ARTIFACT_LABELS.get(proposal['artifact_type'], proposal['artifact_type'])} "
            f"{proposal['artifact_id']} · {len(proposal.get('mutation') or [])} 处变更 · {detail.get('effective_risk_level')}"
        )
        self._hero_text.setText(self._vm.hero_text(detail))
        self._hero_reason.setText(self._vm.reason_text(detail))

        action = self._vm.primary_action(detail)
        self._primary_btn.setText(action.label)
        self._primary_btn.setVisible(action.kind != "none")
        self._primary_btn.setEnabled(action.enabled)
        self._primary_btn.setObjectName("" if action.kind == "primary" else "Secondary")
        self._primary_btn.style().unpolish(self._primary_btn)
        self._primary_btn.style().polish(self._primary_btn)
        self._more_btn.setVisible(True)
        flags = self._vm.menu_actions(detail)
        self._reject_action.setEnabled(flags["reject"])
        self._evaluate_action.setEnabled(flags["evaluate"])
        self._open_action.setEnabled(flags["open"])

        for index, (name, value, caption) in enumerate(self._vm.stat_cells(detail)):
            self._stat_names[index].setText(name)
            self._stat_values[index].setText(value)
            self._stat_captions[index].setText(caption)
            for widget in (self._stat_names[index], self._stat_values[index], self._stat_captions[index]):
                widget.setVisible(True)
        for index in range(len(self._vm.stat_cells(detail)), 4):
            for widget in (self._stat_names[index], self._stat_values[index], self._stat_captions[index]):
                widget.setVisible(False)

        canary = detail.get("canary")
        show_progress = status in {"canary", "active", "rolled_back"}
        self._progress.setVisible(show_progress)
        if show_progress and canary:
            for pill, (symbol, kind) in zip(self._progress_pills, self._vm.run_pills(detail)):
                pill.set_state(symbol, kind)
            runs = canary.get("runs") or []
            last = runs[-1]["status"] if runs else "-"
            text = f"{len(runs)}/{canary.get('runs_required', CANARY_RUNS)}"
            if runs:
                text += f" · 最近 {last}"
            if canary.get("outcome"):
                text += f" · {canary.get('outcome')}"
            self._progress_text.setText(text)

        self._fill_change_tab(detail)
        self._fill_eval_tab(detail)
        self._fill_checks_tab(detail)
        self._fill_history_tab(detail)
        key = (proposal_id, status)
        if key != self._tab_key:
            self._tab_key = key
            names = [self._tabs.tabText(i) for i in range(self._tabs.count())]
            if self._vm.default_tab(detail) in names:
                self._tabs.setCurrentIndex(names.index(self._vm.default_tab(detail)))

    def _fill_change_tab(self, detail: dict[str, Any]) -> None:
        self._diff_meta.setText(
            f"基线 {str(detail.get('base_revision') or '')[7:19]} → 候选 {str(detail.get('target_revision') or '')[7:19]}"
        )
        self._diff.setPlainText(detail.get("diff") or detail.get("diff_error") or "无差异")

    def _fill_eval_tab(self, detail: dict[str, Any]) -> None:
        evaluation = detail.get("evaluation")
        result = (evaluation or {}).get("result") or {}
        metrics = result.get("metrics") or {}
        self._metrics.setRowCount(len(metrics))
        self._metrics.setFixedHeight(40 + 30 * max(1, len(metrics)))
        for row, (key, values) in enumerate(metrics.items()):
            items = (
                METRIC_LABELS.get(key, key),
                f"{_fmt(values.get('baseline'))} → {_fmt(values.get('candidate'))}",
                _signed(values.get("delta")),
            )
            for column, text in enumerate(items):
                self._metrics.setItem(row, column, QTableWidgetItem(text))
        while self._gates_row.count():
            item = self._gates_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._gate_pills = []
        for gate in result.get("safety_gate_results") or []:
            pill = StatusPill(f"{GATE_LABELS.get(gate.get('gate'), gate.get('gate'))} {'✓' if gate.get('passed') else '✗'}")
            pill.set_state(pill.text(), "ok" if gate.get("passed") else "error")
            self._gates_row.addWidget(pill)
            self._gate_pills.append(pill)
        self._gates_row.addStretch(1)
        cases = detail.get("per_case") or []
        self._case_table.setRowCount(len(cases))
        for row, case in enumerate(cases):
            base = case.get("baseline") or {}
            cand = case.get("candidate") or {}
            self._case_table.setItem(row, 0, QTableWidgetItem(str(case.get("case_id"))))
            for column, measure in ((1, base), (2, cand)):
                item = QTableWidgetItem()
                self._mark(item, bool(measure.get("passed")))
                self._case_table.setItem(row, column, item)
            seconds = cand.get("duration_seconds")
            self._case_table.setItem(row, 3, QTableWidgetItem(f"{seconds:.1f}" if seconds is not None else "-"))

    def _fill_checks_tab(self, detail: dict[str, Any]) -> None:
        checks = detail.get("checks") or []
        self._checks.setRowCount(len(checks))
        for row, check in enumerate(checks):
            self._checks.setItem(row, 0, QTableWidgetItem(str(check.get("name"))))
            item = QTableWidgetItem()
            self._mark(item, bool(check.get("passed")))
            self._checks.setItem(row, 1, item)
            self._checks.setItem(row, 2, QTableWidgetItem(str(check.get("detail") or "")))

    def _fill_history_tab(self, detail: dict[str, Any]) -> None:
        self._rationale.setText(str((detail.get("proposal") or {}).get("rationale") or ""))
        transitions = detail.get("transitions") or []
        self._history.setRowCount(len(transitions))
        for row, item in enumerate(transitions):
            values = (
                str(item.get("at") or "")[11:19],
                f"{status_label(item.get('from_status'))} → {status_label(item.get('to_status'))}",
                str(item.get("actor") or ""),
                str(item.get("reason") or ""),
            )
            for column, text in enumerate(values):
                self._history.setItem(row, column, QTableWidgetItem(text))

    # ------------------------------------------------------------------ actions
    def _run(self, task: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        if self._task is not None and self._task.isRunning():
            QMessageBox.information(self, "请稍候", "上一个操作还在执行。")
            return
        self._task = BackgroundTask(task, self)
        self._task.done.connect(on_done)
        self._task.error.connect(self._on_task_error)
        self._task.start()

    def _on_task_error(self, message: str) -> None:
        QMessageBox.warning(self, "操作被拒绝", message)
        self.refresh()

    def _transition(self, target: str, *, reason: str = "", confirmed: bool = False) -> None:
        pid = self._selected
        if not pid:
            return

        def task():
            try:
                return self._vm.transition(pid, target, reason=reason, confirmed_high_risk=confirmed)
            except LifecycleError as exc:
                raise RuntimeError(f"{exc.code}：{exc}") from exc

        self._run(task, lambda _result: self.refresh())

    def _ask_reason(self, target: str) -> str:
        text, ok = QInputDialog.getText(self, "理由", _REASONS.get(target, "理由（写入审计）："))
        return text.strip() if ok else ""

    def _on_primary(self) -> None:
        detail = self._detail
        if not detail:
            return
        action = self._vm.primary_action(detail)
        if not action.enabled or action.target is None:
            return
        reason = self._ask_reason(action.target) if action.needs_reason else ""
        if action.needs_reason and not reason:
            return
        prompts = {
            "validated": "标记为评测通过？",
            "approved": "批准这条提案？",
            "canary": "候选将写入正式配置，接下来 5 次运行被监控，任一触发自动回滚。开始灰度？",
            "rolled_back": "把基线写回正式配置？",
        }
        if QMessageBox.question(self, "确认", prompts.get(action.target, "继续？")) != QMessageBox.StandardButton.Yes:
            return
        self._transition(action.target, reason=reason, confirmed=action.confirm_high_risk)

    def _on_evaluate(self) -> None:
        if self._selected:
            self._run(lambda: self._vm.evaluate(self._selected), lambda _r: self.refresh())

    def _on_reject(self) -> None:
        reason = self._ask_reason("rejected")
        if reason:
            self._transition("rejected", reason=reason)

    def _on_open_evaluation(self) -> None:
        evaluation = (self._detail or {}).get("evaluation") or {}
        path = evaluation.get("path") if evaluation else None
        if path and Path(path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    def closeEvent(self, event) -> None:  # noqa: N802
        self._vm.close()
        super().closeEvent(event)
