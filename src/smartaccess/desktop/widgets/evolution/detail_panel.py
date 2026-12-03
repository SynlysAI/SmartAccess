"""右侧提案评审工作区：阶段、摘要、评测数据与证据。"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.viewmodels.evolution_vm import (
    EvolutionViewModel,
    evaluation_meta,
    format_timestamp,
    proposal_title,
)
from smartaccess.desktop.widgets.empty_state import EmptyState
from smartaccess.desktop.widgets.evolution.evidence_tabs import EvidenceTabs
from smartaccess.desktop.widgets.evolution.lifecycle_stepper import (
    CanaryProgressBar,
    LifecycleStepper,
)
from smartaccess.desktop.widgets.evolution.metric_strip import MetricStrip
from smartaccess.desktop.widgets.status_pill import StatusPill


class DetailPanel(QStackedWidget):
    """选中提案的完整评审工作区。"""

    primary_clicked = pyqtSignal()
    reject_requested = pyqtSignal()
    evaluate_requested = pyqtSignal()
    open_evaluation_requested = pyqtSignal()

    def __init__(self, vm: EvolutionViewModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vm = vm
        self._proposal_id: str | None = None
        self._lifecycle_status: str | None = None
        self._detail: dict[str, Any] | None = None
        self._action = None
        self._busy = False
        self._eyebrow_text = ""
        self._headline_text = ""
        self._id_text = ""

        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("EvoScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._card = QFrame(self._scroll)
        self._card.setObjectName("EvoDetailCard")
        self._card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._scroll.setWidget(self._card)
        self._build_card()
        self.addWidget(self._scroll)

        self._empty = EmptyState("", "", self)
        self.addWidget(self._empty)
        self.setCurrentWidget(self._empty)

    # ------------------------------------------------------------------ build
    def _build_card(self) -> None:
        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(13)

        top = QHBoxLayout()
        top.setSpacing(8)
        self._eyebrow = QLabel("", self._card)
        self._eyebrow.setObjectName("EvoEyebrow")
        self._eyebrow.setWordWrap(True)
        top.addWidget(self._eyebrow, 1)
        self._risk_pill = StatusPill("", self._card, clickable=False)
        top.addWidget(self._risk_pill, 0)
        layout.addLayout(top)

        self._headline = QLabel("", self._card)
        self._headline.setObjectName("EvoHeadline")
        self._headline.setWordWrap(True)
        layout.addWidget(self._headline)

        self._id_line = QLabel("", self._card)
        self._id_line.setObjectName("EvoMono")
        self._id_line.setWordWrap(True)
        layout.addWidget(self._id_line)

        status = QGridLayout()
        status.setContentsMargins(0, 2, 0, 2)
        status.setHorizontalSpacing(10)
        status.setVerticalSpacing(6)
        self._status_values: list[QWidget] = []
        for index, caption in enumerate(("生命周期", "评测结论")):
            cap = QLabel(caption, self._card)
            cap.setObjectName("EvoStatusCaption")
            value: QWidget = StatusPill("", self._card, clickable=False)
            self._status_values.append(value)
            group = QHBoxLayout()
            group.setSpacing(6)
            group.addWidget(cap)
            group.addWidget(value)
            group.addStretch(1)
            status.addLayout(group, index // 2, index % 2)
        status.setColumnStretch(0, 1)
        status.setColumnStretch(1, 1)
        layout.addLayout(status)

        stage_head = QHBoxLayout()
        stage_head.setSpacing(8)
        stage_head.addWidget(self._section("当前阶段"))
        self._position = QLabel("", self._card)
        self._position.setObjectName("EvoSectionMeta")
        self._position.setWordWrap(True)
        stage_head.addStretch(1)
        stage_head.addWidget(self._position)
        layout.addLayout(stage_head)
        self._stepper = LifecycleStepper(self._card)
        layout.addWidget(self._stepper)
        self._canary = CanaryProgressBar(self._card)
        layout.addWidget(self._canary)

        self._summary = QFrame(self._card)
        self._summary.setObjectName("EvoSummaryBand")
        self._summary_grid = QGridLayout(self._summary)
        self._summary_grid.setContentsMargins(16, 12, 16, 12)
        self._summary_grid.setHorizontalSpacing(16)
        self._summary_grid.setVerticalSpacing(6)
        self._summary_text = QWidget(self._summary)
        summary_layout = QVBoxLayout(self._summary_text)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(4)
        eyebrow = QLabel("当前结论", self._summary_text)
        eyebrow.setObjectName("EvoEyebrow")
        summary_layout.addWidget(eyebrow)
        self._summary_headline = QLabel("", self._summary_text)
        self._summary_headline.setObjectName("EvoSummaryHeadline")
        self._summary_headline.setWordWrap(True)
        summary_layout.addWidget(self._summary_headline)
        self._summary_reason = QLabel("", self._summary_text)
        self._summary_reason.setObjectName("EvoSummaryReason")
        self._summary_reason.setWordWrap(True)
        summary_layout.addWidget(self._summary_reason)
        self._summary_next = QLabel("", self._summary_text)
        self._summary_next.setObjectName("EvoSummaryNext")
        self._summary_next.setWordWrap(True)
        summary_layout.addWidget(self._summary_next)
        self._risk_note = QFrame(self._summary_text)
        self._risk_note.setObjectName("EvoRiskNote")
        risk_layout = QHBoxLayout(self._risk_note)
        risk_layout.setContentsMargins(10, 7, 10, 7)
        self._risk_note_text = QLabel("", self._risk_note)
        self._risk_note_text.setObjectName("EvoRiskNoteText")
        self._risk_note_text.setWordWrap(True)
        risk_layout.addWidget(self._risk_note_text)
        summary_layout.addWidget(self._risk_note)
        self._risk_note.hide()

        self._summary_actions = QWidget(self._summary)
        actions_box = QVBoxLayout(self._summary_actions)
        actions_box.setContentsMargins(0, 0, 0, 0)
        actions_box.setSpacing(6)
        actions_box.addStretch(1)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self._primary_btn = QPushButton("", self._summary_actions)
        self._primary_btn.setMinimumWidth(120)
        self._primary_btn.clicked.connect(self.primary_clicked.emit)
        self._more_btn = QPushButton("更多", self._summary_actions)
        self._more_btn.setObjectName("Secondary")
        self._more_menu = QMenu(self._more_btn)
        self._more_menu.setToolTipsVisible(True)
        self._reject_action = self._more_menu.addAction("拒绝…")
        self._reject_action.triggered.connect(lambda: self.reject_requested.emit())
        self._evaluate_action = self._more_menu.addAction("重新评测")
        self._evaluate_action.triggered.connect(lambda: self.evaluate_requested.emit())
        self._more_menu.addSeparator()
        self._open_action = self._more_menu.addAction("打开评测文件")
        self._open_action.triggered.connect(lambda: self.open_evaluation_requested.emit())
        self._more_btn.setMenu(self._more_menu)
        actions.addWidget(self._primary_btn)
        actions.addWidget(self._more_btn)
        actions_box.addLayout(actions)
        self._busy_bar = QProgressBar(self._summary_actions)
        self._busy_bar.setObjectName("EvoBusy")
        self._busy_bar.setRange(0, 0)
        self._busy_bar.setTextVisible(False)
        self._busy_bar.hide()
        actions_box.addWidget(self._busy_bar)
        self._summary_grid.addWidget(self._summary_text, 0, 0)
        self._summary_grid.addWidget(
            self._summary_actions, 0, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
        )
        self._summary_grid.setColumnStretch(0, 1)
        self._summary_wide = True
        layout.addWidget(self._summary)

        eval_head = QHBoxLayout()
        eval_head.setSpacing(8)
        eval_head.addWidget(self._section("评测结果"))
        self._eval_meta = QLabel("", self._card)
        self._eval_meta.setObjectName("EvoSectionMeta")
        self._eval_meta.setWordWrap(True)
        eval_head.addStretch(1)
        eval_head.addWidget(self._eval_meta)
        layout.addLayout(eval_head)
        self._metrics = MetricStrip(self._card)
        layout.addWidget(self._metrics)

        self._tabs = EvidenceTabs(self._card)
        self._tabs.setMinimumHeight(280)
        layout.addWidget(self._tabs, 1)

    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("EvoSectionTitle")
        return label

    # ------------------------------------------------------------------ data
    def show_empty(self, title: str = "选择左侧提案", hint: str = "查看评测证据、审批并发布。") -> None:
        self._proposal_id = None
        self._detail = None
        self._primary_btn.hide()
        self._more_btn.hide()
        self._empty.set_content(title, hint, icon="◌")
        self.setCurrentWidget(self._empty)

    def detail(self) -> dict[str, Any] | None:
        return self._detail

    def set_detail(self, detail: dict[str, Any]) -> None:
        self._detail = detail
        proposal = detail.get("proposal") or {}
        proposal_id = str(proposal.get("proposal_id") or detail.get("proposal_id") or "")
        lifecycle_status = str(detail.get("lifecycle_status") or "")
        if proposal_id != self._proposal_id or lifecycle_status != self._lifecycle_status:
            self._tabs.setCurrentIndex(self._tab_index(self._vm.default_tab(detail)))
        self._proposal_id = proposal_id
        self._lifecycle_status = lifecycle_status

        artifact_label = {
            "anchor": "锚点",
            "workflow": "工作流",
            "parser": "解析器",
        }.get(str(proposal.get("artifact_type")), str(proposal.get("artifact_type")))
        self._eyebrow_text = (
            f"{artifact_label} · {proposal.get('artifact_id', '')} · 来源 ScienceDiscovery"
        )
        self._risk_pill.set_state(
            f"风险 {detail.get('effective_risk_level', 'R1')}",
            "warning" if detail.get("effective_risk_level") in {"R2"} else "error" if detail.get("effective_risk_level") == "R3" else "neutral",
        )
        self._risk_pill.setToolTip(
            f"有效风险等级：{detail.get('effective_risk_level', 'R1')}"
        )
        self._headline_text = proposal_title(proposal)
        received = format_timestamp(str(detail.get("received_at") or ""))
        self._id_text = f"提案 ID {proposal_id} · 提交于 {received}"
        self._apply_text_width()

        lifecycle = self._vm.lifecycle_status_view(detail)
        evaluation = self._vm.evaluation_status_view(detail)
        self._set_status_pill(0, lifecycle, "")
        self._set_status_pill(1, evaluation, "")

        view = self._vm.lifecycle_view(detail)
        self._stepper.set_steps(view.steps)
        self._position.setText(view.position_text)
        progress = self._vm.canary_progress(detail)
        self._canary.set_progress(progress)

        summary = self._vm.summary_view(detail)
        self._summary.setProperty("tone", summary.kind)
        self._summary.style().unpolish(self._summary)
        self._summary.style().polish(self._summary)
        self._summary_headline.setText(summary.headline)
        self._summary_reason.setText(summary.reason)
        self._summary_reason.setVisible(bool(summary.reason))
        self._summary_next.setText(summary.next_step)
        self._summary_next.setVisible(bool(summary.next_step))
        self._risk_note.setVisible(bool(summary.risk_note))
        self._risk_note_text.setText(summary.risk_note)

        action = self._vm.primary_action(detail)
        self._action = action
        if action.kind == "none":
            self._primary_btn.hide()
        else:
            self._primary_btn.show()
            self._primary_btn.setText(action.label)
            self._primary_btn.setEnabled(action.enabled and not self._busy)
            self._primary_btn.setObjectName("" if action.kind == "primary" else "Danger")
            self._primary_btn.style().unpolish(self._primary_btn)
            self._primary_btn.style().polish(self._primary_btn)
        flags = self._vm.menu_actions(detail)
        self._reject_action.setEnabled(flags["reject"])
        self._evaluate_action.setEnabled(flags["evaluate"])
        self._open_action.setEnabled(flags["open"])
        self._reject_action.setToolTip("" if flags["reject"] else "当前状态不可拒绝")
        self._evaluate_action.setToolTip("" if flags["evaluate"] else "当前状态或评测进行中，不能重新评测")
        self._open_action.setToolTip("" if flags["open"] else "尚无评测文件")
        self._more_btn.setVisible(any(flags.values()))
        self._more_btn.setEnabled(not self._busy)

        status = str(detail.get("evaluation_status") or "")
        if status == "running":
            self._eval_meta.setText("评测进行中")
            self._metrics.set_empty("评测进行中", "离线评测通常在几十秒内完成，完成后自动更新。", busy=True)
        elif status == "pending":
            self._eval_meta.setText("排队等待评测")
            self._metrics.set_empty("排队等待评测", "评测队列中还有其他任务，请稍候。", busy=True)
        elif status == "failed":
            self._eval_meta.setText("评测执行失败")
            self._metrics.set_empty("评测执行失败", str((detail.get("evaluation") or {}).get("error") or ""))
        elif status == "superseded":
            self._eval_meta.setText("评测已取代")
            self._metrics.set_empty("评测已取代", str((detail.get("evaluation") or {}).get("error") or ""))
        elif not detail.get("evaluation"):
            self._eval_meta.setText("尚未评测")
            self._metrics.set_empty("尚未评测", "通过校验后自动开始离线评测；也可以在「更多」中重新评测。")
        else:
            self._eval_meta.setText(evaluation_meta(detail))
            tiles = self._vm.metric_tiles(detail)
            if tiles:
                self._metrics.set_tiles(tiles)
            else:
                self._metrics.set_empty("暂无评测数据", "本次评测没有返回可展示的指标。")

        self._tabs.set_data(self._vm.evidence_data(detail))
        self.setCurrentWidget(self._scroll)
        self._relayout_summary()
        QTimer.singleShot(0, self._relayout_summary)

    def _set_status_pill(self, index: int, view, prefix: str) -> None:
        widget = self._status_values[index]
        if isinstance(widget, StatusPill):
            widget.set_state(f"{prefix} {view.label}".strip(), view.kind)
            widget.setToolTip(view.tooltip)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_text_width()
        if hasattr(self, "_summary_grid"):
            self._relayout_summary()

    def _apply_text_width(self) -> None:
        if not all(hasattr(self, name) for name in ("_eyebrow", "_headline", "_id_line")):
            return
        narrow = self.width() < 340
        if narrow:
            self._eyebrow.setText(
                QFontMetrics(self._eyebrow.font()).elidedText(
                    self._eyebrow_text, Qt.TextElideMode.ElideRight, max(80, self.width() - 40)
                )
            )
            self._eyebrow.setToolTip(self._eyebrow_text)
        else:
            self._eyebrow.setText(self._eyebrow_text)
            self._eyebrow.setToolTip("")
        self._headline.setText(self._headline_text if not narrow else _break_identifier(self._headline_text))
        self._id_line.setText(self._id_text if not narrow else _break_identifier(self._id_text))

    def _relayout_summary(self) -> None:
        wide = self._summary.width() >= 640
        if wide == self._summary_wide:
            return
        self._summary_grid.removeWidget(self._summary_actions)
        if wide:
            self._summary_grid.addWidget(
                self._summary_actions, 0, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
            )
            self._summary_grid.setColumnStretch(0, 1)
            self._summary_grid.setColumnStretch(1, 0)
        else:
            self._summary_grid.addWidget(self._summary_actions, 1, 0)
            self._summary_grid.setColumnStretch(0, 1)
            self._summary_grid.setColumnStretch(1, 0)
        self._summary_wide = wide

    def _tab_index(self, key: str) -> int:
        names = ("变更", "评测", "校验", "记录")
        return names.index(key) if key in names else 0

    # ------------------------------------------------------------------ busy
    def set_busy(self, busy: bool, text: str = "处理中…") -> None:
        self._busy = busy
        self._busy_bar.setVisible(busy)
        self._more_btn.setEnabled(not busy)
        if busy:
            self._primary_btn.setEnabled(False)
            self._primary_btn.setText(text)
        elif self._action is not None:
            self._primary_btn.setEnabled(self._action.enabled)
            self._primary_btn.setText(self._action.label)


def _break_identifier(text: str) -> str:
    """窄窗口下在标识符分隔符后换行，避免长 ID 被截断。"""

    return text.replace("_", "_\n")
