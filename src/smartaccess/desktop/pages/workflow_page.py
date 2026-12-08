"""工作流设计页面。"""

from __future__ import annotations

import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.viewmodels.workflow_vm import WorkflowViewModel


def _selectable_msg(parent, icon, title, text):
    """创建可选中文本的消息弹窗。"""

    box = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, parent)
    for label in box.findChildren(QLabel):
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return box
from smartaccess.desktop.widgets.background_worker import BackgroundTask
from smartaccess.desktop.widgets.ai_dialogs import AiBusyOverlay, AiPromptDialog
from smartaccess.desktop.widgets.cards import create_card
from smartaccess.desktop.widgets import rich_text
from smartaccess.desktop.widgets.table_style import NoWheelComboBox
from smartaccess.desktop.widgets.workflow_recorder_dialog import WorkflowRecorderDialog
from smartaccess.desktop.widgets.workflow_step_table import StepRow, WorkflowStepTable
from smartaccess.runtime.adapters.window_click_recorder import WindowClickRecorder, make_recorded_actions
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.shared.contracts.workflow import (
    WorkflowContract,
    WorkflowMetadata,
    WorkflowStep,
)


class WorkflowPage(QWidget):
    """工作流列表、步骤编辑和标准化检查页面。"""

    def __init__(self, facade: RuntimeFacade, parent: QWidget | None = None) -> None:
        """初始化工作流页面。"""

        super().__init__(parent)
        self._facade = facade
        self._vm = WorkflowViewModel(facade, self)
        self._current: WorkflowContract | None = None
        self._anchor_ids: list[str] = []
        self._anchors_by_view: dict[str, list[str]] = {}
        self._view_ids: list[str] = ["main"]
        self._last_ai_prompt = ""
        self._recording: WorkflowRecorderDialog | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addLayout(self._build_header())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self._left_panel = self._build_left_panel()
        splitter.addWidget(self._left_panel)
        splitter.addWidget(self._build_editor())
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([180, 800])
        self._list_toggle.toggled.connect(self._left_panel.setVisible)
        root.addWidget(splitter, 1)
        self._refresh_step_defaults()
        self._reload_profiles()
        self._reload_workflows()

    def on_show(self) -> None:
        """页面显示时刷新列表。"""

        self._refresh_step_defaults()
        self._reload_profiles()
        self._reload_workflows()

    def _refresh_step_defaults(self) -> None:
        """同步系统设置中的新建步骤默认参数。"""

        settings = self._facade.settings()
        self._steps.configure_defaults(
            action_wait_seconds=settings.default_action_wait_seconds,
            ocr_timeout_seconds=settings.default_ocr_timeout_seconds,
            ocr_poll_interval_seconds=(
                settings.default_ocr_poll_interval_seconds
            ),
        )

    def _build_header(self) -> QHBoxLayout:
        """构建顶部按钮区。"""

        row = QHBoxLayout()
        title = QLabel("工作流设计")
        title.setObjectName("PageTitle")
        row.addWidget(title)
        row.addStretch(1)
        self._list_toggle = QPushButton("工作流列表")
        self._list_toggle.setObjectName("Secondary")
        self._list_toggle.setCheckable(True)
        self._list_toggle.setChecked(True)
        self._list_toggle.setToolTip("显示或收起左侧的工作流列表")
        row.addWidget(self._list_toggle)
        new_btn = QPushButton("新建")
        new_btn.setObjectName("Secondary")
        new_btn.clicked.connect(self._new_workflow)
        row.addWidget(new_btn)
        check_btn = QPushButton("检查")
        check_btn.setObjectName("Secondary")
        check_btn.clicked.connect(self._standardize)
        row.addWidget(check_btn)
        self._ai_btn = QPushButton("AI生成")
        self._ai_btn.setObjectName("Secondary")
        self._ai_btn.clicked.connect(self._ai_generate)
        row.addWidget(self._ai_btn)
        save_btn = QPushButton("保存")
        save_btn.clicked.connect(self._save)
        row.addWidget(save_btn)
        return row

    def _build_left_panel(self) -> QWidget:
        """构建左侧工作流列表。"""

        panel, layout = create_card(margins=(14, 14, 14, 14), spacing=10)
        panel.setMinimumWidth(145)
        label = QLabel("工作流")
        label.setObjectName("PageHint")
        layout.addWidget(label)
        self._workflow_list = QListWidget()
        self._workflow_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._workflow_list.itemSelectionChanged.connect(self._select_workflow)
        self._workflow_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._workflow_list.customContextMenuRequested.connect(self._workflow_menu)
        layout.addWidget(self._workflow_list, 1)
        return panel

    def _build_editor(self) -> QWidget:
        """构建右侧步骤编辑区。"""

        panel, layout = create_card(margins=(14, 14, 14, 14), spacing=12)
        panel.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

        self._workflow_id = QLineEdit()
        self._workflow_id.setPlaceholderText("wf_new_experiment")
        self._workflow_id.setMaximumWidth(260)
        self._workflow_id.textChanged.connect(lambda _text: self._refresh_increment_context())
        self._anchor_profile = NoWheelComboBox()
        self._anchor_profile.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._anchor_profile.setMinimumContentsLength(10)
        self._anchor_profile.currentIndexChanged.connect(self._on_profile_changed)
        self._author = QLineEdit("smartaccess")
        self._author.setMaximumWidth(260)
        self._author.textChanged.connect(lambda _text: self._refresh_increment_context())
        self._lifecycle = NoWheelComboBox()
        for state in ("Draft", "Standardized", "Published"):
            self._lifecycle.addItem(state, state)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 0)
        grid.setColumnStretch(3, 1)
        grid.addWidget(QLabel("工作流 ID"), 0, 0)
        grid.addWidget(self._workflow_id, 0, 1)
        grid.addWidget(QLabel("设备"), 0, 2)
        grid.addWidget(self._anchor_profile, 0, 3)
        grid.addWidget(QLabel("作者"), 1, 0)
        grid.addWidget(self._author, 1, 1)
        grid.addWidget(QLabel("状态"), 1, 2)
        grid.addWidget(self._lifecycle, 1, 3)
        layout.addLayout(grid)

        layout.addLayout(self._build_step_toolbar())
        self._steps = WorkflowStepTable()
        self._steps.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        layout.addWidget(self._steps, 1)
        layout.addWidget(self._build_result_box())
        return panel

    def _build_step_toolbar(self) -> QHBoxLayout:
        """构建步骤表局部操作栏。

        Returns:
            步骤表局部操作按钮布局。
        """

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        label = QLabel("步骤")
        label.setObjectName("PageHint")
        row.addWidget(label)
        row.addStretch(1)
        record_btn = QPushButton("录制操作")
        record_btn.setObjectName("TableToolbarButton")
        record_btn.setEnabled(sys.platform == "win32" and QApplication.platformName() == "windows")
        record_btn.setToolTip("选好已保存的设备后操作一遍。录制会追加步骤，并为新点击位置生成锚点。")
        record_btn.clicked.connect(self._record_actions)
        row.addWidget(record_btn)
        add_action_btn = QPushButton("添加动作")
        add_action_btn.setObjectName("TableToolbarButton")
        add_action_btn.clicked.connect(self._add_action)
        row.addWidget(add_action_btn)
        insert_action_btn = QPushButton("插入动作")
        insert_action_btn.setToolTip("在选中的步骤之后插入。没有选中时添加到末尾。")
        insert_action_btn.setObjectName("TableToolbarButton")
        insert_action_btn.clicked.connect(self._insert_action)
        row.addWidget(insert_action_btn)
        wait_btn = QPushButton("插入等待")
        wait_btn.setToolTip("在选中的步骤之后插入等待。没有选中时添加到末尾。")
        wait_btn.setObjectName("TableToolbarButton")
        wait_btn.clicked.connect(self._insert_wait)
        row.addWidget(wait_btn)
        return row

    def _build_result_box(self) -> QWidget:
        """构建检查和 AI 生成结果展示区。

        Returns:
            位于步骤表下方的独立结果区域。
        """

        panel = QWidget()
        panel.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(6)

        self._result_toggle = QPushButton("显示检查与 AI 结果")
        self._result_toggle.setObjectName("TableToolbarButton")
        self._result_toggle.setCheckable(True)
        layout.addWidget(self._result_toggle, 0, Qt.AlignmentFlag.AlignLeft)

        self._ai_busy = AiBusyOverlay()
        layout.addWidget(self._ai_busy)

        self._result = QTextEdit()
        self._result.setObjectName("WorkflowResult")
        self._result.setReadOnly(True)
        self._result.setPlaceholderText("检查或 AI 生成结果会显示在这里。")
        self._result.setFixedHeight(104)
        self._result.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        layout.addWidget(self._result)
        self._result.hide()
        self._result_toggle.toggled.connect(self._toggle_result)
        return panel

    def _toggle_result(self, checked: bool) -> None:
        self._result.setVisible(checked)
        self._result_toggle.setText("收起检查与 AI 结果" if checked else "显示检查与 AI 结果")

    def _reload_profiles(self) -> None:
        """刷新设备下拉框。"""

        current = self._anchor_profile.currentData()
        self._anchor_profile.blockSignals(True)
        self._anchor_profile.clear()
        for profile in self._vm.list_anchor_profiles():
            self._anchor_profile.addItem(profile.profile_id, profile.profile_id)
        index = self._anchor_profile.findData(current)
        if index >= 0:
            self._anchor_profile.setCurrentIndex(index)
        self._anchor_profile.blockSignals(False)
        self._on_profile_changed()

    def _reload_workflows(self, selected_workflow_id: str | None = None) -> None:
        """刷新工作流列表。

        Args:
            selected_workflow_id: 刷新后需要保留选中的工作流 ID。
        """

        current_id = selected_workflow_id
        if current_id is None and self._current is not None:
            current_id = self._current.metadata.workflow_id
        self._workflow_list.blockSignals(True)
        self._workflow_list.clear()
        selected_item: QListWidgetItem | None = None
        for workflow in self._vm.list_workflows():
            item = QListWidgetItem(workflow.metadata.workflow_id)
            item.setToolTip(workflow.metadata.workflow_id)
            item.setData(Qt.ItemDataRole.UserRole, workflow.metadata.workflow_id)
            self._workflow_list.addItem(item)
            if workflow.metadata.workflow_id == current_id:
                selected_item = item
        if self._workflow_list.count() == 0:
            self._workflow_list.addItem("暂无工作流")
        elif selected_item is not None:
            self._workflow_list.setCurrentItem(selected_item)
        self._workflow_list.blockSignals(False)

    def _on_profile_changed(self) -> None:
        """设备变化时刷新锚点列表。"""

        profile = self._vm.get_anchor_profile(self._anchor_profile.currentData())
        self._anchor_profile.setToolTip(self._anchor_profile.currentText())
        self._view_ids = [view.view_id for view in profile.views] if profile else ["main"]
        self._anchors_by_view = (
            {
                view.view_id: [anchor.id for anchor in view.anchors]
                for view in profile.views
            }
            if profile
            else {}
        )
        view_anchor_ids = [
            anchor_id
            for anchor_ids in self._anchors_by_view.values()
            for anchor_id in anchor_ids
        ]
        profile_anchor_ids = [anchor.id for anchor in profile.anchors] if profile else []
        self._anchor_ids = list(dict.fromkeys([*profile_anchor_ids, *view_anchor_ids]))
        if hasattr(self, "_steps"):
            self._refresh_increment_context()
            self._steps.set_steps(
                self._steps.rows(),
                self._anchor_ids,
                self._view_ids,
                anchors_by_view=self._anchors_by_view,
            )

    def _refresh_increment_context(self) -> None:
        """Refresh per-row incrementing input previews from workflow metadata."""

        if not hasattr(self, "_steps"):
            return
        workflow_id = self._workflow_id.text().strip()
        anchor_profile = self._anchor_profile.currentData()
        def preview_counter(rule: dict) -> int | None:
            if not workflow_id:
                return None
            try:
                return self._vm.preview_increment_value(workflow_id, rule)
            except Exception:  # noqa: BLE001 - preview must not block editing.
                return None

        self._steps.set_increment_context(
            {
                "device_id": str(anchor_profile or ""),
                "author": self._author.text().strip() or "smartaccess",
                "workflow_id": workflow_id,
                "workflow_name": workflow_id,
            },
            preview_counter=preview_counter,
        )

    def _new_workflow(self) -> None:
        """创建空工作流编辑状态。"""

        self._current = None
        # 清除列表选中，避免旧高亮让"再次点击同一工作流"无反应。
        self._workflow_list.blockSignals(True)
        self._workflow_list.clearSelection()
        self._workflow_list.setCurrentRow(-1)
        self._workflow_list.blockSignals(False)
        self._workflow_id.setText(self._next_workflow_id())
        self._author.setText("smartaccess")
        self._lifecycle.setCurrentIndex(0)
        self._steps.set_steps(
            [],
            self._anchor_ids,
            self._view_ids,
            anchors_by_view=self._anchors_by_view,
        )
        self._refresh_increment_context()
        self._clear_result()

    def _select_workflow(self) -> None:
        """列表选择工作流后加载编辑。"""

        item = self._workflow_list.currentItem()
        if item is None:
            return
        workflow_id = item.data(Qt.ItemDataRole.UserRole)
        if not workflow_id:
            return
        workflow = next(
            (
                item
                for item in self._vm.list_workflows()
                if item.metadata.workflow_id == workflow_id
            ),
            None,
        )
        if workflow is not None:
            self._load_workflow(workflow)

    def _load_workflow(self, workflow: WorkflowContract) -> None:
        """加载工作流到编辑器。"""

        self._current = workflow
        meta = workflow.metadata
        self._workflow_id.setText(meta.workflow_id)
        index = self._anchor_profile.findData(meta.anchor_profile)
        if index >= 0:
            self._anchor_profile.setCurrentIndex(index)
        self._author.setText(meta.author)
        state_index = self._lifecycle.findData(meta.lifecycle_state)
        self._lifecycle.setCurrentIndex(max(0, state_index))
        rows = [
            StepRow(
                step_id=step.id,
                action=step.action,
                view_id=step.view_id,
                anchor_id=step.anchor_id,
                value=step.value,
                input_mode=step.input_mode,
                increment_rule=(
                    step.increment_rule.model_dump(mode="json")
                    if step.increment_rule is not None
                    else None
                ),
                wait_seconds=step.wait_seconds,
                match_mode=step.match_mode,
                expected_text=step.expected_text,
                expected_candidates=step.expected_candidates,
                timeout_seconds=step.timeout_seconds,
                poll_interval_seconds=step.poll_interval_seconds,
                min_confidence=step.min_confidence,
                ignore_case=step.ignore_case,
                normalize_text=step.normalize_text,
                requires_confirmation=step.requires_confirmation,
                recorded_layout=step.recorded_layout,
            )
            for step in workflow.steps
        ]
        self._steps.set_steps(
            rows,
            self._anchor_ids,
            self._view_ids,
            anchors_by_view=self._anchors_by_view,
        )
        self._refresh_increment_context()
        self._clear_result()

    def _record_actions(self) -> None:
        if self._recording is not None:
            return
        profile = self._vm.get_anchor_profile(self._anchor_profile.currentData())
        if profile is None:
            QMessageBox.warning(self, "录制操作", "请先在设备接入页选取窗口并保存设备，再选中该设备录制。")
            return
        if any(
            run.status.value in {"created", "ready", "running", "blocked", "stopping"}
            for run in self._facade.list_sessions()
        ):
            QMessageBox.warning(self, "录制操作", "请等当前工作流停止后再录制。")
            return
        try:
            recorder = WindowClickRecorder(profile)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "录制操作", str(exc))
            return

        dialog = WorkflowRecorderDialog(recorder, self)
        self._recording = dialog
        dialog.accepted.connect(lambda: self._append_recording(recorder))
        dialog.finished.connect(self._recording_ended)
        dialog.begin()

    def _recording_ended(self) -> None:
        dialog = self._recording
        self._recording = None
        if dialog is not None:
            dialog.deleteLater()

    def shutdown(self) -> None:
        if self._recording is not None:
            self._recording.reject()

    def _append_recording(self, recorder: WindowClickRecorder) -> None:
        if not recorder.clicks:
            return
        profile = self._vm.get_anchor_profile(self._anchor_profile.currentData())
        if profile is not recorder.profile:
            QMessageBox.warning(self, "录制操作", "设备配置已变化，请重新录制。")
            return
        try:
            actions, anchors = make_recorded_actions(
                recorder.clicks, profile, recorder.size,
                recorder.double_click_seconds, recorder.double_click_distance,
            )
            if anchors:
                updated = profile.model_copy(deep=True)
                updated.anchors.extend(anchors)
                updated.view_map()["main"].anchors.extend(anchors)
                self._facade.save_instrument(updated)
        except Exception as exc:  # noqa: BLE001 - show save failure in the workflow editor
            QMessageBox.warning(self, "录制操作", f"生成步骤失败，{exc}")
            return

        if anchors:
            self._on_profile_changed()
        if not self._workflow_id.text().strip():
            self._workflow_id.setText(self._next_workflow_id())
        rows = self._steps.rows()
        used_ids = {row.step_id for row in rows}
        next_id = 1
        for action in actions:
            while f"recorded_step_{next_id:03d}" in used_ids:
                next_id += 1
            rows.append(StepRow(
                step_id=f"recorded_step_{next_id:03d}", action=action.action,
                view_id="main", anchor_id=action.anchor_id, wait_seconds=action.wait_seconds,
                recorded_layout=recorder.layout,
            ))
            next_id += 1
        self._steps.set_steps(
            rows, self._anchor_ids, self._view_ids, anchors_by_view=self._anchors_by_view,
        )
        self._steps.selectRow(len(rows) - len(actions))
        self._lifecycle.setCurrentIndex(self._lifecycle.findData("Draft"))
        self._set_result(
            f"已加入 {len(actions)} 步，新增 {len(anchors)} 个本地锚点。"
            "请核对顺序、锚点和等待时间，再保存工作流。"
        )

    def _add_action(self) -> None:
        """在步骤末尾添加普通动作。"""

        self._steps.insert_action(self._steps.rowCount())

    def _insert_action(self) -> None:
        """在当前选择行之后插入普通动作。"""

        row = self._steps.currentRow()
        insert_at = self._steps.rowCount() if row < 0 else row + 1
        self._steps.insert_action(insert_at)

    def _insert_wait(self) -> None:
        """在当前选择行之后插入等待步骤。"""

        row = self._steps.currentRow()
        insert_at = self._steps.rowCount() if row < 0 else row + 1
        self._steps.insert_wait(insert_at)

    def _save(self) -> None:
        """保存当前工作流。"""

        if self._require_workflow_fields() is None:
            return
        try:
            workflow = self._build_workflow()
            saved = self._vm.save_workflow(workflow)
        except Exception as exc:  # noqa: BLE001
            _selectable_msg(self, QMessageBox.Icon.Critical, "保存失败", str(exc)).exec()
            return
        self._current = saved
        self._reload_workflows()
        self._set_result(f"已保存：{saved.metadata.workflow_id}")

    def _standardize(self) -> None:
        """执行标准化检查。"""

        if self._require_workflow_fields() is None:
            return
        try:
            workflow = self._build_workflow()
            result = self._vm.standardize(workflow)
        except Exception as exc:  # noqa: BLE001
            _selectable_msg(self, QMessageBox.Icon.Critical, "检查失败", str(exc)).exec()
            return
        if result.ok:
            self._set_result("标准化检查通过")
        else:
            self._set_result("\n".join(result.issues))

    def _ai_generate(self) -> None:
        """根据文本描述调用 AI 生成工作流。"""

        fields = self._require_workflow_fields()
        if fields is None:
            return
        dialog = AiPromptDialog(
            title="AI生成工作流",
            label="输入实验步骤或自动化目标。",
            ai_label=self._vm.ai_label(),
            initial_text=self._last_ai_prompt,
            parent=self,
        )
        if dialog.exec() != AiPromptDialog.DialogCode.Accepted:
            return
        prompt = dialog.text_value()
        prompt = prompt.strip()
        if not prompt:
            _selectable_msg(self, QMessageBox.Icon.Warning, "缺少描述", "请输入实验步骤或自动化目标。").exec()
            return
        self._last_ai_prompt = prompt
        workflow_id, anchor_profile = fields
        profile = self._vm.get_anchor_profile(str(anchor_profile))
        anchors = []
        if profile is not None:
            anchors = [
                {
                    "id": anchor.id,
                    "precheck_mode": (
                        anchor.precheck.mode if anchor.precheck is not None else "none"
                    ),
                }
                for anchor in profile.anchors
            ]
            views = [
                {
                    "view_id": view.view_id,
                    "title_contains": (
                        view.window_signature.title_contains
                        if view.window_signature is not None
                        else None
                    ),
                    "anchors": [anchor.id for anchor in view.anchors],
                }
                for view in profile.views
            ]
        else:
            views = [{"view_id": "main", "anchors": []}]
        context = {
            "workflow_id": workflow_id,
            "anchor_profile": str(anchor_profile),
            "experiment_type": "generic_automation",
            "anchors": anchors,
            "views": views,
            "available_actions": [
                "click",
                "double_click",
                "type",
                "hotkey",
                "press_enter",
                "ocr",
                "wait",
            ],
        }

        self._ai_btn.setEnabled(False)
        self._ai_btn.setText("AI生成中")
        self._ai_busy.set_busy(True, "AI生成中，请稍候")
        self._set_result("AI 生成中，请稍候...")

        self._ai_task = BackgroundTask(
            lambda: self._vm.draft_workflow(prompt, context), parent=self
        )
        self._ai_task.done.connect(self._on_ai_generate_done)
        self._ai_task.error.connect(self._on_ai_generate_error)
        self._ai_task.start()

    def _on_ai_generate_done(self, result: object) -> None:
        """AI 生成工作流完成后的回调。"""

        self._ai_btn.setEnabled(True)
        self._ai_btn.setText("AI生成")
        self._ai_busy.set_busy(False)
        self._load_workflow(result)
        self._reload_workflows(result.metadata.workflow_id)
        self._steps.scrollToTop()
        self._set_result(self._vm.ai_reasoning() or "AI 工作流已生成")

    def _on_ai_generate_error(self, msg: str) -> None:
        """AI 生成工作流失败后的回调。"""

        self._ai_btn.setEnabled(True)
        self._ai_btn.setText("AI生成")
        self._ai_busy.set_busy(False)
        self._clear_result()
        _selectable_msg(self, QMessageBox.Icon.Critical, "AI生成失败", msg).exec()

    def _require_workflow_fields(self) -> tuple[str, str] | None:
        """校验工作流 ID 和绑定设备。"""

        workflow_id = self._workflow_id.text().strip()
        anchor_profile = self._anchor_profile.currentData()
        missing = []
        if not workflow_id:
            missing.append("工作流 ID")
        if not anchor_profile:
            missing.append("设备")
        if missing:
            QMessageBox.warning(
                self,
                "缺少参数",
                "请填写：" + "、".join(missing),
            )
            return None
        return workflow_id, str(anchor_profile)

    def _build_workflow(self) -> WorkflowContract:
        """从编辑器构建工作流契约。"""

        workflow_id = self._workflow_id.text().strip()
        anchor_profile = self._anchor_profile.currentData()
        if not workflow_id:
            raise ValueError("请输入工作流 ID")
        if not anchor_profile:
            raise ValueError("请选择设备")
        metadata = WorkflowMetadata(
            workflow_id=workflow_id,
            anchor_profile=str(anchor_profile),
            author=self._author.text().strip() or "smartaccess",
            lifecycle_state=str(self._lifecycle.currentData() or "Draft"),
        )
        steps = []
        for row in self._steps.rows():
            is_ocr = row.action == "ocr"
            payload = {
                "id": row.step_id,
                "action": row.action,
                "view_id": row.view_id,
                "anchor_id": row.anchor_id,
                "value": row.value,
                "input_mode": row.input_mode,
                "increment_rule": row.increment_rule,
                "wait_seconds": row.wait_seconds,
                "match_mode": row.match_mode if is_ocr else "none",
                "expected_text": row.expected_text if is_ocr else None,
                "expected_candidates": row.expected_candidates if is_ocr else None,
                "timeout_seconds": row.timeout_seconds if is_ocr else None,
                "poll_interval_seconds": (
                    row.poll_interval_seconds if is_ocr else None
                ),
                "min_confidence": row.min_confidence if is_ocr else None,
                "ignore_case": row.ignore_case if is_ocr else True,
                "normalize_text": row.normalize_text if is_ocr else True,
                "requires_confirmation": row.requires_confirmation,
                "recorded_layout": row.recorded_layout,
            }
            steps.append(WorkflowStep.model_validate(payload))
        return WorkflowContract(metadata=metadata, steps=steps)

    def _workflow_menu(self, pos) -> None:
        """显示工作流右键菜单。"""

        item = self._workflow_list.itemAt(pos)
        if item is None:
            return
        workflow_id = item.data(Qt.ItemDataRole.UserRole)
        if not workflow_id:
            return
        menu = QMenu(self)
        delete_action = menu.addAction("删除")
        if menu.exec(self._workflow_list.mapToGlobal(pos)) == delete_action:
            self._delete_workflow(str(workflow_id))

    def _delete_workflow(self, workflow_id: str) -> None:
        """删除工作流。"""

        reply = QMessageBox.question(
            self,
            "删除工作流",
            f"确认删除 {workflow_id}？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._vm.delete_workflow(workflow_id)
        self._current = None
        self._reload_workflows()

    def _next_workflow_id(self) -> str:
        """生成工作流 ID。"""

        existing = {workflow.metadata.workflow_id for workflow in self._vm.list_workflows()}
        index = 1
        while f"workflow_{index}" in existing:
            index += 1
        return f"workflow_{index}"

    def _set_result(self, message: str) -> None:
        """设置步骤区状态提示。

        Args:
            message: 完整状态文本。
        """

        text = message.strip()
        self._result.setHtml(rich_text.markdownish("检查结果", text))
        self._result.setToolTip(text)
        self._result_toggle.setChecked(True)

    def _clear_result(self) -> None:
        """清空步骤区状态提示。"""

        self._result.clear()
        self._result.setToolTip("")
        self._result_toggle.setChecked(False)
