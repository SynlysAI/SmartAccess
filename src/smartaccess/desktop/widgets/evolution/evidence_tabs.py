"""详细证据标签页：变更 / 评测 / 校验 / 记录，全部带明确空状态。"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHeaderView,
    QLabel,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.shell.theme import (
    BORDER_STRONG,
    DANGER,
    DANGER_SOFT,
    SUCCESS,
    SURFACE_ALT,
    WARNING,
)
from smartaccess.desktop.viewmodels.evolution_vm import (
    CaseRow,
    EvidenceData,
    MetricRow,
    ResultRow,
    SignTestView,
)
from smartaccess.desktop.widgets.collapsible_section import CollapsibleSection
from smartaccess.desktop.widgets.empty_state import EmptyState
from smartaccess.desktop.widgets.evolution.diff_view import DiffView
from smartaccess.desktop.widgets.table_style import configure_data_table


class _SignTestWidget(QFrame):
    """配对检验摘要：胜 / 负 / 平 / p 值 + 结论。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EvoSignTest")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        self._values: list[QLabel] = []
        for column, caption in enumerate(("胜", "负", "平", "p 值")):
            cell = QVBoxLayout()
            cell.setSpacing(0)
            label = QLabel(caption, self)
            label.setObjectName("EvoMetricLabel")
            value = QLabel("—", self)
            value.setObjectName("EvoMetricValue")
            value.setStyleSheet("font-size:16px;")
            cell.addWidget(label)
            cell.addWidget(value)
            grid.addLayout(cell, 0, column)
            grid.setColumnStretch(column, 1)
            self._values.append(value)
        layout.addLayout(grid)
        self._caption = QLabel("", self)
        self._caption.setObjectName("EvoBody")
        self._caption.setWordWrap(True)
        layout.addWidget(self._caption)
        self._note = QLabel("", self)
        self._note.setObjectName("EvoMicro")
        self._note.setWordWrap(True)
        layout.addWidget(self._note)

    def set_sign_test(self, view: SignTestView | None) -> None:
        self.setVisible(view is not None)
        if view is None:
            return
        for label, text in zip(
            self._values,
            (str(view.wins), str(view.losses), str(view.ties), f"p = {view.p_text}"),
            strict=True,
        ):
            label.setText(text)
        self._caption.setText(view.caption)
        color = {"ok": SUCCESS, "error": DANGER, "warning": WARNING}.get(view.kind, "#111827")
        self._caption.setStyleSheet(f"color: {color}; font-weight: 600;")
        self._note.setText(view.note)


class EvidenceTabs(QTabWidget):
    """四个证据标签页；只渲染 ViewModel 给出的展示数据。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EvoTabs")
        self.setUsesScrollButtons(False)
        self.addTab(self._tab_scroll(self._build_change_tab()), "变更")
        self.addTab(self._tab_scroll(self._build_eval_tab()), "评测")
        self.addTab(self._tab_scroll(self._build_checks_tab()), "校验")
        self.addTab(self._tab_scroll(self._build_history_tab()), "记录")

    @staticmethod
    def _tab_scroll(page: QWidget) -> QScrollArea:
        """标签页内部滚动，避免整个详情区被超长证据撑开。"""

        scroll = QScrollArea(page.parentWidget())
        scroll.setObjectName("EvoTabScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedHeight(320)
        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------------ build
    def _build_change_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        self._change_stack = QStackedWidget(page)
        layout.addWidget(self._change_stack, 1)

        content = QWidget(self._change_stack)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(6)
        self._change_meta = QLabel("", content)
        self._change_meta.setObjectName("EvoSectionMeta")
        content_layout.addWidget(self._change_meta)
        self._mutation_table = self._table(("#", "目标", "变更", "新值"))
        self._mutation_table.setMaximumHeight(150)
        content_layout.addWidget(self._mutation_table)
        self._diff_view = DiffView(content)
        self._diff_section = CollapsibleSection(
            "查看 YAML 差异", self._diff_view, content, expanded=False
        )
        content_layout.addWidget(self._diff_section, 1)
        self._change_stack.addWidget(content)

        self._change_empty = EmptyState("", "", self._change_stack)
        self._change_stack.addWidget(self._change_empty)
        self._change_stack.setCurrentIndex(0)
        page.setMinimumHeight(520)
        return page

    def _build_eval_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        self._eval_stack = QStackedWidget(page)
        layout.addWidget(self._eval_stack, 1)

        content = QWidget(self._eval_stack)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(6)
        self._eval_meta = QLabel("", content)
        self._eval_meta.setObjectName("EvoSectionMeta")
        content_layout.addWidget(self._eval_meta)
        content_layout.addWidget(self._section("指标明细"))
        self._metric_table = self._table(("指标", "基线", "候选", "变化", "说明"))
        self._metric_table.setMaximumHeight(130)
        content_layout.addWidget(self._metric_table)
        content_layout.addWidget(self._section("配对检验"))
        self._sign_test = _SignTestWidget(content)
        content_layout.addWidget(self._sign_test)
        content_layout.addWidget(self._section("安全门"))
        self._gate_table = self._table(("安全门", "结果", "说明"))
        self._gate_table.setMaximumHeight(190)
        content_layout.addWidget(self._gate_table)
        content_layout.addWidget(self._section("逐用例"))
        self._case_table = self._table(("用例", "基线", "候选", "变化", "耗时", "说明"))
        self._case_table.setMinimumHeight(160)
        content_layout.addWidget(self._case_table, 1)
        self._case_empty = QLabel("没有逐用例数据 · 本次评测未返回逐用例明细。", content)
        self._case_empty.setObjectName("EvoMeta")
        self._case_empty.setWordWrap(True)
        content_layout.addWidget(self._case_empty)
        self._case_empty.hide()
        self._eval_stack.addWidget(content)

        self._eval_empty = EmptyState("", "", self._eval_stack)
        self._eval_stack.addWidget(self._eval_empty)
        self._eval_stack.setCurrentIndex(0)
        page.setMinimumHeight(700)
        return page

    def _build_checks_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        self._checks_stack = QStackedWidget(page)
        layout.addWidget(self._checks_stack, 1)

        content = QWidget(self._checks_stack)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(6)
        self._checks_summary = QLabel("", content)
        self._checks_summary.setObjectName("EvoSectionMeta")
        content_layout.addWidget(self._checks_summary)
        self._checks_table = self._table(("校验项", "结果", "说明"))
        content_layout.addWidget(self._checks_table, 1)
        self._checks_stack.addWidget(content)

        self._checks_empty = EmptyState("", "", self._checks_stack)
        self._checks_stack.addWidget(self._checks_empty)
        self._checks_stack.setCurrentIndex(0)
        page.setMinimumHeight(340)
        return page

    def _build_history_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self._section("ScienceDiscovery 提交理由"))
        self._rationale = QLabel("", page)
        self._rationale.setObjectName("EvoBody")
        self._rationale.setWordWrap(True)
        self._rationale.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._rationale.setStyleSheet(
            f"background: {SURFACE_ALT}; color: #374151; border-left: 3px solid {BORDER_STRONG};"
            "border-radius: 4px; padding: 8px 10px;"
        )
        layout.addWidget(self._rationale)
        layout.addWidget(self._section("生命周期记录"))
        self._history_table = self._table(("时间", "变更", "操作人", "理由", "风险"))
        layout.addWidget(self._history_table, 1)
        self._history_empty = QLabel(
            "尚无生命周期记录 · 提案提交后，审批、灰度与回滚操作会记录在这里。",
            page,
        )
        self._history_empty.setObjectName("EvoMeta")
        self._history_empty.setWordWrap(True)
        layout.addWidget(self._history_empty)
        self._history_empty.hide()
        page.setMinimumHeight(340)
        return page

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("EvoSectionTitle")
        return label

    @staticmethod
    def _table(headers: tuple[str, ...]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setObjectName("EvoTable")
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setWordWrap(False)
        configure_data_table(table, row_height=32, stretch_last=True)
        return table

    # ------------------------------------------------------------------ data
    def set_data(self, data: EvidenceData) -> None:
        self._set_change(data)
        self._set_eval(data)
        self._set_checks(data)
        self._set_history(data)

    def _set_change(self, data: EvidenceData) -> None:
        if data.diff_error:
            self._change_stack.setCurrentIndex(1)
            self._change_empty.set_content(
                "无法生成变更对比",
                data.diff_error,
                icon="!",
            )
            return
        self._change_stack.setCurrentIndex(0)
        self._change_meta.setText(data.diff_meta)
        self._fill_mutation_table(data)
        self._diff_view.set_diff(data.diff_text, data.diff_meta)
        self._diff_section.setVisible(bool(data.diff_text))

    def _set_eval(self, data: EvidenceData) -> None:
        status = data.evaluation_status
        if status != "done":
            self._eval_stack.setCurrentIndex(1)
            if status == "running":
                self._eval_empty.set_content("评测进行中", "离线评测通常在几十秒内完成，完成后会自动更新。", icon="◌")
                self._eval_empty.set_busy(True)
            elif status == "pending":
                self._eval_empty.set_content("排队等待评测", "评测队列中还有其他任务，请稍候。", icon="◌")
                self._eval_empty.set_busy(True)
            elif status == "failed":
                self._eval_empty.set_content("评测失败", data.evaluation_error or "离线评测未能完成。", icon="!")
                self._eval_empty.set_busy(False)
            elif status == "not_applicable":
                self._eval_empty.set_content("当前状态不需要评测", "提案已终止，不再执行离线评测。", icon="—")
                self._eval_empty.set_busy(False)
            elif status == "superseded":
                self._eval_empty.set_content("评测已取代", data.evaluation_error or "基线版本已更新。", icon="—")
                self._eval_empty.set_busy(False)
            else:
                self._eval_empty.set_content(
                    "尚未评测",
                    "通过校验后自动开始离线评测；也可以在「更多」中重新评测。",
                    icon="◌",
                )
                self._eval_empty.set_busy(False)
            return
        self._eval_stack.setCurrentIndex(0)
        self._eval_meta.setText(data.evaluation_meta)
        self._fill_metric_table(data.metric_rows)
        self._sign_test.set_sign_test(data.sign_test)
        self._fill_result_table(self._gate_table, data.gate_rows, "安全门")
        self._fill_case_table(data.case_rows)
        self._case_empty.setVisible(not data.case_rows)
        self._case_table.setVisible(bool(data.case_rows))

    def _set_checks(self, data: EvidenceData) -> None:
        if not data.check_rows:
            self._checks_stack.setCurrentIndex(1)
            self._checks_empty.set_content(
                "没有校验记录",
                "提案收件时的 12 项校验结果会显示在这里。",
                icon="◌",
            )
            return
        self._checks_stack.setCurrentIndex(0)
        self._checks_summary.setText(data.checks_summary)
        self._fill_result_table(self._checks_table, data.check_rows, "校验")

    def _set_history(self, data: EvidenceData) -> None:
        self._rationale.setText(data.rationale or "未提供理由")
        rows = data.history_rows
        self._history_table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            values = (item.at, item.transition, item.actor, item.reason, item.risk)
            for column, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                if column == 1:
                    cell.setForeground(QColor("#374151"))
                self._history_table.setItem(row, column, cell)
        has_rows = bool(rows)
        self._history_table.setVisible(has_rows)
        self._history_empty.setVisible(not has_rows)

    # ------------------------------------------------------------------ table fill
    def _fill_mutation_table(self, data: EvidenceData) -> None:
        rows = data.mutation_rows
        self._mutation_table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            for column, text in enumerate((str(item.index), item.target, item.action, item.value)):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                self._mutation_table.setItem(row, column, cell)
        header = self._mutation_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

    def _fill_metric_table(self, rows: tuple[MetricRow, ...]) -> None:
        self._metric_table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            values = (item.label, item.baseline, item.candidate, item.delta, item.note)
            for column, text in enumerate(values):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                if column == 3:
                    cell.setForeground(QColor(_tone_color(item.kind)))
                self._metric_table.setItem(row, column, cell)
        header = self._metric_table.horizontalHeader()
        for column in range(4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)

    def _fill_result_table(self, table: QTableWidget, rows: tuple[ResultRow, ...], _kind: str) -> None:
        table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            name = QTableWidgetItem(item.label)
            result = QTableWidgetItem("通过" if item.passed else "失败")
            result.setForeground(QColor(SUCCESS if item.passed else DANGER))
            detail = QTableWidgetItem(item.detail)
            detail.setToolTip(item.detail)
            table.setItem(row, 0, name)
            table.setItem(row, 1, result)
            table.setItem(row, 2, detail)
            if not item.passed:
                for column in range(3):
                    table.item(row, column).setBackground(QColor(DANGER_SOFT))
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

    def _fill_case_table(self, rows: tuple[CaseRow, ...]) -> None:
        self._case_table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            base = QTableWidgetItem(item.baseline)
            base.setForeground(QColor(SUCCESS if item.baseline_passed else DANGER))
            candidate = QTableWidgetItem(item.candidate)
            candidate.setForeground(QColor(SUCCESS if item.candidate_passed else DANGER))
            change = QTableWidgetItem(item.change)
            change.setForeground(QColor(_tone_color(item.kind)))
            detail = QTableWidgetItem(item.detail)
            detail.setToolTip(item.detail)
            self._case_table.setItem(row, 0, QTableWidgetItem(item.case_id))
            self._case_table.setItem(row, 1, base)
            self._case_table.setItem(row, 2, candidate)
            self._case_table.setItem(row, 3, change)
            self._case_table.setItem(row, 4, QTableWidgetItem(item.duration))
            self._case_table.setItem(row, 5, detail)
        header = self._case_table.horizontalHeader()
        for column in range(5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)


def _tone_color(kind: str) -> str:
    return {"ok": SUCCESS, "error": DANGER, "warning": WARNING}.get(kind, "#111827")
