"""左侧提案列表：业务标题优先、双维度状态、筛选与空状态。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFontMetrics
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.viewmodels.evolution_vm import FILTER_OPTIONS, ProposalRow
from smartaccess.desktop.widgets.empty_state import EmptyState
from smartaccess.desktop.widgets.status_pill import StatusPill


class ProposalListItem(QFrame):
    """单条提案的富信息展示。"""

    def __init__(self, row: ProposalRow, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EvoProposalItem")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._row = row
        self._title_text = row.title
        self._meta_text = f"{row.artifact_label} · {row.artifact_id}"
        self._id_text = row.proposal_id

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(9)
        self._accent = QFrame(self)
        self._accent.setObjectName("EvoAccent")
        self._accent.setFixedWidth(3)
        self._accent.setProperty("selected", "false")
        layout.addWidget(self._accent)

        content = QVBoxLayout()
        content.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        self._title = QLabel(self)
        self._title.setObjectName("EvoProposalTitle")
        self._title.setToolTip(f"{row.title}\n{row.proposal_id}")
        top.addWidget(self._title, 1)
        content.addLayout(top)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        self._meta = QLabel(self)
        self._meta.setObjectName("EvoProposalMeta")
        self._meta.setToolTip(self._meta_text)
        meta_row.addWidget(self._meta, 1)
        self._lifecycle_pill = StatusPill("", self, clickable=False, compact=True)
        self._lifecycle_pill.set_state(f"阶段 {row.lifecycle.label}", row.lifecycle.kind)
        self._lifecycle_pill.setToolTip(row.lifecycle.tooltip)
        meta_row.addWidget(self._lifecycle_pill, 0)
        content.addLayout(meta_row)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self._evaluation_pill = StatusPill("", self, clickable=False, compact=True)
        evaluation_text = row.evaluation.label
        if not evaluation_text.startswith("评测") and evaluation_text != "未评测":
            evaluation_text = f"评测 {evaluation_text}"
        self._evaluation_pill.set_state(evaluation_text, row.evaluation.kind)
        self._evaluation_pill.setToolTip(row.evaluation.tooltip)
        bottom.addWidget(self._evaluation_pill, 0)
        bottom.addStretch(1)
        self._time = QLabel(row.received_text, self)
        self._time.setObjectName("EvoProposalTime")
        bottom.addWidget(self._time, 0)
        content.addLayout(bottom)

        self._id = QLabel(self)
        self._id.setObjectName("EvoProposalId")
        self._id.setToolTip(row.proposal_id)
        content.addWidget(self._id)
        layout.addLayout(content, 1)
        self.set_selected(False)
        self.setFixedHeight(94)
        self._apply_elide()
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def row(self) -> ProposalRow:
        return self._row

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", "true" if selected else "false")
        self._accent.setProperty("selected", "true" if selected else "false")
        for widget in (self, self._accent):
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self) -> None:
        width = max(80, self.width() - 38)
        metrics = QFontMetrics(self._title.font())
        self._title.setText(metrics.elidedText(self._title_text, Qt.TextElideMode.ElideRight, width))
        meta_width = max(80, width - 82)
        meta_metrics = QFontMetrics(self._meta.font())
        self._meta.setText(meta_metrics.elidedText(self._meta_text, Qt.TextElideMode.ElideRight, meta_width))
        id_metrics = QFontMetrics(self._id.font())
        self._id.setText(id_metrics.elidedText(self._id_text, Qt.TextElideMode.ElideRight, width))


class ProposalListPanel(QFrame):
    """提案列表面板：标题、数量、筛选、列表与空状态。"""

    proposal_selected = pyqtSignal(str)
    filter_changed = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumWidth(260)
        self.setMaximumWidth(340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("改进提案")
        title.setObjectName("EvoSectionTitle")
        head.addWidget(title)
        self._count = QLabel("")
        self._count.setObjectName("EvoSectionMeta")
        head.addWidget(self._count)
        head.addStretch(1)
        layout.addLayout(head)

        self._filter = QComboBox(self)
        self._filter.setObjectName("EvoFilter")
        self._filter.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for key, label in FILTER_OPTIONS:
            self._filter.addItem(label, key)
        self._filter.currentIndexChanged.connect(self._on_filter)
        layout.addWidget(self._filter)

        self._stack = QStackedWidget(self)
        self._list = QListWidget(self)
        self._list.setObjectName("EvoProposalList")
        self._list.setUniformItemSizes(True)
        self._list.setSpacing(4)
        self._list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.currentItemChanged.connect(self._on_current_item)
        self._stack.addWidget(self._list)

        empty_page = QWidget(self)
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.setSpacing(6)
        empty_layout.addStretch(1)
        self._empty = EmptyState("", "", empty_page)
        empty_layout.addWidget(self._empty, 0)
        self._clear_filter = QPushButton("清除筛选")
        self._clear_filter.setObjectName("Secondary")
        self._clear_filter.clicked.connect(self.clear_filter)
        self._clear_filter.hide()
        wrap = QHBoxLayout()
        wrap.addStretch(1)
        wrap.addWidget(self._clear_filter)
        wrap.addStretch(1)
        empty_layout.addLayout(wrap)
        empty_layout.addStretch(1)
        self._stack.addWidget(empty_page)
        layout.addWidget(self._stack, 1)

        self._footer = QLabel("")
        self._footer.setObjectName("EvoMicro")
        layout.addWidget(self._footer)

        self._rows: list[ProposalRow] = []
        self._selected_id: str | None = None
        self._total: int | None = None

    def set_rows(self, rows: list[ProposalRow], selected_id: str | None, *, total: int | None = None) -> None:
        scroll = self._list.verticalScrollBar().value()
        self._rows = list(rows)
        self._total = total
        self._selected_id = selected_id
        self._list.setUpdatesEnabled(False)
        self._list.blockSignals(True)
        self._list.clear()
        widgets: dict[str, ProposalListItem] = {}
        for row in rows:
            item = QListWidgetItem(self._list)
            item.setData(Qt.ItemDataRole.UserRole, row.proposal_id)
            item.setSizeHint(self.sizeHintForItem())
            self._list.addItem(item)
            widget = ProposalListItem(row, self._list)
            self._list.setItemWidget(item, widget)
            widgets[row.proposal_id] = widget
        self._widgets = widgets
        target = selected_id if selected_id in widgets else (rows[0].proposal_id if rows else None)
        if target is not None:
            for index in range(self._list.count()):
                if self._list.item(index).data(Qt.ItemDataRole.UserRole) == target:
                    self._list.setCurrentItem(self._list.item(index))
                    break
        self._list.blockSignals(False)
        self._list.setUpdatesEnabled(True)
        self._sync_selection()
        self._list.verticalScrollBar().setValue(scroll)

        filtered = self._filter.currentData() != "all"
        self._count.setText(
            f"{len(rows)} 条" if not filtered or total is None else f"{len(rows)} / {total} 条"
        )
        if rows:
            self._stack.setCurrentIndex(0)
            self._footer.setText("按提交时间倒序")
            self._clear_filter.hide()
        else:
            self._stack.setCurrentIndex(1)
            self._footer.setText("")
            if filtered:
                self._empty.set_content(
                    "没有符合筛选条件的提案",
                    "换一个筛选条件，或清除筛选查看全部提案。",
                    icon="◌",
                )
                self._clear_filter.show()
            else:
                self._empty.set_content(
                    "还没有改进提案",
                    "ScienceDiscovery 会基于本站积累的评测用例与失败归因提交改进提案；"
                    "这里负责校验、评测、审批、灰度与回滚。",
                    icon="◌",
                )
                self._clear_filter.hide()

        current = self.current_proposal_id()
        if current is not None:
            self.proposal_selected.emit(current)

    @staticmethod
    def sizeHintForItem() -> tuple[int, int]:
        # QListWidgetItem.setSizeHint 需要 QSize；这里返回尺寸以避免循环导入。
        from PyQt6.QtCore import QSize

        return QSize(0, 94)

    def set_filter(self, key: str) -> None:
        index = self._filter.findData(key)
        if index >= 0 and index != self._filter.currentIndex():
            self._filter.setCurrentIndex(index)

    def clear_filter(self) -> None:
        self.set_filter("all")

    def current_filter(self) -> str:
        return str(self._filter.currentData() or "all")

    def current_proposal_id(self) -> str | None:
        item = self._list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else None

    def count(self) -> int:
        return self._list.count()

    def select_proposal(self, proposal_id: str) -> None:
        """按 proposal_id 选中列表项；不存在时不做任何事。"""

        for index in range(self._list.count()):
            item = self._list.item(index)
            if str(item.data(Qt.ItemDataRole.UserRole)) == proposal_id:
                self._list.setCurrentItem(item)
                return

    def _on_filter(self, index: int) -> None:
        self.filter_changed.emit(str(self._filter.itemData(index) or "all"))

    def _on_current_item(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        self._selected_id = str(current.data(Qt.ItemDataRole.UserRole))
        self._sync_selection()
        self.proposal_selected.emit(self._selected_id)

    def _sync_selection(self) -> None:
        selected = self.current_proposal_id()
        for proposal_id, widget in getattr(self, "_widgets", {}).items():
            widget.set_selected(proposal_id == selected)
