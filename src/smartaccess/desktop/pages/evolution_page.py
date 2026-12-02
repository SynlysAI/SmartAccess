"""进化页：提案收件 · 12 项校验 · 基线→候选 Diff · 离线评测 · 审批 · 灰度进度 · 回滚。

只做展示与人工决策入口：所有事实来自 ``EvolutionViewModel``，页面不改任何文件；
没有「生成候选」入口——候选只来自 AI Agent 侧的 Improvement Proposal。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.widgets.background_worker import BackgroundTask
from smartaccess.desktop.widgets.cards import create_card
from smartaccess.desktop.widgets.status_pill import StatusPill
from smartaccess.desktop.widgets.table_style import configure_data_table
from smartaccess.desktop.shell.theme import DANGER, SUCCESS, WARNING
from smartaccess.desktop.viewmodels.evolution_vm import (
    ARTIFACT_LABELS,
    EvolutionViewModel,
    decision_label,
    status_label,
)
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.runtime.evolution.lifecycle import LifecycleError

CHECK_HEADERS = ("校验", "结果", "说明")
METRIC_HEADERS = ("指标", "基线", "候选", "Δ")
GATE_HEADERS = ("安全门", "结论", "说明")
PAGE_HINT = (
    "AI Agent 提案 → 站端校验 → 离线评测（stub 站点影子重放，不代表真机）→ 人工审批 "
    "→ 灰度试用（真实运行）→ 转正 / 自动回滚。界面内无 RSI 智能，不生成候选。"
)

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

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addLayout(self._build_header())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_list())
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._build_detail())
        splitter.addWidget(scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        root.addWidget(splitter, 1)
        root.addLayout(self._build_actions())
        self.refresh()

    # ------------------------------------------------------------------ build
    def _build_header(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        title = QLabel("进化")
        title.setObjectName("PageTitle")
        hint = QLabel(PAGE_HINT)
        hint.setObjectName("PageHint")
        hint.setWordWrap(True)
        self._rollout_pill = StatusPill("当前无灰度")
        refresh = QPushButton("刷新")
        refresh.setObjectName("Secondary")
        refresh.clicked.connect(self.refresh)
        layout.addWidget(title)
        layout.addWidget(hint, 1)
        layout.addWidget(self._rollout_pill)
        layout.addWidget(refresh)
        return layout

    def _build_list(self) -> QWidget:
        card, layout = create_card(margins=(12, 12, 12, 12), spacing=8)
        layout.addWidget(self._section("改进提案"))
        self._list = QListWidget()
        self._list.setObjectName("ProposalList")
        self._list.setFixedWidth(300)
        self._list.currentItemChanged.connect(self._on_select)
        layout.addWidget(self._list, 1)
        self._list_hint = QLabel("尚无提案")
        self._list_hint.setObjectName("PageHint")
        self._list_hint.setWordWrap(True)
        layout.addWidget(self._list_hint)
        return card

    def _build_detail(self) -> QWidget:
        card, layout = create_card(margins=(12, 12, 12, 12), spacing=10)
        head = QHBoxLayout()
        self._title = QLabel("选择左侧提案查看详情")
        self._title.setObjectName("SectionTitle")
        self._status_pill = StatusPill("")
        self._decision_pill = StatusPill("")
        head.addWidget(self._title, 1)
        head.addWidget(self._status_pill)
        head.addWidget(self._decision_pill)
        layout.addLayout(head)
        self._summary = QLabel("")
        self._summary.setObjectName("PageHint")
        self._summary.setWordWrap(True)
        layout.addWidget(self._summary)

        self._checks = self._table(CHECK_HEADERS)
        self._checks.setMaximumHeight(250)
        self._metrics = self._table(METRIC_HEADERS)
        self._metrics.setMaximumHeight(120)
        self._gates = self._table(GATE_HEADERS)
        self._gates.setMaximumHeight(150)
        self._stats = QLabel("")
        self._stats.setObjectName("PageHint")
        self._stats.setWordWrap(True)
        self._reasons = QLabel("")
        self._reasons.setObjectName("PageHint")
        self._reasons.setWordWrap(True)
        self._diff = QPlainTextEdit()
        self._diff.setReadOnly(True)
        self._diff.setObjectName("DiffView")
        self._diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._diff.setMinimumHeight(160)
        self._diff.setMaximumHeight(260)
        self._timeline = QLabel("")
        self._timeline.setObjectName("PageHint")
        self._timeline.setWordWrap(True)
        self._canary = QLabel("")
        self._canary.setObjectName("PageHint")
        self._canary.setWordWrap(True)

        for title, widget in (
            ("收件校验（intake）", self._checks),
            ("离线评测", self._metrics),
            ("安全门", self._gates),
            ("变更（基线 → 候选）", self._diff),
        ):
            layout.addWidget(self._section(title))
            layout.addWidget(widget)
        layout.addWidget(self._stats)
        layout.addWidget(self._reasons)
        layout.addWidget(self._section("生命周期"))
        layout.addWidget(self._timeline)
        layout.addWidget(self._canary)
        return card

    def _build_actions(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        self._reject_btn = self._button("拒绝…", self._on_reject, "Danger")
        self._evaluate_btn = self._button("重新评测", self._on_evaluate)
        self._validate_btn = self._button("标记评测通过", self._on_validate)
        self._approve_btn = self._button("批准", self._on_approve)
        self._canary_btn = self._button("开始灰度", self._on_canary)
        self._rollback_btn = self._button("回滚…", self._on_rollback, "Danger")
        self._evidence_btn = self._button("打开评测文件", self._on_open_evaluation)
        self._evaluate_btn.setToolTip("在 stub 站点重新跑一遍离线用例（基线 ×2、候选 ×1），不碰仪器")
        self._validate_btn.setToolTip("candidate → validated：需要评测 PASS，或「需人工判断」时填写理由")
        self._approve_btn.setToolTip("validated → approved：人工批准；有效风险 ≥ R2 需二次确认")
        self._canary_btn.setToolTip("approved → canary：候选写入正式配置，接下来 5 次真实运行被监控")
        self._rollback_btn.setToolTip("canary / active → rolled_back：把基线写回正式配置")
        for button in (
            self._reject_btn,
            self._evaluate_btn,
            self._validate_btn,
            self._approve_btn,
            self._canary_btn,
            self._rollback_btn,
        ):
            layout.addWidget(button)
        layout.addStretch(1)
        layout.addWidget(self._evidence_btn)
        return layout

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
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        configure_data_table(table, row_height=30, stretch_last=True)
        return table

    def _button(self, text: str, slot, object_name: str = "Secondary") -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(object_name)
        button.clicked.connect(slot)
        return button

    @staticmethod
    def _fill(table: QTableWidget, rows: list[tuple[str, str, str]], *, color_column: int = 1) -> None:
        table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == color_column:
                    if value in {"✓", "通过", "passed"}:
                        item.setForeground(QColor(SUCCESS))
                    elif value in {"✗", "失败", "violated"}:
                        item.setForeground(QColor(DANGER))
                table.setItem(row, column, item)

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        self._rows = self._vm.proposals()
        current = self._selected
        self._list.blockSignals(True)
        self._list.clear()
        for row in self._rows:
            item = QListWidgetItem(
                f"{row['proposal_id']}\n{ARTIFACT_LABELS.get(row['artifact_type'], row['artifact_type'])} · "
                f"{status_label(row['lifecycle_status'])} · {decision_label(row['decision'])} · {row['effective_risk_level']}"
            )
            item.setData(Qt.ItemDataRole.UserRole, row["proposal_id"])
            self._list.addItem(item)
            if row["proposal_id"] == current:
                self._list.setCurrentItem(item)
        self._list.blockSignals(False)
        self._list_hint.setText(
            f"{len(self._rows)} 条提案 · 离线评测在 stub 站点重放，不代表真实仪器能力"
            if self._rows
            else "尚无提案：AI Agent 通过 MCP submit_proposal 提交后出现在这里"
        )
        rollout = self._vm.rollout_current()
        if rollout is None:
            self._rollout_pill.set_state("当前无灰度", None)
        else:
            done, need = len(rollout.get("runs") or []), int(rollout.get("canary_min_runs") or 5)
            self._rollout_pill.set_state(
                f"{status_label(rollout.get('state'))} · {rollout.get('proposal_id')} · {done}/{need} 次运行",
                _STATUS_KIND.get(str(rollout.get("state")), "warning"),
            )
        if self._selected is None and self._rows:
            self._list.setCurrentRow(0)
        elif self._selected is not None:
            self._load_detail(self._selected)
        self._update_actions()

    def _on_select(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        self._selected = str(current.data(Qt.ItemDataRole.UserRole))
        self._load_detail(self._selected)

    def _load_detail(self, proposal_id: str) -> None:
        detail = self._vm.detail(proposal_id)
        self._detail = detail
        if detail is None:
            self._title.setText("提案不存在")
            return
        proposal = detail["proposal"]
        self._title.setText(
            f"{proposal_id} · {ARTIFACT_LABELS.get(proposal['artifact_type'], proposal['artifact_type'])} "
            f"{proposal['artifact_id']} · 有效风险 {detail.get('effective_risk_level')}"
        )
        self._status_pill.set_state(
            status_label(detail["lifecycle_status"]),
            _STATUS_KIND.get(detail["lifecycle_status"], "warning"),
        )
        evaluation = detail.get("evaluation")
        decision = evaluation.get("decision") if evaluation else None
        self._decision_pill.set_state(
            decision_label(decision) if evaluation else status_label(detail.get("evaluation_status")),
            _DECISION_KIND.get(decision or "", None),
        )
        rationale = proposal.get("rationale") or ""
        self._summary.setText(
            f"理由：{rationale[:300]}\n基线 {str(detail.get('base_revision') or '')[7:19]} → 候选 "
            f"{str(detail.get('target_revision') or '')[7:19]} · 证据 {len(proposal.get('evidence_refs') or [])} 条"
        )
        self._fill(
            self._checks,
            [
                (
                    str(check.get("name")),
                    "✓" if check.get("passed") else "✗",
                    str(check.get("detail") or ""),
                )
                for check in detail.get("checks") or []
            ],
        )
        metric_rows: list[tuple[str, str, str]] = []
        gate_rows: list[tuple[str, str, str]] = []
        if evaluation and evaluation.get("result"):
            for name, values in (evaluation["result"].get("metrics") or {}).items():
                metric_rows.append(
                    (
                        name,
                        self._num(values.get("baseline")),
                        self._num(values.get("candidate")),
                        self._num(values.get("delta")),
                    )
                )
            for gate in evaluation["result"].get("safety_gate_results") or []:
                gate_rows.append(
                    (str(gate.get("gate")), "通过" if gate.get("passed") else "失败", str(gate.get("detail") or ""))
                )
        self._fill(self._metrics, metric_rows)
        self._fill(self._gates, gate_rows)
        stats = evaluation.get("statistics") if evaluation else None
        if stats:
            self._stats.setText(
                f"配对符号检验：wins {stats.get('wins')} / losses {stats.get('losses')} / ties {stats.get('ties')} · "
                f"p = {stats.get('p_value')} · {stats.get('verdict')}"
                + ("（样本不足，人工判断）" if stats.get("underpowered") else "")
                + f" · 数据集 {str(evaluation.get('dataset_revision') or '')[7:19]}"
            )
        else:
            self._stats.setText(
                f"评测：{status_label(detail.get('evaluation_status'))}"
                + (f" · {evaluation.get('error')}" if evaluation and evaluation.get("error") else "")
            )
        reasons = (evaluation or {}).get("result", {}).get("decision_reasons") if evaluation else None
        self._reasons.setText("\n".join(f"· {reason}" for reason in reasons or []))
        self._diff.setPlainText(detail.get("diff") or detail.get("diff_error") or "（无差异）")
        self._timeline.setText(
            "\n".join(
                f"{item.get('at', '')[11:19]}  {status_label(item.get('from_status'))} → "
                f"{status_label(item.get('to_status'))} · {item.get('actor')}"
                + (f" · {item.get('reason')}" if item.get("reason") else "")
                for item in detail.get("transitions") or []
            )
            or "尚无迁移（提交即 candidate / rejected）"
        )
        canary = detail.get("canary")
        if canary:
            runs = canary.get("runs") or []
            self._canary.setText(
                f"灰度：{status_label(canary.get('state'))} · {len(runs)}/{canary.get('runs_required')} 次真实运行 · "
                + "，".join(f"{run.get('status')}" for run in runs)
                + (f" · {canary.get('outcome')}" if canary.get("outcome") else "")
            )
        else:
            self._canary.setText("")
        self._update_actions()

    def _update_actions(self) -> None:
        pid = self._selected
        detail = self._detail if pid else None
        status = detail.get("lifecycle_status") if detail else None
        evaluation_done = bool(detail and detail.get("evaluation") and detail["evaluation"].get("decision"))
        self._reject_btn.setEnabled(status in {"candidate", "validated", "approved"})
        self._evaluate_btn.setEnabled(status in {"candidate", "validated", "approved"})
        self._validate_btn.setEnabled(status == "candidate" and evaluation_done)
        self._approve_btn.setEnabled(status == "validated")
        self._canary_btn.setEnabled(status == "approved")
        self._rollback_btn.setEnabled(status in {"canary", "active"})
        self._evidence_btn.setEnabled(bool(detail and detail.get("evaluation")))

    # ------------------------------------------------------------------ actions
    def _run(self, task, on_done: str) -> None:
        if self._task is not None and self._task.isRunning():
            QMessageBox.information(self, "请稍候", "上一个操作还在执行。")
            return
        self._task = BackgroundTask(task, self)
        self._task.done.connect(getattr(self, on_done))
        self._task.error.connect(self._on_task_error)
        self._task.start()

    def _on_task_error(self, message: str) -> None:
        QMessageBox.warning(self, "操作被拒绝", message)
        self.refresh()

    def _on_evaluate(self) -> None:
        if self._selected:
            self._run(lambda: self._vm.evaluate(self._selected), "_after_evaluate")

    def _after_evaluate(self, _result) -> None:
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

        self._run(task, "_after_transition")

    def _after_transition(self, _result) -> None:
        self.refresh()

    def _on_validate(self) -> None:
        detail = self._detail or {}
        decision = ((detail.get("evaluation") or {}).get("decision")) if detail else None
        reason = ""
        if decision == "REQUIRES_HUMAN_REVIEW":
            reason, ok = QInputDialog.getText(
                self,
                "人工判断",
                "评测结论为「需人工判断」（样本不足或不显著）。请写明放行理由（写入审计）：",
            )
            if not ok or not reason.strip():
                return
        if QMessageBox.question(self, "确认", "把这条提案标记为「评测通过」？") == QMessageBox.StandardButton.Yes:
            self._transition("validated", reason=reason)

    def _on_approve(self) -> None:
        detail = self._detail or {}
        risk = str(detail.get("effective_risk_level") or "R1")
        text = "批准这条提案进入灰度队列？"
        if risk in {"R2", "R3"}:
            text = f"有效风险为 {risk}。批准后灰度期间真实运行将使用候选，确认已核对 diff？"
        if QMessageBox.question(self, "确认批准", text) == QMessageBox.StandardButton.Yes:
            self._transition("approved", confirmed=risk in {"R2", "R3"})

    def _on_canary(self) -> None:
        if QMessageBox.question(
            self,
            "开始灰度",
            "候选将写入正式配置路径，接下来 5 次真实运行被监控；任一回滚触发命中即自动恢复基线。继续？",
        ) == QMessageBox.StandardButton.Yes:
            self._transition("canary")

    def _on_rollback(self) -> None:
        reason, ok = QInputDialog.getText(self, "回滚", "回滚原因（写入审计）：")
        if ok and reason.strip():
            self._transition("rolled_back", reason=reason.strip())

    def _on_reject(self) -> None:
        reason, ok = QInputDialog.getText(self, "拒绝", "拒绝原因（写入审计）：")
        if ok and reason.strip():
            self._transition("rejected", reason=reason.strip())

    def _on_open_evaluation(self) -> None:
        detail = self._detail
        evaluation = (detail or {}).get("evaluation") or {}
        path = evaluation.get("path") if evaluation else None
        if path and Path(path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    @staticmethod
    def _num(value: Any) -> str:
        if value is None:
            return "-"
        try:
            return f"{float(value):.3f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)
        except (TypeError, ValueError):
            return str(value)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._vm.close()
        super().closeEvent(event)
