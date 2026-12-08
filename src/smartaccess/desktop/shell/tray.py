"""系统托盘控制器。"""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from smartaccess import APP_NAME
from smartaccess.data_collection.controller import CollectionRuntimeStatus
from smartaccess.desktop.pages.data_collection_page import COLLECTION_STATE_LABELS
from smartaccess.runtime.domain.run_session import RunSession, RunSessionStatus

_RUN_LABELS = {
    RunSessionStatus.BLOCKED: "等待确认",
    RunSessionStatus.STOPPING: "停止中",
    RunSessionStatus.RUNNING: "运行中",
    RunSessionStatus.READY: "待运行",
    RunSessionStatus.CREATED: "待运行",
}


class TrayController(QObject):
    """管理系统托盘图标、右键菜单和气泡通知。

    主窗口关闭时最小化到托盘，云端远程任务与数据采集监听
    可以在后台继续运行。
    """

    restore_requested = pyqtSignal()
    quit_requested = pyqtSignal()
    monitoring_requested = pyqtSignal()
    collection_requested = pyqtSignal()

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        """初始化托盘控制器。

        Args:
            icon: 托盘图标。
            parent: 父级对象。
        """

        super().__init__(parent)
        self._available = QSystemTrayIcon.isSystemTrayAvailable()
        self._tray = QSystemTrayIcon(icon, self)
        self._menu = QMenu()
        self._workflow_status = self._menu.addAction("工作流 · 空闲")
        self._workflow_status.setEnabled(False)
        self._collection_status = self._menu.addAction("采集 · 已停止")
        self._collection_status.setEnabled(False)
        self._menu.addSeparator()
        show_action = self._menu.addAction("显示主界面")
        show_action.triggered.connect(self.restore_requested.emit)
        monitor_action = self._menu.addAction("打开运行监控")
        monitor_action.triggered.connect(self.monitoring_requested.emit)
        collection_action = self._menu.addAction("打开数据采集")
        collection_action.triggered.connect(self.collection_requested.emit)
        self._menu.addSeparator()
        quit_action = self._menu.addAction("退出")
        quit_action.triggered.connect(self.quit_requested.emit)
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)
        self._tray.messageClicked.connect(self.restore_requested.emit)
        self._update_tooltip()
        if self._available:
            self._tray.show()

    def update_workflows(self, sessions: list[RunSession]) -> None:
        active = [session for session in sessions if session.status in _RUN_LABELS]
        text = "工作流 · 空闲"
        if active:
            priority = tuple(_RUN_LABELS)
            # For equal priority, show the newest session.
            session = min(reversed(active), key=lambda run: priority.index(run.status))
            name = " ".join((session.workflow_name or session.workflow_id).split())
            name = name if len(name) <= 24 else f"{name[:23]}…"
            text = f"工作流 · {_RUN_LABELS[session.status]} · {name}"
            if len(active) > 1:
                text += f" +{len(active) - 1}"
        if text != self._workflow_status.text():
            self._workflow_status.setText(text)
            self._update_tooltip()

    def update_collection(self, status: CollectionRuntimeStatus) -> None:
        state = "监听中" if status.state == "running" else COLLECTION_STATE_LABELS.get(status.state, status.state)
        text = f"采集 · {state} · 待上传 {status.queue_counts.get('pending', 0)}"
        retrying = status.queue_counts.get("failed", 0)
        exhausted = status.queue_counts.get("exhausted", 0)
        if retrying:
            text += f" · 待重试 {retrying}"
        if exhausted:
            text += f" · 终止失败 {exhausted}"
        if text != self._collection_status.text():
            self._collection_status.setText(text)
            self._update_tooltip()

    def _update_tooltip(self) -> None:
        self._tray.setToolTip(f"{APP_NAME}\n{self._workflow_status.text()}\n{self._collection_status.text()}")

    @property
    def available(self) -> bool:
        """返回系统托盘是否可用。"""

        return self._available

    def show_message(
        self,
        title: str,
        message: str,
        kind: QSystemTrayIcon.MessageIcon = (
            QSystemTrayIcon.MessageIcon.Information
        ),
    ) -> None:
        """显示托盘气泡通知。

        Args:
            title: 通知标题。
            message: 通知正文。
            kind: 通知图标类型。
        """

        if self._available:
            self._tray.showMessage(title, message, kind, 5000)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """单击或双击托盘图标时请求还原主窗口。

        Args:
            reason: 托盘图标激活原因。
        """

        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.restore_requested.emit()
