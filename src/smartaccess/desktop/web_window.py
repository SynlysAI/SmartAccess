"""Web UI 承载窗口：标题栏 + QWebEngineView + 托盘 + 悬浮条 + 置顶提醒。"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QEvent, QTimer, QUrl, Qt, pyqtSignal
from PyQt6.QtWebEngineCore import QWebEnginePage
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QApplication, QMainWindow

from smartaccess import APP_NAME, VERSION_DISPLAY
from smartaccess.desktop import native_dialogs
from smartaccess.desktop.event_relay import EventRelay
from smartaccess.desktop.shell.run_banner import RunBanner
from smartaccess.desktop.shell.tray import TrayController
from smartaccess.runtime.confirmation import ConfirmationBroker, PendingConfirmation
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.events.bus import RuntimeEvent
from smartaccess.shared.events.runtime import RuntimeEventName
from smartaccess.shared.logging import get_logger

_TERMINAL_EVENT_NAMES = {
    RuntimeEventName.RUN_COMPLETED,
    RuntimeEventName.RUN_FAILED,
    RuntimeEventName.RUN_CANCELLED,
}
_ACTIVE_STATUSES = {"created", "ready", "running", "blocked", "stopping"}


class WebWindow(QMainWindow):
    """承载 Web 前端的主窗口。"""

    # 确认请求来自运行线程，必须经信号切回 Qt 主线程才能弹窗
    _confirmation_requested = pyqtSignal(object)
    _confirmation_resolved = pyqtSignal(object)

    def __init__(
        self,
        settings: AppSettings,
        facade,
        broker: ConfirmationBroker,
        shell,
        url: str,
        parent=None,
    ) -> None:
        """初始化窗口。

        Args:
            settings: 应用配置。
            facade: 运行时门面；网页化登录未完成时为空，登录后经 attach_runtime 补上。
            broker: 人工确认中枢。
            shell: 原生壳桥接。
            url: 前端页面地址。
            parent: 可选父窗口。
        """

        super().__init__(parent)
        self._settings = settings
        self._facade = facade
        self._broker = broker
        self._base_url = url
        self._logger = get_logger()
        self._state_path = (
            Path(settings.workspace_dir) / "app_state" / "window_state.json"
        )
        self._run_started_at: dict[str, datetime] = {}
        self._quitting = False
        self._quit_confirming = False
        self._tray_hint_shown = False
        self._is_collecting: Callable[[], bool] | None = None
        # 当前显示中的原生确认框及其对应请求： (dialog, session_id, step_id)
        self._confirm_dialog: tuple[object, str, str] | None = None

        self.setWindowTitle(f"{APP_NAME} {VERSION_DISPLAY}")
        self._pending_login = facade is None
        if self._pending_login:
            # 登录前只显示登录卡片大小，成功后再展开主窗口。
            self.setFixedSize(460, 560)
        else:
            self.setMinimumSize(800, 500)
        self._view = QWebEngineView(self)
        # 隐藏内嵌浏览器的默认菜单，页面仍可处理自己的右键事件。
        self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._view.setPage(_SameOriginPage(url, self._view))
        self.setCentralWidget(self._view)
        if not self._pending_login:
            self._restore_window_state()
        self._build_tray()
        self._run_banner = RunBanner(screen_anchor=self)
        self._run_banner.clicked.connect(self._open_run_monitor)
        self._relay = EventRelay(self)
        self._relay.event_received.connect(self._on_runtime_event)
        if facade is not None:
            self._relay.attach(facade.subscribe)
        self._confirmation_requested.connect(self._ask_confirmation)
        self._confirmation_resolved.connect(self._dismiss_confirm_dialog)
        self._unsubscribe_confirm = broker.subscribe(self._on_confirmation_change)
        self._view.load(QUrl(url))
        self._logger.info("Web 主窗口初始化完成: %s", url)

    # ---- 对外接口（供 QtShellBridge 与 run_app 调用）----
    @property
    def run_banner(self) -> RunBanner:
        """执行悬浮条。"""

        return self._run_banner

    def attach_runtime(self, facade) -> None:
        """网页化登录成功后挂上门面并订阅运行事件。

        Args:
            facade: 运行时门面。
        """

        self._facade = facade
        self._relay.attach(facade.subscribe)

    def tray_available(self) -> bool:
        """托盘是否可用。"""

        return self._tray is not None

    def request_hide_to_tray(self) -> None:
        """隐藏到系统托盘。"""

        if self._tray is None:
            return
        self._save_window_state()
        self.hide()
        if not self._tray_hint_shown:
            self._tray.show_message(
                APP_NAME, "SmartAccess 已最小化到系统托盘，点击托盘图标可还原。"
            )
            self._tray_hint_shown = True

    def request_activate(self) -> None:
        """还原并前置主窗口。"""

        self.show_and_activate()

    def show_and_activate(self) -> None:
        """还原并前置主窗口。"""

        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def request_quit(self, force: bool = False) -> None:
        """统一退出入口：有活跃任务时先确认；force 为 True 时跳过确认（自动更新安装后使用）。

        Args:
            force: 是否跳过活跃任务确认。
        """

        if self._quitting:
            return
        if not self._quit_confirming:
            self._quit_confirming = True
            QTimer.singleShot(0, lambda: self._confirm_quit(force))

    def set_collecting_probe(self, probe: Callable[[], bool] | None) -> None:
        """注入「数据采集是否运行中」的探测函数，供退出确认使用。

        Args:
            probe: 返回采集器是否运行的回调；为 None 时视为未运行。
        """

        self._is_collecting = probe

    def navigate_monitoring(self, session_id: str | None = None) -> None:
        """让前端切到运行监控页。"""

        path = "/monitoring" + (f"/{session_id}" if session_id else "")
        self.navigate(path)

    def navigate_settings(self) -> None:
        """让前端切到系统设置页。"""

        self.navigate("/settings/basic")

    def navigate(self, path: str) -> None:
        """通过页面内自定义事件通知前端切换路由。"""

        script = (
            "window.dispatchEvent(new CustomEvent('smartaccess:navigate', "
            f"{{detail: {{path: {json.dumps(path)}}}}}));"
        )
        self._view.page().runJavaScript(script, None)

    def shutdown(self) -> None:
        """释放订阅并关闭悬浮条。"""

        self._unsubscribe_confirm()
        self._relay.close()
        self._run_banner.close()

    # ---- 事件处理 ----
    def closeEvent(self, event) -> None:  # noqa: N802
        """关闭按钮走退出确认；真正退出前保存窗口状态。"""

        if not self._quitting:
            event.ignore()
            self.request_quit()
            return
        if not self._pending_login:
            self._save_window_state()
        self.shutdown()
        super().closeEvent(event)
        QApplication.quit()

    def _on_confirmation_change(self, pending: PendingConfirmation, kind: str, confirmed) -> None:
        """确认请求出现时弹置顶原生对话框；网页已回应时关掉滞留的原生框（回应经 broker）。

        本方法在运行线程被调用；PyQt 对非 QObject 绑定方法的 singleShot 回调不会跨线程派发，
        因此必须用信号把请求切回 Qt 主线程。
        """

        if kind == "pending":
            self._confirmation_requested.emit(pending)
        elif kind == "resolved":
            self._confirmation_resolved.emit(pending)

    def _ask_confirmation(self, pending: PendingConfirmation) -> None:
        if pending not in self._broker.pending():
            return
        # 同一请求已有原生框在显示时不重复弹
        if self._confirm_dialog is not None:
            return
        self.show_and_activate()
        dialog = native_dialogs.TokenDialog(
            self,
            title="需要人工确认",
            message=f"{pending.reason}\n\n确认后继续运行，取消后工作流保持阻塞。",
            tone="question",
            buttons=[("保持阻塞", "default"), ("确认继续", "primary")],
            default_index=1,
            cancel_index=0,
        )
        self._confirm_dialog = (dialog, pending.session_id, pending.step_id)
        dialog.finished.connect(self._on_confirm_dialog_finished)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _on_confirm_dialog_finished(self, _result: int = 0) -> None:
        """原生确认框关闭：把所选结果交给 broker（网页已回应时不重复提交）。"""
        entry = self._confirm_dialog
        self._confirm_dialog = None
        if entry is None:
            return
        dialog, session_id, step_id = entry
        if (session_id, step_id) not in {(p.session_id, p.step_id) for p in self._broker.pending()}:
            return
        self._broker.resolve(session_id, step_id, dialog.clicked_index == 1)

    def _dismiss_confirm_dialog(self, pending: PendingConfirmation) -> None:
        """网页已回应同一请求时关闭原生框，避免滞留（台账 M15）。

        先清掉记录再关窗：finished 回调发现记录为空就不会向 broker 重复提交。
        """
        entry = self._confirm_dialog
        if entry is None:
            return
        dialog, session_id, step_id = entry
        if (session_id, step_id) == (pending.session_id, pending.step_id):
            self._confirm_dialog = None
            dialog.reject()

    def _confirm_quit(self, force: bool = False) -> None:
        self._quit_confirming = False
        reasons = [] if force else self._active_reasons()
        if reasons and not native_dialogs.confirm_quit(self, reasons):
            return
        self._quitting = True
        self._broker.resolve_all(False)
        self.close()
        QApplication.quit()

    def _active_reasons(self) -> list[str]:
        reasons: list[str] = []
        active = [
            session
            for session in self._facade.list_sessions()
            if session.status.value in _ACTIVE_STATUSES
        ]
        if active:
            reasons.append(f"{len(active)} 个正在运行或等待确认的会话")
        if self._is_collecting is not None and self._is_collecting():
            reasons.append("数据采集监听正在运行")
        return reasons

    def _on_runtime_event(self, event: RuntimeEvent) -> None:
        session_id = event.session_id
        if not session_id:
            return
        self._update_run_banner(event, session_id)
        if event.name == RuntimeEventName.RUN_STARTED:
            self._run_started_at[session_id] = event.timestamp
            return
        if event.name not in _TERMINAL_EVENT_NAMES:
            return
        started = self._run_started_at.pop(session_id, None)
        session = self._facade.get_session(session_id)
        if session is None or session.trigger_source != "local":
            return
        elapsed = _format_elapsed(started, event.timestamp)
        if event.name == RuntimeEventName.RUN_FAILED:
            self._notify_run_failed(event, session, elapsed)
        else:
            self._notify_run_finished(event, session, elapsed)

    def _update_run_banner(self, event: RuntimeEvent, session_id: str) -> None:
        banner = self._run_banner
        if event.name == RuntimeEventName.RUN_STARTED:
            banner.set_running(session_id, self._workflow_label(session_id), "")
        elif event.name == RuntimeEventName.RUN_STEP_STARTED:
            banner.set_running(
                session_id, self._workflow_label(session_id), self._step_text(session_id, event)
            )
        elif event.name == RuntimeEventName.RUN_BLOCKED:
            payload = event.payload
            banner.set_blocked(
                session_id, str(payload.get("reason") or payload.get("detail") or "")
            )
        elif event.name == RuntimeEventName.RUN_RECOVERED:
            banner.clear_blocked(session_id)
        elif event.name in _TERMINAL_EVENT_NAMES:
            banner.remove(session_id)

    def _workflow_label(self, session_id: str) -> str:
        session = self._facade.get_session(session_id)
        if session is not None:
            return session.workflow_name or session.workflow_id
        return session_id[:8]

    def _step_text(self, session_id: str, event: RuntimeEvent) -> str:
        step_id = str(event.payload.get("step_id") or "")
        action = str(event.payload.get("action") or "")
        prefix = ""
        session = self._facade.get_session(session_id)
        if session is not None and session.steps:
            for index, step in enumerate(session.steps, start=1):
                if step.step_id == step_id:
                    prefix = f"第 {index}/{len(session.steps)} 步 "
                    break
        detail = " ".join(part for part in (action, step_id) if part)
        return f"{prefix}{detail}" if detail else prefix.rstrip()

    def _open_run_monitor(self) -> None:
        self.show_and_activate()
        self.navigate_monitoring()

    def _notify_run_finished(self, event, session, elapsed: str) -> None:
        label = "运行完成" if event.name == RuntimeEventName.RUN_COMPLETED else "运行已取消"
        QApplication.alert(self)
        if self._tray is not None:
            self._tray.show_message(
                f"{label}: {session.workflow_id}",
                f"耗时 {elapsed}\n会话: {session.session_id}",
            )

    def _notify_run_failed(self, event, session, elapsed: str) -> None:
        payload = event.payload
        error = str(payload.get("error") or payload.get("detail") or "-")
        step_id = str(payload.get("step_id") or "-")
        QApplication.alert(self)
        self.show_and_activate()
        if native_dialogs.notify_run_failed(
            self,
            session.workflow_id,
            f"{step_id}（耗时 {elapsed}，会话 {session.session_id}）",
            error,
        ):
            self.navigate_monitoring(session.session_id)

    # ---- 托盘 / 状态 ----
    def _build_tray(self) -> None:
        self._tray = TrayController(self.windowIcon(), self)
        if not self._tray.available:
            self._tray = None
            return
        self._tray.restore_requested.connect(self.show_and_activate)
        self._tray.quit_requested.connect(self.request_quit)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.WindowStateChange
            and not self.isMinimized()
            and not self._pending_login
        ):
            self._save_window_state()

    def expand_after_login(self) -> None:
        """登录成功后解除固定尺寸并恢复主窗口大小。"""

        if not self._pending_login:
            return
        self._pending_login = False
        self.setMinimumSize(800, 500)
        self.setMaximumSize(16777215, 16777215)
        self._restore_window_state()
        self.show_and_activate()

    def _restore_window_state(self) -> None:
        default = (1440, 900)
        if not self._state_path.exists():
            self.resize(*default)
            return
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.resize(*default)
            return
        self.resize(
            max(960, int(data.get("width", default[0]))),
            max(680, int(data.get("height", default[1]))),
        )
        if data.get("maximized"):
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)

    def _save_window_state(self) -> None:
        self._state_path.parent.mkdir(parents=True, exist_ok=True)
        if self.isMinimized():
            return
        self._state_path.write_text(
            json.dumps(
                {
                    "width": self.width(),
                    "height": self.height(),
                    "maximized": bool(
                        self.windowState() & Qt.WindowState.WindowMaximized
                    ),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


class _SameOriginPage(QWebEnginePage):
    """只允许加载同源页面，拒绝新窗口与外部导航。"""

    def __init__(self, base_url: str, parent=None) -> None:
        """初始化页面。

        Args:
            base_url: 前端页面地址（http://127.0.0.1:port/）。
            parent: 父对象。
        """

        super().__init__(parent)
        self._prefix = base_url.rstrip("/")

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):  # noqa: N802, ANN001
        """只接受同源、data: 与 about: 导航。"""

        text = url.toString()
        return text.startswith(self._prefix) or text.startswith(("data:", "about:"))

    def createWindow(self, window_type):  # noqa: N802, ANN001
        """页面请求新窗口时一律拒绝。"""

        return None


def _format_elapsed(started: datetime | None, ended: datetime) -> str:
    if started is None:
        return "-"
    seconds = max(0, int((ended - started).total_seconds()))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}小时{minutes}分{secs}秒"
    if minutes:
        return f"{minutes}分{secs}秒"
    return f"{secs}秒"
