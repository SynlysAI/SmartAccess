"""运行监控页面。"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.shell.theme import SUCCESS, WARNING
from smartaccess.desktop.viewmodels.monitoring_vm import MonitoringViewModel
from smartaccess.desktop.widgets.background_worker import BackgroundTask
from smartaccess.desktop.widgets.log_view import LogView
from smartaccess.desktop.widgets import rich_text
from smartaccess.desktop.widgets.runtime_input_dialog import RuntimeInputDialog
from smartaccess.desktop.widgets.table_style import NoWheelComboBox
from smartaccess.desktop.widgets.timeline import TimelineTable
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.shared.events.bus import RuntimeEvent
from smartaccess.shared.events.runtime import RuntimeEventName

_MODE_LABEL = {
    "live": "真实执行",
    "shadow_dry_run": "空跑（不执行真实输入）",
    "shadow_replay": "影子回放",
}
_CONFIDENCE_COLOR = {"high": SUCCESS, "medium": WARNING}


class MonitoringPage(QWidget):
    """工作流运行和审计监控页面。"""

    def __init__(self, facade: RuntimeFacade, parent: QWidget | None = None) -> None:
        """初始化运行监控页面。

        Args:
            facade: 运行时门面。
            parent: Qt 父对象。
        """

        super().__init__(parent)
        self._vm = MonitoringViewModel(facade, self)
        self._vm.changed.connect(self._refresh)
        self._vm.event_received.connect(self._on_event)
        self._bundle_task: BackgroundTask | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addLayout(self._build_header())
        root.addWidget(self._build_workflow_info())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_left_panel())
        splitter.addWidget(self._build_center_panel())
        splitter.addWidget(self._build_right_panel())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 1)
        splitter.setSizes([300, 520, 520])
        root.addWidget(splitter, 1)

        self._reload_workflows()
        self._refresh()

    def closeEvent(self, event) -> None:  # noqa: N802
        """页面关闭时释放订阅。"""

        self._vm.close()
        super().closeEvent(event)

    def on_show(self) -> None:
        """页面显示时刷新工作流和会话。"""

        self._reload_workflows()
        self._refresh()

    def _build_header(self) -> QHBoxLayout:
        """构建顶部操作区。"""

        row = QHBoxLayout()
        title = QLabel("运行监控")
        title.setObjectName("PageTitle")
        row.addWidget(title)
        row.addStretch(1)
        row.addWidget(QLabel("工作流:"))
        self._workflow_combo = NoWheelComboBox()
        self._workflow_combo.setMinimumWidth(260)
        self._workflow_combo.currentIndexChanged.connect(self._refresh_workflow_info)
        row.addWidget(self._workflow_combo)
        start_btn = QPushButton("开始")
        start_btn.clicked.connect(self._start)
        row.addWidget(start_btn)
        self._dry_run_check = QCheckBox("空跑（不执行真实输入）")
        self._dry_run_check.setToolTip(
            "空跑：只做动作前校验与动作后观测，不执行真实输入，也不进人工确认；"
            "wait / OCR 步骤仍会真实读取界面。"
        )
        row.addWidget(self._dry_run_check)
        stop_btn = QPushButton("停止")
        stop_btn.setObjectName("Danger")
        stop_btn.clicked.connect(self._stop)
        row.addWidget(stop_btn)
        return row

    def _build_workflow_info(self) -> QTextEdit:
        """构建工作流绑定设备摘要区。"""

        self._workflow_info = QTextEdit()
        self._workflow_info.setObjectName("WorkflowRunSummary")
        self._workflow_info.setReadOnly(True)
        self._workflow_info.setMinimumHeight(100)
        self._workflow_info.setMaximumHeight(150)
        self._workflow_info.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        return self._workflow_info

    def _build_left_panel(self) -> QWidget:
        """构建会话列表面板。"""

        panel = QWidget()
        panel.setMinimumWidth(280)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 12, 0)
        layout.setSpacing(8)
        label = QLabel("运行会话")
        label.setObjectName("PageHint")
        layout.addWidget(label)
        self._session_list = QListWidget()
        self._session_list.itemSelectionChanged.connect(self._select_session)
        layout.addWidget(self._session_list, 1)
        return panel

    def _build_center_panel(self) -> QWidget:
        """构建步骤时间线面板。"""

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 12, 0)
        layout.setSpacing(8)
        self._status = QLabel("状态: 未运行")
        self._status.setObjectName("PageHint")
        layout.addWidget(self._status)
        self._timeline = TimelineTable()
        layout.addWidget(self._timeline, 1)
        audit_head = QHBoxLayout()
        audit_label = QLabel("会话审计")
        audit_label.setObjectName("PageHint")
        audit_head.addWidget(audit_label)
        audit_head.addStretch(1)
        self._context_toggle = QPushButton("显示运行上下文")
        self._context_toggle.setObjectName("TableToolbarButton")
        self._context_toggle.setCheckable(True)
        self._context_toggle.toggled.connect(self._refresh)
        audit_head.addWidget(self._context_toggle)
        export_btn = QPushButton("导出证据包")
        export_btn.setObjectName("TableToolbarButton")
        export_btn.setToolTip("把选中会话的 trace、截图与解析产物打成内容寻址的证据包")
        export_btn.clicked.connect(self._export_bundle)
        audit_head.addWidget(export_btn)
        layout.addLayout(audit_head)
        self._audit = QTextEdit()
        self._audit.setReadOnly(True)
        self._audit.setMaximumHeight(260)
        layout.addWidget(self._audit)
        return panel

    def _build_right_panel(self) -> QWidget:
        """构建日志面板。"""

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        header = QHBoxLayout()
        label = QLabel("运行日志")
        label.setObjectName("PageHint")
        header.addWidget(label)
        header.addStretch(1)
        clear_btn = QPushButton("清空日志")
        clear_btn.setObjectName("Secondary")
        clear_btn.clicked.connect(self._clear_logs)
        header.addWidget(clear_btn)
        layout.addLayout(header)
        self._log = LogView()
        layout.addWidget(self._log, 1)
        return panel

    def _reload_workflows(self) -> None:
        """刷新工作流下拉框。"""

        current = self._workflow_combo.currentData()
        self._workflow_combo.blockSignals(True)
        self._workflow_combo.clear()
        for workflow in self._vm.list_workflows():
            workflow_id = workflow.metadata.workflow_id
            self._workflow_combo.addItem(workflow_id, workflow_id)
        index = self._workflow_combo.findData(current)
        if index >= 0:
            self._workflow_combo.setCurrentIndex(index)
        self._workflow_combo.blockSignals(False)
        self._refresh_workflow_info()

    def _refresh(self) -> None:
        """刷新页面显示。"""

        active = self._vm.active_session()
        self._refresh_sessions(active.session_id if active else None)
        self._timeline.set_session(active)
        if active is None:
            self._status.setText("状态: 未运行")
            self._audit.clear()
        else:
            mode = _MODE_LABEL.get(active.context.mode, active.context.mode)
            self._status.setText(
                f"状态: {active.status.value} / 会话: {active.session_id}"
                + (f" / {mode}" if active.context.mode != "live" else "")
            )
            self._audit.setHtml(self._audit_html(active.session_id))
        self._log.set_entries(self._vm.logs())

    def _refresh_workflow_info(self) -> None:
        """刷新当前工作流绑定设备摘要。"""

        workflow_id = self._workflow_combo.currentData()
        summary = self._vm.workflow_summary(str(workflow_id) if workflow_id else None)
        if summary is None:
            self._workflow_info.setHtml(
                rich_text.panel(
                    "工作流绑定设备",
                    rich_text.paragraph("工作流: -\n绑定设备: -"),
                )
            )
            return
        self._workflow_info.setHtml(self._workflow_info_html(summary))

    def _refresh_sessions(self, active_id: str | None) -> None:
        """刷新运行会话列表。"""

        self._session_list.blockSignals(True)
        self._session_list.clear()
        sessions = self._vm.list_sessions()
        for session in sessions:
            text = f"{session.session_id} / {session.workflow_id} / {session.status.value}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, session.session_id)
            self._session_list.addItem(item)
            if session.session_id == active_id:
                self._session_list.setCurrentItem(item)
        if not sessions:
            self._session_list.addItem("暂无运行记录")
        self._session_list.blockSignals(False)

    def select_session(self, session_id: str) -> None:
        """选中并展示指定运行会话。

        Args:
            session_id: 运行会话 ID。
        """

        self._vm.set_active_session(session_id)

    def _select_session(self) -> None:
        """选择运行会话。"""

        item = self._session_list.currentItem()
        if item is None:
            return
        session_id = item.data(Qt.ItemDataRole.UserRole)
        self._vm.set_active_session(str(session_id) if session_id else None)

    def _start(self) -> None:
        """启动当前选择的工作流；勾选「空跑」时走不执行真实输入的 dry run。"""

        if self._dry_run_check.isChecked():
            self._start_dry_run()
            return
        workflow_id = self._workflow_combo.currentData()
        if not workflow_id:
            QMessageBox.warning(self, "无法启动", "请先在工作流设计页保存工作流")
            return
        try:
            runtime_inputs = self._collect_runtime_inputs(str(workflow_id))
            if runtime_inputs is None:
                return
            self._vm.start_run(str(workflow_id), runtime_inputs)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "启动失败", str(exc))

    def _start_dry_run(self) -> None:
        """对当前工作流发起空跑：复用非 live 路径，不执行真实输入。"""

        workflow_id = self._workflow_combo.currentData()
        if not workflow_id:
            QMessageBox.warning(self, "无法空跑", "请先在工作流设计页保存工作流")
            return
        try:
            runtime_inputs = self._collect_runtime_inputs(str(workflow_id))
            if runtime_inputs is None:
                return
            self._vm.start_dry_run(str(workflow_id), runtime_inputs)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "空跑失败", str(exc))

    def _export_bundle(self) -> None:
        """把当前选中会话打成证据包（后台线程，避免阻塞 UI）。"""

        active = self._vm.active_session()
        if active is None:
            QMessageBox.information(self, "导出证据包", "当前没有选中的运行会话")
            return
        session_id = active.session_id
        if self._bundle_task is not None and self._bundle_task.isRunning():
            return
        self._bundle_task = BackgroundTask(
            lambda: self._vm.export_evidence_bundle(session_id), self
        )
        self._bundle_task.done.connect(self._on_bundle_exported)
        self._bundle_task.error.connect(
            lambda message: self._on_bundle_failed(message, session_id)
        )
        self._bundle_task.start()

    def _on_bundle_exported(self, result: dict) -> None:
        path = Path(str(result.get("path") or ""))
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("证据包已导出")
        box.setText(
            f"会话 {result.get('session_id')} 的证据包已写入：\n{path}\n\n"
            f"bundle: {result.get('bundle_hash')}\n"
            f"文件数: {result.get('file_count')}，大小: {result.get('total_bytes')} B"
        )
        for label in box.findChildren(QLabel):
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        open_btn = box.addButton("打开目录", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_btn and path.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def _on_bundle_failed(self, message: str, session_id: str) -> None:
        QMessageBox.warning(self, "导出失败", f"会话 {session_id}：{message}")

    def _collect_runtime_inputs(self, workflow_id: str) -> dict[str, str] | None:
        """收集当前工作流运行前需要人工填写的输入。

        Args:
            workflow_id: 当前选择的工作流 ID。

        Returns:
            输入步骤值；用户取消时返回 None。
        """

        fields = self._vm.runtime_input_fields(workflow_id)
        if not fields:
            return {}
        dialog = RuntimeInputDialog(fields, self)
        if dialog.exec() != RuntimeInputDialog.DialogCode.Accepted:
            return None
        return dialog.values()

    def _stop(self) -> None:
        """请求停止当前运行。"""

        if not self._vm.stop_run():
            QMessageBox.information(self, "停止运行", "当前没有可停止的运行")

    def _clear_logs(self) -> None:
        """清空运行日志。"""

        self._vm.clear_logs()

    def _on_event(self, event: RuntimeEvent) -> None:
        """更新最近观察摘要。"""

        if event.name.value == "run.step.observed":
            self._audit.setHtml(self._observation_html(event))
        elif event.name == RuntimeEventName.RUN_BLOCKED:
            self._handle_blocked_event(event)

    @staticmethod
    def _confirm_yes_button() -> QMessageBox.StandardButton:
        """Return the QMessageBox yes button; useful for tests."""

        return QMessageBox.StandardButton.Yes

    def _handle_blocked_event(self, event: RuntimeEvent) -> None:
        """Handle runtime blocked events with visible operator prompts."""

        payload = event.payload
        if payload.get("incident_type") == "WindowMissing":
            self._show_window_missing_warning(payload)
            return
        session_id = event.session_id
        step_id = str(payload.get("step_id") or "")
        if not session_id or not step_id:
            return
        reason = str(payload.get("reason") or payload.get("detail") or "该步骤需要人工确认")
        confirmed = self._ask_manual_confirmation(reason)
        self._vm.resolve_confirmation(
            session_id,
            step_id,
            confirmed,
        )

    def _ask_manual_confirmation(self, reason: str) -> bool:
        """激活主窗口并显示置顶的人工确认弹窗。

        Args:
            reason: 当前步骤需要人工确认的原因。

        Returns:
            用户确认继续时返回 True。
        """

        window = self.window()
        if window.isMinimized():
            window.showNormal()
        window.show()
        window.raise_()
        window.activateWindow()

        message_box = QMessageBox(window)
        message_box.setIcon(QMessageBox.Icon.Question)
        message_box.setWindowTitle("人工确认")
        message_box.setText(
            f"{reason}\n\n确认后继续运行，取消后工作流保持阻塞。"
        )
        message_box.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        message_box.setDefaultButton(QMessageBox.StandardButton.No)
        message_box.setEscapeButton(QMessageBox.StandardButton.No)
        message_box.setWindowModality(Qt.WindowModality.ApplicationModal)
        message_box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        message_box.show()
        message_box.raise_()
        message_box.activateWindow()
        message_box.exec()
        return (
            message_box.standardButton(message_box.clickedButton())
            == QMessageBox.StandardButton.Yes
        )

    def _show_window_missing_warning(self, payload: dict) -> None:
        """Show a warning when the controlled app window is not found."""

        profile = payload.get("anchor_profile") or "-"
        title = payload.get("title_contains") or "-"
        detail = payload.get("detail") or payload.get("reason") or "未找到目标窗口"
        QMessageBox.warning(
            self,
            "未检测到目标窗口",
            (
                f"{detail}\n\n"
                f"绑定设备: {profile}\n"
                f"窗口标题: {title}\n\n"
                "请打开被控软件或重新扫描窗口后再运行。"
            ),
        )

    def _audit_html(self, session_id: str) -> str:
        """构建会话审计摘要。"""

        session = self._vm.facade.get_session(session_id)
        if session is None:
            return ""
        trace = self._vm.facade.get_trace(session_id)
        body = "<br>".join(
            [
                rich_text.field("工作流: ", session.workflow_id),
                rich_text.field("状态: ", session.status.value),
                rich_text.field("步骤数: ", len(session.steps)),
                rich_text.field("轨迹记录: ", len(trace)),
            ]
        )
        html = rich_text.panel("会话审计", body)
        if self._context_toggle.isChecked():
            html += self._context_html(session_id)
        html += self._attribution_html(session_id)
        return html

    def _context_html(self, session_id: str) -> str:
        """运行上下文：模式 / 触发来源 / 实验 / revisions / provider_mode。"""

        context = self._vm.run_context(session_id)
        if not context:
            return ""
        revisions = context.get("revisions") or {}
        revision_bits = [
            f"{name}: {str(value).removeprefix('sha256:')[:12]}…"
            for name, value in revisions.items()
        ]
        rows = [
            ("模式: ", _MODE_LABEL.get(context.get("mode"), context.get("mode") or "-")),
            ("触发来源: ", context.get("trigger_source") or "-"),
            ("实验 ID: ", context.get("experiment_id") or "-"),
            ("revisions: ", "；".join(revision_bits) or "-"),
            ("执行方式: ", "、".join(context.get("provider_modes") or []) or "-"),
        ]
        return rich_text.panel(
            "运行上下文",
            rich_text.field_list(rows),
            status="warning" if context.get("mode") not in (None, "live") else "success",
        )

    def _attribution_html(self, session_id: str) -> str:
        """失败归因：类别 · 置信度 · 理由 · 证据，直接展示 trace 里归因那一刻的结论。"""

        attributions = self._vm.failure_attributions(session_id)
        if not attributions:
            return ""
        cards: list[str] = []
        for item in attributions:
            color = _CONFIDENCE_COLOR.get(str(item.get("confidence")), WARNING)
            title = (
                f"{rich_text.text(item.get('step_id'))} · "
                f"{rich_text.text(item.get('failure_class') or 'unknown')} · "
                f"<span style='color:{color};'>置信度 {rich_text.text(item.get('confidence') or '-')}</span>"
            )
            rows: list[tuple[str, object]] = [
                ("理由: ", item.get("reason") or "当时未保存归因理由（旧记录）")
            ]
            error = item.get("error") or {}
            if error:
                rows.append(
                    ("错误: ", f"{error.get('type') or '-'}: {error.get('message') or ''}")
                )
            evidence = item.get("evidence") or {}
            if evidence:
                shown = (
                    f"{key}={value}"
                    for key, value in evidence.items()
                    if value is not None and key != "ocr_confidence"
                )
                rows.append(("证据: ", "；".join(shown)))
            cards.append(
                f"<div style='border-left:3px solid {color};padding-left:10px;margin:4px 0;'>"
                f"<div style='font-weight:700;'>{title}</div>{rich_text.field_list(rows)}</div>"
            )
        return rich_text.panel("失败归因", "".join(cards), status="warning")

    @staticmethod
    def _workflow_info_html(summary) -> str:
        """格式化工作流绑定设备摘要。"""

        actions = ", ".join(summary.actions or []) or "-"
        window_bits = []
        if summary.title_contains:
            label = "标题匹配" if summary.match_mode == "equals" else "标题包含"
            window_bits.append(f"{label}: {summary.title_contains}")
        if summary.process_name:
            window_bits.append(f"进程: {summary.process_name}")
        window_text = "\n".join(window_bits) if window_bits else "-"
        device_status = (
            summary.status_text
            if summary.device_found
            else f"{summary.status_text} ({summary.anchor_profile or '-'})"
        )
        cards = [
            rich_text.info_card(
                "基础信息",
                [
                    ("工作流: ", summary.workflow_id),
                    ("状态: ", summary.lifecycle_state),
                    ("模板: ", summary.template_label),
                ],
            ),
            rich_text.info_card(
                "设备评估",
                [
                    ("绑定设备: ", summary.anchor_profile or "-"),
                    ("配置状态: ", device_status),
                    ("窗口: ", window_text if summary.device_found else "-"),
                ],
            ),
            rich_text.info_card(
                "能力评估",
                [
                    ("锚点: ", summary.anchor_count if summary.device_found else 0),
                    ("OCR观测: ", summary.ocr_anchor_count if summary.device_found else 0),
                    ("动作: ", actions if summary.device_found else "-"),
                ],
            ),
        ]
        return rich_text.panel(
            "工作流绑定设备",
            rich_text.info_grid(cards),
            status="success" if summary.device_found else "warning",
        )

    @staticmethod
    def _observation_html(event: RuntimeEvent) -> str:
        """构建观察事件文本。"""

        payload = event.payload
        expected = payload.get("expected_text") or payload.get("expected_candidates")
        rule = rich_text.ocr_rule(payload.get("match_mode"), expected)
        body = "<br>".join(
            [
                rich_text.field("步骤: ", payload.get("step_id")),
                rich_text.field("期望规则: ", rule),
                rich_text.field("实际识别: ", payload.get("actual_text") or "-"),
                rich_text.field("匹配: ", payload.get("matched")),
                rich_text.field("尝试: ", payload.get("attempts")),
                rich_text.field(
                    "耗时: ",
                    f"{float(payload.get('elapsed_seconds') or 0):.2f}s",
                ),
                rich_text.field("截图: ", payload.get("screenshot_path") or "-"),
            ]
        )
        return rich_text.panel("最新 OCR 观测", body)
