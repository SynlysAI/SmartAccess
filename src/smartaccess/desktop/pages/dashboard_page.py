"""运行概览页面。"""

from __future__ import annotations

from datetime import datetime

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.widgets.cards import create_card
from smartaccess.desktop.widgets.background_worker import BackgroundTask
from smartaccess.desktop.widgets.table_style import configure_data_table
from smartaccess.desktop.viewmodels.dashboard_vm import EVAL_HINT, DashboardViewModel
from smartaccess.desktop.shell.theme import DANGER, SUCCESS, WARNING
from smartaccess.runtime.application.facade import RuntimeFacade

EVAL_HEADERS = ("场景", "结果", "耗时", "失败项 / 错误")


class DashboardPage(QWidget):
    """设备、模板、运行和异常的概览页面。"""

    def __init__(self, facade: RuntimeFacade, parent: QWidget | None = None) -> None:
        """初始化概览页面。"""

        super().__init__(parent)
        self._vm = DashboardViewModel(facade, self)
        self._vm.changed.connect(self._refresh)
        self._eval_task: BackgroundTask | None = None
        self._last_eval: list | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        title = QLabel("运行概览")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        stats_card, stats_layout = create_card(margins=(14, 14, 14, 14), spacing=10)
        self._stats = QGridLayout()
        stats_layout.addLayout(self._stats)
        root.addWidget(stats_card)

        refresh_btn = QPushButton("刷新")
        refresh_btn.setObjectName("Secondary")
        refresh_btn.clicked.connect(self._refresh)
        root.addWidget(refresh_btn)

        root.addWidget(self._build_eval_card())

        runs_card, runs_layout = create_card(margins=(0, 0, 0, 0), spacing=0)
        self._runs = QTableWidget(0, 3)
        self._runs.setHorizontalHeaderLabels(("会话", "工作流", "状态"))
        configure_data_table(self._runs, row_height=38, stretch_last=True)
        runs_layout.addWidget(self._runs)
        root.addWidget(runs_card, 1)

        incidents_card, incidents_layout = create_card(margins=(0, 0, 0, 0), spacing=0)
        self._incidents = QTableWidget(0, 4)
        self._incidents.setHorizontalHeaderLabels(("异常", "会话", "类型", "详情"))
        configure_data_table(self._incidents, row_height=38, stretch_last=True)
        incidents_layout.addWidget(self._incidents)
        root.addWidget(incidents_card, 1)
        self._refresh()

    def closeEvent(self, event) -> None:  # noqa: N802
        """页面关闭时释放订阅。"""

        self._vm.close()
        super().closeEvent(event)

    def on_show(self) -> None:
        """页面显示时刷新概览。"""

        self._refresh()
        self._refresh_baseline_summary()

    def _build_eval_card(self) -> QWidget:
        """离线评测卡：一个主操作，基线与明细降为次级入口。"""

        card, layout = create_card(margins=(14, 12, 14, 12), spacing=6)
        head = QHBoxLayout()
        cases = self._vm.case_count()
        self._eval_title = QLabel(
            f"离线评测 · {cases} 个场景" if cases else "离线评测 · 未找到场景"
        )
        self._eval_title.setObjectName("PageHint")
        font = self._eval_title.font()
        font.setBold(True)
        self._eval_title.setFont(font)
        head.addWidget(self._eval_title)
        head.addStretch(1)
        self._eval_run_btn = QPushButton("运行评测")
        self._eval_run_btn.setEnabled(cases > 0)
        self._eval_run_btn.clicked.connect(self._run_eval_all)
        head.addWidget(self._eval_run_btn)
        more_btn = QPushButton("更多")
        more_btn.setObjectName("Secondary")
        more_menu = QMenu(more_btn)
        self._eval_baseline_btn = more_menu.addAction("采集基线（5 次）")
        self._eval_baseline_btn.setEnabled(cases > 0)
        self._eval_baseline_btn.setToolTip(
            "每个场景重复运行 5 次，按 case 所属配置的设备分组写入 workspace/rsi/baseline"
        )
        self._eval_baseline_btn.triggered.connect(self._collect_baseline)
        more_btn.setMenu(more_menu)
        head.addWidget(more_btn)
        layout.addLayout(head)
        self._eval_hint = QLabel(
            EVAL_HINT if cases else "未找到离线评测场景：需要仓库内的 ai/harness/evals/cases/*.yaml（打包环境可能未携带）。"
        )
        self._eval_hint.setObjectName("PageHint")
        self._eval_hint.setWordWrap(True)
        layout.addWidget(self._eval_hint)
        summary_row = QHBoxLayout()
        self._eval_summary = QLabel("最近一次：尚未运行" if cases else "无法运行：未找到离线评测场景")
        self._eval_summary.setWordWrap(True)
        summary_row.addWidget(self._eval_summary, 1)
        self._baseline_summary = QLabel("")
        self._baseline_summary.setObjectName("PageHint")
        summary_row.addWidget(self._baseline_summary)
        self._eval_details_btn = QPushButton("查看明细")
        self._eval_details_btn.setObjectName("TableToolbarButton")
        self._eval_details_btn.setEnabled(False)
        self._eval_details_btn.clicked.connect(self._show_eval_details)
        summary_row.addWidget(self._eval_details_btn)
        layout.addLayout(summary_row)
        self._refresh_baseline_summary()
        return card

    def _set_eval_busy(self, busy: bool, text: str) -> None:
        for button in (self._eval_run_btn, self._eval_baseline_btn):
            button.setEnabled(not busy)
        if busy:
            self._eval_summary.setText(text)

    def _run_eval_all(self) -> None:
        """后台运行全部 case 各一次，结果来自 Runner 的真实返回。"""

        if self._eval_task is not None and self._eval_task.isRunning():
            return
        self._set_eval_busy(True, "正在运行离线评测…")
        self._eval_task = BackgroundTask(self._vm.run_eval_all, self)
        self._eval_task.done.connect(self._on_eval_done)
        self._eval_task.error.connect(self._on_eval_failed)
        self._eval_task.start()

    def _collect_baseline(self) -> None:
        """后台采集基线：每个场景重复 5 次。"""

        if self._eval_task is not None and self._eval_task.isRunning():
            return
        self._set_eval_busy(True, "正在采集离线评测基线（每场景 5 次）…")
        self._eval_task = BackgroundTask(lambda: self._vm.collect_baseline(5), self)
        self._eval_task.done.connect(self._on_baseline_done)
        self._eval_task.error.connect(self._on_eval_failed)
        self._eval_task.start()

    def _on_eval_done(self, results: list) -> None:
        self._last_eval = list(results)
        self._set_eval_busy(False, "")
        if not results:
            self._eval_summary.setText("没有可运行的离线评测场景")
            self._eval_summary.setStyleSheet(f"color: {DANGER};")
            self._eval_details_btn.setEnabled(False)
            return
        passed = sum(1 for item in results if item.passed)
        total = sum(item.duration_seconds for item in results)
        stamp = datetime.now().strftime("%H:%M:%S")
        self._eval_summary.setText(
            f"最近一次（{stamp}）：{passed} 通过 / {len(results) - passed} 失败 · 共 {total:.1f} s"
            + (" · 全部通过" if passed == len(results) else " · 有失败，查看明细")
        )
        self._eval_summary.setStyleSheet(f"color: {SUCCESS if passed == len(results) else DANGER};")
        self._eval_details_btn.setEnabled(True)
        if passed != len(results):
            self._show_eval_details()

    def _on_baseline_done(self, collection) -> None:
        self._set_eval_busy(False, "")
        self._refresh_baseline_summary()
        self._eval_summary.setText(
            f"基线采集完成：{len(collection.reports)} 组 · "
            + ("稳定" if collection.stable else "不稳定（有场景未达 100% 通过或指标漂移）")
        )
        self._eval_summary.setStyleSheet(f"color: {SUCCESS if collection.stable else WARNING};")

    def _on_eval_failed(self, message: str) -> None:
        self._set_eval_busy(False, "")
        self._eval_summary.setText(f"离线评测失败：{message}")
        self._eval_summary.setStyleSheet(f"color: {DANGER};")

    def _refresh_baseline_summary(self) -> None:
        baselines = self._vm.baselines()
        if not baselines:
            self._baseline_summary.setText("基线：尚无")
            self._baseline_summary.setToolTip("尚无离线评测基线")
            return
        lines = ["离线评测基线（按 case 所属配置分组，不代表真实设备已连接运行）："]
        lines.extend("· " + self._vm.format_baseline(item) for item in baselines)
        self._baseline_summary.setText(f"基线：{len(baselines)} 组")
        self._baseline_summary.setToolTip("\n".join(lines))

    def _show_eval_details(self) -> None:
        """以只读表格展示最近一次运行的全部场景与失败项。"""

        results = self._last_eval or []
        dialog = QDialog(self)
        dialog.setWindowTitle("离线评测明细")
        dialog.resize(760, 460)
        layout = QVBoxLayout(dialog)
        hint = QLabel(EVAL_HINT)
        hint.setObjectName("PageHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        table = QTableWidget(len(results), len(EVAL_HEADERS))
        table.setHorizontalHeaderLabels(EVAL_HEADERS)
        configure_data_table(table, row_height=30, stretch_last=True)
        for row, item in enumerate(results):
            failed = "; ".join(item.failed_checks) or (item.error or "")
            values = (
                f"{item.scenario_id}  {item.title}",
                "通过" if item.passed else "失败",
                f"{item.duration_seconds:.2f} s",
                failed,
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(str(value))
                if column == 1:
                    cell.setForeground(QColor(SUCCESS if item.passed else DANGER))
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

    def _refresh(self) -> None:
        """刷新概览数据。"""

        projection = self._vm.dashboard()
        stats = {
            "设备": len(projection.devices),
            "工作流": projection.workflow_count,
            "模板": projection.template_count,
            "本地模板": projection.local_template_count,
            "云端模板": projection.cloud_template_count,
            "模板错误": projection.template_sync_failed,
            "补传待处理": projection.outbox_pending,
            "补传失败": projection.outbox_failed,
        }
        self._refresh_stats(stats)
        self._fill_table(
            self._runs,
            projection.recent_runs,
            ("session_id", "workflow_id", "status"),
        )
        self._fill_table(
            self._incidents,
            projection.incidents,
            ("incident_id", "session_id", "type", "detail"),
        )

    def _refresh_stats(self, stats: dict[str, int]) -> None:
        """刷新统计标签。"""

        while self._stats.count():
            item = self._stats.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        for index, (label, value) in enumerate(stats.items()):
            name = QLabel(label)
            name.setObjectName("PageHint")
            count = QLabel(str(value))
            count.setObjectName("PageTitle")
            row = index // 4
            column = (index % 4) * 2
            self._stats.addWidget(name, row, column)
            self._stats.addWidget(count, row, column + 1)

    @staticmethod
    def _fill_table(
        table: QTableWidget,
        rows: list[dict[str, str]],
        fields: tuple[str, ...],
    ) -> None:
        """用字典列表填充表格。"""

        table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for column, field in enumerate(fields):
                table.setItem(row_index, column, QTableWidgetItem(row.get(field, "")))
