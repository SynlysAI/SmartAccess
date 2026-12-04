"""数据资产页面：资产列表 + 三个标签（原始 / 解析 / QC）+ 重新解析。

只做展示：所有事实来自 ``DataPageViewModel``，页面不直接改任何文件。
「原始」标签固定提示「只读 · 内容寻址 · 修改即新版本」，让用户理解为什么不能就地改文件。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.viewmodels.data_page_vm import DataPageViewModel
from smartaccess.desktop.widgets.background_worker import BackgroundTask
from smartaccess.desktop.widgets.cards import create_card
from smartaccess.desktop.widgets.collapsible_section import CollapsibleSection
from smartaccess.desktop.widgets.empty_state import EmptyState
from smartaccess.desktop.widgets.spectrum_plot import SpectrumPlot
from smartaccess.desktop.widgets.table_style import NoWheelComboBox, configure_data_table
from smartaccess.desktop.shell.theme import (
    BORDER_STRONG,
    DANGER,
    SUCCESS,
    SURFACE_ALT,
    TEXT_SUBTLE,
    WARNING,
)
from smartaccess.runtime.application.facade import RuntimeFacade

TABLE_HEADERS = ("文件", "仪器", "大小", "QC", "来源", "parser")
PEAK_HEADERS = ("#", "位置", "强度", "突出度")
CHECK_HEADERS = ("检查", "结果", "说明")
ALL_INSTRUMENTS = "全部仪器"
QC_COLORS = {
    "pass": (SUCCESS, "#ECFDF5", "#A7F3D0"),
    "warn": (WARNING, "#FFFBEB", "#FDE68A"),
    "fail": (DANGER, "#FFF1F2", "#FECDD3"),
}

RAW_KEY_FIELDS: tuple[tuple[str, str], ...] = (
    ("sha256", "SHA-256"),
    ("bytes", "大小"),
    ("original_name", "原始文件名"),
    ("instrument_id", "仪器"),
    ("sample_id", "样品"),
    ("acquired_at", "采集时间"),
)
RAW_MORE_FIELDS: tuple[tuple[str, str], ...] = (
    ("format", "格式"),
    ("ingested_at", "入库时间"),
    ("experiment_id", "实验 / 平台任务"),
    ("run_session_id", "运行会话"),
    ("origin_label", "来源"),
    ("data_type_label", "采集分类"),
    ("source_path", "来源路径"),
    ("raw_path", "原始库位置"),
)


class DataPage(QWidget):
    """数据资产浏览、解析与 QC 查看页面。"""

    def __init__(self, facade: RuntimeFacade, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vm = DataPageViewModel(facade, self)
        self._vm.changed.connect(self.refresh)
        self._task: BackgroundTask | None = None
        self._asset_id: str | None = None
        self._detail: dict[str, Any] | None = None
        self._last_output: dict[str, Any] | None = None
        self._rows: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addLayout(self._build_header())

        stats_card, stats_layout = create_card(margins=(14, 12, 14, 12), spacing=10)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(10)
        self._stats = QGridLayout()
        stats_row.addLayout(self._stats, 1)
        self._refresh_btn = QPushButton("刷新")
        self._refresh_btn.setObjectName("TableToolbarButton")
        self._refresh_btn.clicked.connect(self.refresh)
        stats_row.addWidget(self._refresh_btn)
        self._verify_btn = QPushButton("复算校验")
        self._verify_btn.setObjectName("TableToolbarButton")
        self._verify_btn.setToolTip(
            "对每条解析记录从原始字节重算并比对哈希；只读，不修复、不覆盖任何结果"
        )
        self._verify_btn.clicked.connect(self._run_verify)
        stats_row.addWidget(self._verify_btn)
        stats_layout.addLayout(stats_row)
        root.addWidget(stats_card)
        self._verify_status = QLabel("")
        self._verify_status.setObjectName("PageHint")
        self._verify_status.setWordWrap(True)
        self._verify_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self._verify_status)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_list_panel())
        splitter.addWidget(self._build_detail_panel())
        splitter.setStretchFactor(0, 11)
        splitter.setStretchFactor(1, 9)
        splitter.setSizes([760, 620])
        root.addWidget(splitter, 1)
        self.refresh()

    # ------------------------------------------------------------- builders
    def _build_header(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(10)
        title = QLabel("数据资产")
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        hint = QLabel("原始文件只读 · 解析可复现 · QC 可追溯")
        hint.setObjectName("PageHint")
        layout.addWidget(hint)
        layout.addStretch(1)
        self._ingest_btn = QPushButton("入库文件…")
        self._ingest_btn.clicked.connect(self._ingest_file)
        layout.addWidget(self._ingest_btn)
        return layout

    def _build_list_panel(self) -> QWidget:
        card, layout = create_card(margins=(12, 12, 12, 12), spacing=10)
        card.setMinimumWidth(520)
        filters = QHBoxLayout()
        filters.setSpacing(8)
        self._instrument_filter = NoWheelComboBox()
        self._instrument_filter.setMinimumWidth(180)
        self._instrument_filter.currentIndexChanged.connect(self._fill_table)
        filters.addWidget(self._instrument_filter)
        self._search = QLineEdit()
        self._search.setPlaceholderText("搜索文件名 / 仪器 / 样品 / 哈希")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._fill_table)
        filters.addWidget(self._search, 1)
        layout.addLayout(filters)

        self._table = QTableWidget(0, len(TABLE_HEADERS))
        self._table.setHorizontalHeaderLabels(TABLE_HEADERS)
        configure_data_table(self._table, row_height=36, stretch_last=True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        header = self._table.horizontalHeader()
        header.resizeSection(0, 200)
        header.resizeSection(1, 150)
        header.resizeSection(2, 64)
        header.resizeSection(3, 56)
        header.resizeSection(4, 140)
        layout.addWidget(self._table, 1)
        return card

    def _build_detail_panel(self) -> QWidget:
        card, layout = create_card(margins=(14, 12, 14, 12), spacing=8)
        self._detail_stack = QStackedWidget()
        self._detail_empty = EmptyState(
            "选择一个资产查看详情",
            "从左侧列表选择文件，查看原始信息、解析结果与 QC。",
        )
        self._detail_empty.set_action("入库文件…", self._ingest_file)
        self._detail_stack.addWidget(self._detail_empty)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(10)
        self._name_label = QLabel("未选择资产")
        self._name_label.setObjectName("PageTitle")
        head.addWidget(self._name_label, 1)
        self._qc_badge = QLabel("—")
        self._qc_badge.setObjectName("QcBadge")
        head.addWidget(self._qc_badge, 0)
        content_layout.addLayout(head)
        self._meta_label = QLabel("")
        self._meta_label.setObjectName("PageHint")
        self._meta_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._meta_label.setWordWrap(True)
        content_layout.addWidget(self._meta_label)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_raw_tab(), "原始")
        self._tabs.addTab(self._build_parse_tab(), "解析")
        self._tabs.addTab(self._build_qc_tab(), "QC")
        content_layout.addWidget(self._tabs, 1)
        self._detail_content = content
        self._detail_stack.addWidget(content)
        layout.addWidget(self._detail_stack, 1)
        return card

    def _build_raw_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        principle = QLabel("原始文件只读；内容寻址，修改即新版本。")
        principle.setObjectName("PageHint")
        principle.setWordWrap(True)
        layout.addWidget(principle)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(8)
        self._raw_fields: dict[str, QLabel] = {}

        key_grid = QGridLayout()
        key_grid.setHorizontalSpacing(16)
        key_grid.setVerticalSpacing(6)
        key_grid.setColumnStretch(1, 1)
        for row, (key, label) in enumerate(RAW_KEY_FIELDS):
            key_grid.addWidget(QLabel(label), row, 0)
            value = QLabel("—")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setWordWrap(True)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            key_grid.addWidget(value, row, 1)
            self._raw_fields[key] = value
        body_layout.addLayout(key_grid)

        more = QWidget()
        more_grid = QGridLayout(more)
        more_grid.setContentsMargins(0, 0, 0, 0)
        more_grid.setHorizontalSpacing(16)
        more_grid.setVerticalSpacing(6)
        more_grid.setColumnStretch(1, 1)
        for row, (key, label) in enumerate(RAW_MORE_FIELDS):
            more_grid.addWidget(QLabel(label), row, 0)
            value = QLabel("—")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setWordWrap(True)
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            more_grid.addWidget(value, row, 1)
            self._raw_fields[key] = value
        self._more_meta_section = CollapsibleSection("更多元数据", more, expanded=False)
        body_layout.addWidget(self._more_meta_section)
        body_layout.addStretch(1)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._open_source_btn = QPushButton("打开来源文件")
        self._open_source_btn.setObjectName("Secondary")
        self._open_source_btn.clicked.connect(self._open_source)
        actions.addWidget(self._open_source_btn)
        more_btn = QPushButton("更多")
        more_btn.setObjectName("Secondary")
        more_menu = QMenu(more_btn)
        self._open_raw_btn = more_menu.addAction("原始库位置")
        self._open_raw_btn.triggered.connect(self._open_raw_folder)
        self._copy_hash_btn = more_menu.addAction("复制哈希")
        self._copy_hash_btn.triggered.connect(self._copy_hash)
        more_btn.setMenu(more_menu)
        actions.addWidget(more_btn)
        actions.addStretch(1)
        layout.addLayout(actions)
        return page

    def _build_parse_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self._parser_combo = NoWheelComboBox()
        self._parser_combo.setMinimumWidth(260)
        controls.addWidget(self._parser_combo)
        self._parse_btn = QPushButton("解析")
        self._parse_btn.clicked.connect(lambda: self._run_parse(force=False))
        controls.addWidget(self._parse_btn)
        parse_more_btn = QPushButton("更多")
        parse_more_btn.setObjectName("Secondary")
        parse_more_menu = QMenu(parse_more_btn)
        self._reparse_btn = parse_more_menu.addAction("重新解析")
        self._reparse_btn.setToolTip("跳过缓存，从原始字节重算并重新落盘")
        self._reparse_btn.triggered.connect(lambda: self._run_parse(force=True))
        parse_more_btn.setMenu(parse_more_menu)
        controls.addWidget(parse_more_btn)
        self._parse_status = QLabel("")
        self._parse_status.setObjectName("PageHint")
        self._parse_status.setWordWrap(True)
        controls.addWidget(self._parse_status, 1)
        layout.addLayout(controls)

        self._hash_label = QLabel("")
        self._hash_label.setObjectName("PageHint")
        self._hash_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._hash_label.setWordWrap(True)
        layout.addWidget(self._hash_label)

        self._plot = SpectrumPlot()
        layout.addWidget(self._plot, 3)

        summary_card, summary_layout = create_card(object_name="SectionCard", margins=(12, 10, 12, 10), spacing=8)
        self._summary_card = summary_card
        summary_card.setVisible(False)
        self._summary_grid = QGridLayout()
        self._summary_grid.setHorizontalSpacing(18)
        summary_layout.addLayout(self._summary_grid)
        layout.addWidget(summary_card)

        peaks_card, peaks_layout = create_card(object_name="SectionCard", margins=(12, 10, 12, 10), spacing=6)
        peaks_title = QLabel("峰")
        peaks_title.setObjectName("PageHint")
        peaks_layout.addWidget(peaks_title)
        self._peaks_table = QTableWidget(0, len(PEAK_HEADERS))
        self._peaks_table.setHorizontalHeaderLabels(PEAK_HEADERS)
        configure_data_table(self._peaks_table, row_height=30)
        self._peaks_table.setMinimumHeight(100)
        self._peaks_table.setMaximumHeight(170)
        self._peaks_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        peaks_layout.addWidget(self._peaks_table)
        layout.addWidget(peaks_card, 1)

        self._json_view = QPlainTextEdit()
        self._json_view.setReadOnly(True)
        self._json_view.setVisible(False)
        layout.addWidget(self._json_view, 1)

        actions = QHBoxLayout()
        self._open_output_btn = QPushButton("打开解析结果")
        self._open_output_btn.setObjectName("Secondary")
        self._open_output_btn.clicked.connect(self._open_output)
        actions.addWidget(self._open_output_btn)
        actions.addStretch(1)
        layout.addLayout(actions)
        return page

    def _build_qc_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        self._qc_badge_big = QLabel("—")
        self._qc_badge_big.setObjectName("QcBadge")
        head.addWidget(self._qc_badge_big)
        self._qc_summary = QLabel("")
        self._qc_summary.setObjectName("PageHint")
        self._qc_summary.setWordWrap(True)
        head.addWidget(self._qc_summary, 1)
        layout.addLayout(head)
        self._qc_table = QTableWidget(0, len(CHECK_HEADERS))
        self._qc_table.setHorizontalHeaderLabels(CHECK_HEADERS)
        configure_data_table(self._qc_table, row_height=34, stretch_last=True)
        self._qc_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._qc_table.horizontalHeader().resizeSection(0, 140)
        self._qc_table.horizontalHeader().resizeSection(1, 70)
        layout.addWidget(self._qc_table, 1)
        return page

    # ------------------------------------------------------------- lifecycle
    def closeEvent(self, event) -> None:  # noqa: N802
        self._vm.close()
        super().closeEvent(event)

    def on_show(self) -> None:
        self.refresh()

    @property
    def selected_asset_id(self) -> str | None:
        return self._asset_id

    @property
    def rows(self) -> list[dict[str, Any]]:
        return list(self._rows)

    # --------------------------------------------------------------- listing
    def refresh(self) -> None:
        self._populate_filters()
        self._fill_table()
        self._refresh_stats()

    def _populate_filters(self) -> None:
        combo = self._instrument_filter
        current = combo.currentText()
        wanted = current if current else ALL_INSTRUMENTS
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(ALL_INSTRUMENTS)
        for instrument_id in self._vm.instruments():
            combo.addItem(instrument_id)
        index = combo.findText(wanted)
        combo.setCurrentIndex(index if index >= 0 else 0)
        combo.blockSignals(False)

        parsers = self._parser_combo
        selected = parsers.currentData()
        parsers.blockSignals(True)
        parsers.clear()
        for spec in self._vm.parsers():
            parsers.addItem(spec["key"], spec["key"])
        index = parsers.findData(selected)
        if index >= 0:
            parsers.setCurrentIndex(index)
        parsers.blockSignals(False)

    def _current_instrument(self) -> str | None:
        text = self._instrument_filter.currentText()
        return None if not text or text == ALL_INSTRUMENTS else text

    def _fill_table(self) -> None:
        self._rows = self._vm.list_assets(self._current_instrument(), self._search.text())
        table = self._table
        previous = self._asset_id
        table.blockSignals(True)
        table.setRowCount(len(self._rows))
        for row_index, row in enumerate(self._rows):
            values = (
                row["original_name"],
                row["instrument_id"],
                row["size_label"],
                row["qc_label"],
                row["origin"],
                row["parsers"],
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.ItemDataRole.UserRole, row["asset_id"])
                if column == 3:
                    self._color_qc_item(item, row["qc"])
                if column in (0, 1, 4):
                    item.setToolTip(
                        f"{value}\n{row['asset_id']}\nsha256:{row['sha256']}\n采集 {row['acquired_at']}"
                        if column == 0
                        else str(value)
                    )
                table.setItem(row_index, column, item)
        table.blockSignals(False)
        if previous and any(row["asset_id"] == previous for row in self._rows):
            self.select_asset(previous)
        elif self._rows:
            table.selectRow(0)
        else:
            self._show_detail(None)

    def _refresh_stats(self) -> None:
        counts = self._vm.summary()
        stats = (
            ("资产", counts["assets"], None),
            ("已解析", counts["parsed"], None),
            ("QC 通过", counts["pass"], SUCCESS),
            ("警告", counts["warn"], WARNING),
            ("失败", counts["fail"], DANGER),
        )
        while self._stats.count():
            item = self._stats.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for index, (label, value, color) in enumerate(stats):
            name = QLabel(label)
            name.setObjectName("PageHint")
            count = QLabel(str(value))
            count.setObjectName("PageTitle")
            if color:
                count.setStyleSheet(f"color: {color};")
            self._stats.addWidget(name, 0, index * 2)
            self._stats.addWidget(count, 0, index * 2 + 1)
            self._stats.setColumnStretch(index * 2 + 1, 1)

    @staticmethod
    def _color_qc_item(item: QTableWidgetItem, qc: str | None) -> None:
        if qc in QC_COLORS:
            item.setForeground(QColor(QC_COLORS[qc][0]))
        else:
            item.setForeground(QColor(TEXT_SUBTLE))

    def _on_selection_changed(self) -> None:
        items = self._table.selectedItems()
        if not items:
            return
        asset_id = items[0].data(Qt.ItemDataRole.UserRole)
        if asset_id and asset_id != self._asset_id:
            self.select_asset(str(asset_id))

    # --------------------------------------------------------------- detail
    def select_asset(self, asset_id: str | None) -> None:
        """选中一个资产：表格行与详情面板保持一致。"""

        self._asset_id = asset_id
        if asset_id:
            for row in range(self._table.rowCount()):
                item = self._table.item(row, 0)
                if item is not None and item.data(Qt.ItemDataRole.UserRole) == asset_id:
                    self._table.blockSignals(True)
                    self._table.selectRow(row)
                    self._table.scrollToItem(item)
                    self._table.blockSignals(False)
                    break
        self._show_detail(self._vm.detail(asset_id) if asset_id else None)

    def _show_detail(self, detail: dict[str, Any] | None) -> None:
        self._detail = detail
        self._last_output = None
        if detail is None:
            self._detail_stack.setCurrentWidget(self._detail_empty)
            return
        self._detail_stack.setCurrentWidget(self._detail_content)

        raw = detail["raw"]
        self._name_label.setText(raw["original_name"])
        self._meta_label.setText(f"{detail['asset_id']}  ·  sha256:{raw['sha256'][:16]}…  ·  {detail['origin_label']}")
        self._set_badge(self._qc_badge, detail.get("qc"))
        source = detail.get("source") or {}
        values = {
            "sha256": raw["sha256"],
            "bytes": detail["size_label"],
            "original_name": raw["original_name"],
            "format": detail["format"],
            "acquired_at": detail["acquired_at"],
            "ingested_at": detail["ingested_at"],
            "instrument_id": detail["instrument_id"],
            "sample_id": detail.get("sample_id") or "—",
            "experiment_id": detail.get("experiment_id") or "—",
            "run_session_id": detail.get("run_session_id") or "—",
            "origin_label": detail["origin_label"],
            "data_type_label": detail.get("data_type_label") or "—",
            "source_path": source.get("path") or "—",
            "raw_path": self._vm.workspace_dir.joinpath(*raw["path"].split("/")).as_posix(),
        }
        for key, label in self._raw_fields.items():
            value = str(values.get(key, "—"))
            label.setText(value.replace("/", "/\u200b") if key in {"source_path", "raw_path"} else value)
            label.setToolTip(value)
        self._open_source_btn.setEnabled(bool(source.get("path")) and Path(source["path"]).is_file())
        self._open_raw_btn.setEnabled(True)
        self._copy_hash_btn.setEnabled(True)
        self._open_output_btn.setEnabled(False)

        derived = (detail.get("derived") or [])[-1] if detail.get("derived") else None
        self._show_derived(derived)

    def _show_derived(self, derived: dict[str, Any] | None) -> None:
        self._plot.set_spectrum(None)
        self._peaks_table.setRowCount(0)
        self._json_view.clear()
        self._json_view.setVisible(False)
        self._fill_summary({})
        self._qc_table.setRowCount(0)
        self._qc_summary.setText("")
        if derived is None:
            self._hash_label.setText("尚未解析")
            self._parse_status.setText("")
            self._set_badge(self._qc_badge_big, None)
            return
        index = self._parser_combo.findData(derived["parser"])
        if index >= 0:
            self._parser_combo.setCurrentIndex(index)
        self._hash_label.setText(
            f"{derived['parser']}  ·  config {derived['config_hash'][:19]}…  ·  output {derived['output_hash'][:19]}…  ·  {derived['parsed_at']}"
        )
        self._set_badge(self._qc_badge_big, derived["qc"]["status"])
        qc_document = self._vm.load_qc(derived.get("output_path"))
        self._fill_qc(derived["qc"], qc_document)
        output = self._vm.load_output(derived.get("output_path"))
        self._last_output = output
        self._open_output_btn.setEnabled(output is not None)
        self._render_output(output)

    def _render_output(self, output: dict[str, Any] | None) -> None:
        self._fill_summary({})
        self._plot.set_spectrum(output)
        self._peaks_table.setRowCount(0)
        self._json_view.clear()
        self._json_view.setVisible(False)
        if output is None:
            self._parse_status.setText("解析结果文件缺失，请重新解析")
            return
        self._parse_status.setText("")
        self._fill_summary(_output_summary(output))
        if output.get("kind") == "spectrum":
            peaks = output.get("peaks") or []
            self._peaks_table.setRowCount(len(peaks))
            x_unit = _unit(output.get("x"))
            y_unit = _unit(output.get("y"))
            for row, peak in enumerate(peaks):
                values = (
                    str(row + 1),
                    f"{_number(peak.get('x'))}{x_unit}",
                    f"{_number(peak.get('y'))}{y_unit}",
                    f"{_number(peak.get('prominence'))}{y_unit}",
                )
                for column, value in enumerate(values):
                    self._peaks_table.setItem(row, column, QTableWidgetItem(str(value)))
        else:
            self._json_view.setVisible(True)
            self._json_view.setPlainText(json.dumps(output, ensure_ascii=False, indent=2))

    def _fill_summary(self, summary: dict[str, str]) -> None:
        self._summary_card.setVisible(bool(summary))
        while self._summary_grid.count():
            item = self._summary_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        column = 0
        for label, value in summary.items():
            name = QLabel(label)
            name.setObjectName("PageHint")
            text = QLabel(value)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._summary_grid.addWidget(name, 0, column)
            self._summary_grid.addWidget(text, 0, column + 1)
            column += 2
        self._summary_grid.setColumnStretch(max(column - 1, 0), 1)

    def _fill_qc(self, summary: dict[str, Any], document: dict[str, Any] | None) -> None:
        warnings = list(summary.get("warnings") or [])
        failures = list(summary.get("failures") or [])
        parts = []
        if failures:
            parts.append(f"{len(failures)} 项失败")
        if warnings:
            parts.append(f"{len(warnings)} 项警告")
        self._qc_summary.setText("；".join(parts) if parts else "全部检查通过")
        checks = (document or {}).get("checks") or []
        self._qc_table.setRowCount(len(checks))
        for row, check in enumerate(checks):
            values = (str(check.get("id")), _check_label(check.get("status")), str(check.get("message")))
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 1:
                    self._color_qc_item(item, check.get("status"))
                self._qc_table.setItem(row, column, item)

    @staticmethod
    def _set_badge(label: QLabel, status: str | None) -> None:
        if status in QC_COLORS:
            foreground, background, border = QC_COLORS[status]
            label.setText({"pass": "通过", "warn": "警告", "fail": "失败"}[status])
            label.setStyleSheet(
                f"color: {foreground}; background: {background}; border: 1px solid {border};"
                "border-radius: 9px; padding: 2px 10px; font-weight: 600;"
            )
        else:
            label.setText("未解析" if status is None else str(status))
            label.setStyleSheet(
                f"color: {TEXT_SUBTLE}; background: {SURFACE_ALT}; border: 1px solid {BORDER_STRONG};"
                "border-radius: 9px; padding: 2px 10px; font-weight: 600;"
            )

    # -------------------------------------------------------------- actions
    def _run_parse(self, *, force: bool) -> None:
        if self._asset_id is None:
            return
        if self._task is not None and self._task.isRunning():
            return
        previous = self._current_output_hash()
        parser_key = self._parser_combo.currentData()
        parser_id, _, version = str(parser_key or "").partition("@")
        asset_id = self._asset_id
        self._parse_status.setText("正在从原始字节重算…" if force else "正在解析…")
        for button in (self._parse_btn, self._reparse_btn):
            button.setEnabled(False)
        self._task = BackgroundTask(
            lambda: self._vm.parse(
                asset_id, parser_id=parser_id or None, version=version or None, force=force
            ),
            self,
        )
        self._task.done.connect(lambda payload: self._on_parse_done(payload, previous, force))
        self._task.error.connect(self._on_parse_error)
        self._task.start()

    # --------------------------------------------------------------- 复算校验
    def _run_verify(self) -> None:
        """后台全量复算校验（只读）。"""

        if self._task is not None and self._task.isRunning():
            return
        self._verify_btn.setEnabled(False)
        self._verify_status.setText("正在从原始字节逐条重算并比对哈希（只读）…")
        self._task = BackgroundTask(self._vm.verify_all, self)
        self._task.done.connect(self._on_verify_done)
        self._task.error.connect(self._on_verify_failed)
        self._task.start()

    def _on_verify_done(self, report: dict[str, Any]) -> None:
        self._verify_btn.setEnabled(True)
        self._verify_status.setStyleSheet("")
        ok = bool(report.get("ok"))
        self._verify_status.setText(
            f"复算校验：资产 {report.get('assets', 0)} · 解析记录 {report.get('checked', 0)} · "
            f"可复现 {report.get('matched', 0)} · 不一致 {report.get('mismatched', 0)} · "
            f"解析异常 {report.get('errors', 0)} · 原始对象损坏 {len(report.get('raw_broken') or [])} · "
            + ("全部可复现" if ok else "存在问题，查看明细")
            + " · 只读，未修改任何文件"
        )
        if ok:
            self._verify_status.setStyleSheet(f"color: {SUCCESS};")
        else:
            self._verify_status.setStyleSheet(f"color: {DANGER};")
            self._show_verify_details(report)

    def _on_verify_failed(self, message: str) -> None:
        self._verify_btn.setEnabled(True)
        self._verify_status.setStyleSheet(f"color: {DANGER};")
        self._verify_status.setText(f"复算校验失败：{message}")

    def _show_verify_details(self, report: dict[str, Any]) -> None:
        """只读列出不一致 / 异常 / 原始对象损坏的明细。"""

        problems = list(report.get("problems") or [])
        dialog = QDialog(self)
        dialog.setWindowTitle("复算校验明细（只读）")
        dialog.resize(820, 420)
        layout = QVBoxLayout(dialog)
        hint = QLabel("不一致 / 解析异常 / 原始对象损坏的记录；本次校验未修改任何文件。")
        hint.setObjectName("PageHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        headers = ("资产", "parser", "状态", "说明")
        table = QTableWidget(len(problems), len(headers))
        table.setHorizontalHeaderLabels(headers)
        configure_data_table(table, row_height=30, stretch_last=True)
        for row, item in enumerate(problems):
            values = (
                str(item.get("asset_id")),
                str(item.get("parser")),
                str(item.get("status")),
                str(item.get("detail") or ""),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 2:
                    self._color_qc_item(cell, "fail")
                table.setItem(row, column, cell)
        layout.addWidget(table, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("关闭")
        close.setObjectName("Secondary")
        close.clicked.connect(dialog.accept)
        row.addWidget(close)
        layout.addLayout(row)
        dialog.exec()

    def _current_output_hash(self) -> str | None:
        derived = (self._detail or {}).get("derived") or []
        return derived[-1]["output_hash"] if derived else None

    def _on_parse_done(self, payload: dict[str, Any], previous: str | None, force: bool) -> None:
        for button in (self._parse_btn, self._reparse_btn):
            button.setEnabled(True)
        self.refresh()
        current = payload.get("output_hash")
        if force and previous and previous != current:
            self._parse_status.setText(f"已重建：结果与之前不同（{previous[:19]}… → {current[:19]}…）")
        elif force:
            self._parse_status.setText("已重建：结果可复现（output_hash 一致）")
        elif payload.get("created") is False:
            self._parse_status.setText("命中缓存：同一 (raw, parser, config) 的结果直接复用")
        else:
            self._parse_status.setText("解析完成")

    def _on_parse_error(self, message: str) -> None:
        for button in (self._parse_btn, self._reparse_btn):
            button.setEnabled(True)
        self._parse_status.setText(message)
        QMessageBox.warning(self, "解析失败", message)

    def _ingest_file(self) -> None:
        path_text, _ = QFileDialog.getOpenFileName(self, "选择要入库的数据文件", "", "所有文件 (*);;CSV (*.csv);;TXT (*.txt)")
        if not path_text:
            return
        instruments = self._vm.instruments()
        if not instruments:
            QMessageBox.warning(self, "无法入库", "没有可选仪器：请先在「设备接入与校准」保存设备，或手动输入仪器 ID。")
            return
        instrument_id, ok = QInputDialog.getItem(self, "选择仪器", "产出该文件的仪器：", instruments, 0, True)
        if not ok or not instrument_id.strip():
            return
        try:
            detail = self._vm.ingest_file(Path(path_text), instrument_id.strip())
        except ValueError as exc:
            QMessageBox.warning(self, "入库失败", str(exc))
            return
        self.refresh()
        self.select_asset(detail["asset_id"])

    def _open_source(self) -> None:
        source = (self._detail or {}).get("source") or {}
        self._open_path(source.get("path"))

    def _open_raw_folder(self) -> None:
        raw = (self._detail or {}).get("raw") or {}
        path = self._vm.workspace_dir.joinpath(*raw.get("path", "").split("/"))
        self._open_path(path.parent if path.name else path)

    def _open_output(self) -> None:
        derived = (self._detail or {}).get("derived") or []
        if derived:
            self._open_path(self._vm.output_path(derived[-1].get("output_path")))

    @staticmethod
    def _open_path(path: Path | str | None) -> None:
        if path is None or not path:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _copy_hash(self) -> None:
        raw = (self._detail or {}).get("raw") or {}
        if raw.get("sha256"):
            from PyQt6.QtWidgets import QApplication

            QApplication.clipboard().setText(raw["sha256"])


def _unit(axis: dict[str, Any] | None) -> str:
    unit = str((axis or {}).get("unit") or "").strip()
    return f" {unit}" if unit else ""


def _check_label(status: str | None) -> str:
    return {"pass": "通过", "warn": "警告", "fail": "失败"}.get(status or "", str(status))


def _output_summary(output: dict[str, Any]) -> dict[str, str]:
    if output.get("kind") != "spectrum":
        return {"类型": str(output.get("kind") or "—"), "schema": str(output.get("schema_ref") or "—")}
    x = output.get("x") or {}
    y = output.get("y") or {}
    return {
        "点数": str(output.get("n_points", "—")),
        "X 范围": f"{_number(x.get('min'))} – {_number(x.get('max'))}{_unit(x)}",
        "Y 范围": f"{_number(y.get('min'))} – {_number(y.get('max'))}{_unit(y)}",
        "Y 均值": f"{_number(y.get('mean'))}{_unit(y)}",
        "峰数": str(len(output.get("peaks") or [])),
    }


def _number(value: Any) -> str:
    """把浮点写成适合表格的短格式，不丢有效位数。"""

    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    magnitude = abs(number)
    if magnitude >= 1000:
        return f"{number:,.1f}".rstrip("0").rstrip(".")
    if magnitude >= 100:
        return f"{number:.2f}".rstrip("0").rstrip(".")
    if magnitude >= 1:
        return f"{number:.3f}".rstrip("0").rstrip(".")
    return f"{number:.3g}"
