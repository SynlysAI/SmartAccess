"""模板与平台页面。"""

from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.widgets.cards import create_card
from smartaccess.desktop.widgets.table_style import (
    NoWheelComboBox,
    configure_data_table,
)
from smartaccess.desktop.widgets.runtime_input_dialog import RuntimeInputDialog
from smartaccess.desktop.viewmodels.template_vm import (
    DEFAULT_TEMPLATE_VERSION,
    TemplateViewModel,
)
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.runtime.application.template_service import TemplateRecord
from smartaccess.runtime.domain.template import TemplateIdentity


class TemplatePage(QWidget):
    """模板发布、搜索、平台同步与运行页面。"""

    HEADERS = ("模板", "版本", "工作流", "状态", "设备", "来源", "发布时间", "错误")
    SOURCE_LABELS = {"local": "本地", "smartaccess": "本站发布", "cloud": "云端"}
    SOURCE_FILTERS = (
        ("全部", ""),
        ("本站发布", "smartaccess"),
        ("本地", "local"),
        ("云端", "cloud"),
    )

    open_monitoring_requested = pyqtSignal()

    def __init__(self, facade: RuntimeFacade, parent: QWidget | None = None) -> None:
        """初始化模板页面。"""

        super().__init__(parent)
        self._vm = TemplateViewModel(facade, self)
        self._vm.changed.connect(self._refresh)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addLayout(self._build_header())

        filter_card, filter_layout = create_card(margins=(14, 14, 14, 14), spacing=10)
        filter_layout.addLayout(self._build_filters())
        root.addWidget(filter_card)

        table_card, table_layout = create_card(margins=(0, 0, 0, 0), spacing=0)
        self._table = QTableWidget(0, len(self.HEADERS))
        self._table.setHorizontalHeaderLabels(self.HEADERS)
        configure_data_table(self._table, row_height=38, stretch_last=True)
        self._table.setColumnWidth(6, 200)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table_layout.addWidget(self._table)
        root.addWidget(table_card, 1)
        self._reload_instruments()
        self._reload_workflows()
        self._refresh()

    def on_show(self) -> None:
        """页面显示时刷新数据。"""

        self._reload_instruments()
        self._reload_workflows()
        self._refresh()

    def _build_header(self) -> QHBoxLayout:
        """构建顶部操作区。"""

        row = QHBoxLayout()
        title = QLabel("模板/平台")
        title.setObjectName("PageTitle")
        row.addWidget(title)
        row.addStretch(1)
        row.addWidget(QLabel("设备:"))
        self._anchor_combo = NoWheelComboBox()
        self._anchor_combo.setMinimumWidth(180)
        self._anchor_combo.currentIndexChanged.connect(self._reload_workflows)
        row.addWidget(self._anchor_combo)
        row.addWidget(QLabel("工作流:"))
        self._workflow_combo = NoWheelComboBox()
        self._workflow_combo.setMinimumWidth(280)
        row.addWidget(self._workflow_combo)
        row.addWidget(QLabel("模板ID:"))
        self._template_id = QLineEdit()
        self._template_id.setMinimumWidth(120)
        self._template_id.setPlaceholderText("默认工作流ID")
        row.addWidget(self._template_id)
        row.addWidget(QLabel("版本:"))
        self._template_version = QLineEdit()
        self._template_version.setMinimumWidth(80)
        self._template_version.setPlaceholderText(DEFAULT_TEMPLATE_VERSION)
        row.addWidget(self._template_version)
        publish_btn = QPushButton("发布")
        publish_btn.clicked.connect(self._publish)
        row.addWidget(publish_btn)
        run_btn = QPushButton("运行")
        run_btn.clicked.connect(self._run_template)
        row.addWidget(run_btn)
        refresh_btn = QPushButton("同步云端")
        refresh_btn.setObjectName("Secondary")
        refresh_btn.clicked.connect(self._refresh_cloud)
        row.addWidget(refresh_btn)
        self._sync_status = QLabel("")
        self._sync_status.setObjectName("PageHint")
        row.addWidget(self._sync_status)
        delete_btn = QPushButton("删除")
        delete_btn.setObjectName("Danger")
        delete_btn.clicked.connect(self._delete)
        row.addWidget(delete_btn)
        return row

    def _build_filters(self) -> QFormLayout:
        """构建搜索过滤区。"""

        form = QFormLayout()
        self._query = QLineEdit()
        self._query.setPlaceholderText("按模板、版本、设备、错误搜索")
        self._query.textChanged.connect(self._refresh)
        self._status = NoWheelComboBox()
        for label, value in (
            ("全部", ""),
            ("Draft", "draft"),
            ("Published", "published"),
            ("Superseded", "superseded"),
        ):
            self._status.addItem(label, value)
        self._status.currentIndexChanged.connect(self._refresh)
        form.addRow("搜索", self._query)
        form.addRow("状态", self._status)
        self._source = NoWheelComboBox()
        for label, value in self.SOURCE_FILTERS:
            self._source.addItem(label, value)
        self._source.currentIndexChanged.connect(self._refresh)
        form.addRow("来源", self._source)
        return form

    def _reload_workflows(self) -> None:
        """刷新工作流下拉框，按当前选中的设备过滤。

        未选设备（占位项 data 为空）时展示全部工作流。
        """

        current = self._workflow_combo.currentData()
        anchor_profile = self._anchor_combo.currentData()
        self._workflow_combo.clear()
        for workflow in self._vm.workflows():
            if anchor_profile and workflow.metadata.anchor_profile != anchor_profile:
                continue
            workflow_id = workflow.metadata.workflow_id
            self._workflow_combo.addItem(workflow_id, workflow_id)
        index = self._workflow_combo.findData(current)
        if index >= 0:
            self._workflow_combo.setCurrentIndex(index)

    def _reload_instruments(self) -> None:
        """刷新设备锚点配置下拉框。"""

        current = self._anchor_combo.currentData()
        self._anchor_combo.blockSignals(True)
        self._anchor_combo.clear()
        self._anchor_combo.addItem("选择设备", "")
        for profile_id in self._vm.instruments():
            self._anchor_combo.addItem(profile_id, profile_id)
        index = self._anchor_combo.findData(current)
        if index >= 0:
            self._anchor_combo.setCurrentIndex(index)
        self._anchor_combo.blockSignals(False)

    def _refresh(self) -> None:
        """刷新模板表格，并尽量保住原来选中的那一行。"""

        selected = self._selected_identity()
        records = self._vm.templates(
            query=self._query.text(),
            status=str(self._status.currentData() or ""),
            source=str(self._source.currentData() or ""),
        )
        self._table.setRowCount(len(records))
        for row, record in enumerate(records):
            values = self._record_values(record)
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, record)
                self._table.setItem(row, column, item)
        for row, record in enumerate(records):
            if record.identity == selected:
                self._table.selectRow(row)
                break

    def _publish(self) -> None:
        """发布当前工作流为模板。"""

        workflow_id = self._workflow_combo.currentData()
        if not workflow_id:
            QMessageBox.warning(self, "无法发布", "请先保存工作流")
            return
        try:
            template_id, template_version = self._template_identity(str(workflow_id))
            existing = self._vm.find_template(template_id, template_version)
            if existing is not None:
                if self._is_cloud_created(existing):
                    QMessageBox.warning(
                        self,
                        "无法发布",
                        f"{template_id}@{template_version} 是云端创建的模板，不能用发布覆盖。\n"
                        "请换一个版本号或模板 ID。",
                    )
                    return
                choice = self._confirm_existing_template(template_id, template_version)
                if choice == "cancel":
                    return
                if choice == "new_version":
                    template_version = self._vm.next_template_version(template_id)
            record = self._vm.publish(
                str(workflow_id),
                template_id=template_id,
                template_version=template_version,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "发布失败", str(exc))
            return
        QMessageBox.information(
            self,
            "发布完成",
            f"{record.identity.template_id}@{record.identity.template_version}",
        )

    def _template_identity(self, workflow_id: str) -> tuple[str, str]:
        """返回发布页填写或自动生成的模板身份。

        Args:
            workflow_id: 当前要发布的工作流 ID。

        Returns:
            模板 ID 与模板版本。
        """

        template_id = self._template_id.text().strip() or workflow_id
        template_version = (
            self._template_version.text().strip() or DEFAULT_TEMPLATE_VERSION
        )
        return template_id, template_version

    def _confirm_existing_template(
        self,
        template_id: str,
        template_version: str,
    ) -> str:
        """确认已存在模板版本的处理方式。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            用户选择的处理方式。
        """

        msg = QMessageBox(self)
        msg.setWindowTitle("模板版本已存在")
        msg.setText(f"模板 {template_id}@{template_version} 已存在。")
        msg.setInformativeText("请选择覆盖当前版本，或自动发布为新版本。")
        overwrite_btn = msg.addButton("覆盖", QMessageBox.ButtonRole.AcceptRole)
        new_version_btn = msg.addButton("发布新版本", QMessageBox.ButtonRole.ActionRole)
        cancel_btn = msg.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(new_version_btn)
        msg.exec()
        clicked = msg.clickedButton()
        if clicked == overwrite_btn:
            return "overwrite"
        if clicked == new_version_btn:
            return "new_version"
        if clicked == cancel_btn:
            return "cancel"
        return "cancel"

    def _refresh_cloud(self) -> None:
        """同步云端模板，并把结果写在按钮旁边。"""

        try:
            stats = self._vm.refresh_cloud()
        except Exception as exc:  # noqa: BLE001 - 同步失败只提示，不影响本地模板
            self._set_sync_status(f"同步失败：{exc}", failed=True)
            return
        if not stats.cloud_available:
            self._set_sync_status("平台不可用，已保留本地模板", failed=True)
            return
        text = f"已同步云端 {stats.cloud_count} 个模板"
        if stats.failed_count:
            text += f"，{stats.failed_count} 个有问题"
        self._set_sync_status(text)

    def _set_sync_status(self, text: str, *, failed: bool = False) -> None:
        """更新同步结果提示。

        Args:
            text: 提示文本。
            failed: 是否为失败提示（显示为红色）。
        """

        self._sync_status.setText(text)
        self._sync_status.setStyleSheet("color: #B42318;" if failed else "")

    def _run_template(self) -> None:
        """运行选中的可运行模板。

        模板含运行时输入时先弹输入框；启动后切换到运行监控页。
        """

        record = self._selected_record()
        if record is None:
            QMessageBox.information(self, "运行模板", "请先选择模板版本")
            return
        try:
            workflow = self._vm.load_runnable_template(
                record.identity.template_id,
                record.identity.template_version,
            )
            runtime_inputs = None
            fields = self._vm.runtime_input_fields(workflow)
            if fields:
                dialog = RuntimeInputDialog(fields, self)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                runtime_inputs = dialog.values()
            self._vm.start_template_run(workflow, runtime_inputs)
        except Exception as exc:  # noqa: BLE001 - 模板不可运行时说明原因
            QMessageBox.critical(self, "无法运行", str(exc))
            return
        self.open_monitoring_requested.emit()

    def _delete(self) -> None:
        """删除选中的模板版本。

        能删的范围按来源决定：本地草稿只有本地可删；云端创建的模板只能移除本地副本，
        云端原件要在平台上删；本站发布的模板才提供「同时删除云端」。
        """

        record = self._selected_record()
        if record is None:
            QMessageBox.information(self, "删除模板", "请先选择模板版本")
            return
        identity = f"{record.identity.template_id}@{record.identity.template_version}"
        local_only = record.source == "local"
        owns_cloud = record.source == "smartaccess" or record.platform_source == "smartaccess"
        msg = QMessageBox(self)
        msg.setWindowTitle("删除模板")
        msg.setText(f"确认删除 {identity}？")
        cloud_btn = None
        if local_only:
            msg.setInformativeText("该模板只在本地，删除后不可恢复。")
            local_btn = msg.addButton("删除", QMessageBox.ButtonRole.DestructiveRole)
        elif owns_cloud:
            msg.setInformativeText("选择删除范围：")
            local_label = "移除本地副本" if record.source == "cloud" else "仅删除本地"
            local_btn = msg.addButton(local_label, QMessageBox.ButtonRole.AcceptRole)
            cloud_btn = msg.addButton("同时删除云端", QMessageBox.ButtonRole.DestructiveRole)
        else:
            msg.setInformativeText(
                "这是云端创建的模板，这里只能移除本地副本；云端原件请在平台上删除。"
            )
            local_btn = msg.addButton("移除本地副本", QMessageBox.ButtonRole.AcceptRole)
        cancel_btn = msg.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(cancel_btn)
        msg.exec()
        clicked = msg.clickedButton()
        if clicked is None or clicked == cancel_btn:
            return
        try:
            if cloud_btn is not None and clicked == cloud_btn:
                self._vm.delete_cloud_first(
                    record.identity.template_id,
                    record.identity.template_version,
                    force=True,
                )
            elif clicked == local_btn:
                self._vm.delete(
                    record.identity.template_id,
                    record.identity.template_version,
                    force=True,
                )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "删除失败", str(exc))

    def _selected_record(self) -> TemplateRecord | None:
        """返回当前选中的模板记录。"""

        row = self._table.currentRow()
        if row < 0:
            return None
        item = self._table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _selected_identity(self) -> TemplateIdentity | None:
        """返回当前选中行的模板身份；没有选中时返回 None。"""

        record = self._selected_record()
        return record.identity if record is not None else None

    @staticmethod
    def _is_cloud_created(record: TemplateRecord) -> bool:
        """判断记录是否为云端创建、本站没有原件的模板。

        Args:
            record: 模板记录。

        Returns:
            是云端创建的模板时返回 True。
        """

        return record.source == "cloud" and record.platform_source != "smartaccess"

    @staticmethod
    def _status_text(record: TemplateRecord) -> str:
        """返回模板的状态文案。

        云端模板按是否可在本机运行显示；其余沿用模板状态。

        Args:
            record: 模板记录。

        Returns:
            状态文案。
        """

        if record.source == "cloud":
            return "云端 · 可运行" if record.runnable else "云端 · 不可运行"
        return record.status.value

    @staticmethod
    def _record_values(record: TemplateRecord) -> tuple[str, ...]:
        """返回表格行字段。"""

        return (
            record.identity.template_id,
            record.identity.template_version,
            record.workflow_id,
            TemplatePage._status_text(record),
            record.anchor_profile,
            TemplatePage.SOURCE_LABELS.get(record.source, record.source),
            TemplatePage._format_published_at(record.published_at),
            record.error,
        )

    @staticmethod
    def _format_published_at(value: str) -> str:
        """将发布时间格式化为模板列表使用的简短显示文本。

        Args:
            value: 原始 ISO 格式发布时间。

        Returns:
            格式化后的 `YYYY-MM-DD HH:mm` 文本；无法解析时保留原值。
        """

        if not value:
            return ""
        try:
            return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return value
