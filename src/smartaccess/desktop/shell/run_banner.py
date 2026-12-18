"""自动化执行期间的置顶悬浮提示条。"""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QMouseEvent
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

# 阻塞原因最多展示的字符数，避免设备弹窗原文把悬浮条撑得过宽。
_REASON_MAX_CHARS = 80

# 与 frontend/src/styles/tokens.css 保持一致
_SURFACE = "#ffffff"
_BORDER = "#e5e5e7"
_TEXT = "#18181b"
_MUTED = "#6b6b74"
_ACCENT = "#2563eb"
_DANGER = "#dc2626"


@dataclass
class _RunningItem:
    """一个运行会话在悬浮条上的展示状态。"""

    workflow_label: str
    step_text: str = ""
    blocked_reason: str | None = None


class RunBanner(QWidget):
    """屏幕顶部居中的置顶窄条，提示当前有自动化操作正在执行。

    本地发起和云端下发的运行都会显示。不抢焦点，避免干扰正在被自动化的
    目标窗口；主窗口最小化或缩到托盘时仍然可见。点击悬浮条请求显示主窗口。
    样式对齐 Web 界面：白底细边框圆角，左侧状态色点，等待人工确认时转为红色调。
    """

    clicked = pyqtSignal()

    def __init__(self, screen_anchor: QWidget | None = None) -> None:
        """初始化悬浮条。

        Args:
            screen_anchor: 用于确定所在屏幕的参考窗口，通常是主窗口；
                不作为 Qt 父对象，以免主窗口最小化时悬浮条被一并隐藏。
        """
        # 不设 Qt 父对象：Tool 窗口若挂在主窗口下，主窗口最小化时会被一并隐藏。
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setObjectName("RunBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._screen_anchor = screen_anchor
        self._items: dict[str, _RunningItem] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 16, 8)
        layout.setSpacing(10)
        self._dot = QLabel()
        self._dot.setFixedSize(8, 8)
        layout.addWidget(self._dot)
        self._label = QLabel()
        self._label.setStyleSheet(f"color:{_TEXT};font-size:13px;font-weight:500;background:transparent;")
        layout.addWidget(self._label)
        self._detail = QLabel()
        self._detail.setStyleSheet(f"color:{_MUTED};font-size:12px;background:transparent;")
        layout.addWidget(self._detail)
        self.setToolTip("SmartAccess 正在控制鼠标键盘执行自动化，点击查看运行监控")

    def set_running(self, session_id: str, workflow_label: str, step_text: str) -> None:
        """登记或更新一个正在执行的会话并刷新显示。

        Args:
            session_id: 运行会话 ID。
            workflow_label: 工作流展示名称。
            step_text: 当前步骤描述，如「第 3/7 步 点击 submit_button」。
        """
        previous = self._items.get(session_id)
        self._items[session_id] = _RunningItem(
            workflow_label=workflow_label,
            step_text=step_text,
            blocked_reason=previous.blocked_reason if previous else None,
        )
        self._refresh()

    def set_blocked(self, session_id: str, reason: str | None) -> None:
        """把会话标记为等待人工确认。

        Args:
            session_id: 运行会话 ID。
            reason: 阻塞原因，用于展示。
        """
        item = self._items.get(session_id)
        if item is None:
            return
        item.blocked_reason = reason or ""
        self._refresh()

    def clear_blocked(self, session_id: str) -> None:
        """会话从人工确认恢复为继续执行。

        Args:
            session_id: 运行会话 ID。
        """
        item = self._items.get(session_id)
        if item is None or item.blocked_reason is None:
            return
        item.blocked_reason = None
        self._refresh()

    def remove(self, session_id: str) -> None:
        """会话结束后移除；没有运行中的会话时隐藏悬浮条。

        Args:
            session_id: 运行会话 ID。
        """
        if session_id not in self._items:
            return
        self._items.pop(session_id, None)
        self._refresh()

    def session_ids(self) -> set[str]:
        """返回当前显示的会话 ID 集合（供测试与诊断）。"""
        return set(self._items)

    def is_blocked(self) -> bool:
        """是否有会话处于等待人工确认状态。"""
        return any(item.blocked_reason for item in self._items.values())

    def _refresh(self) -> None:
        """按当前登记的会话重新生成文案与样式，并显示或隐藏。"""
        if not self._items:
            self.hide()
            return
        blocked = any(item.blocked_reason for item in self._items.values())
        self.setProperty("blocked", blocked)
        head, detail = self._render()
        self._label.setText(head)
        self._detail.setText(detail)
        border, dot = (_DANGER, _DANGER) if blocked else (_BORDER, _ACCENT)
        self.setStyleSheet(f"QWidget#RunBanner{{background:{_SURFACE};border:1px solid {border};border-radius:8px;}}")
        self._dot.setStyleSheet(f"background:{dot};border-radius:4px;")
        self.adjustSize()
        self._place_top_center()
        if not self.isVisible():
            self.show()
        self.update()

    def _render(self) -> tuple[str, str]:
        """生成悬浮条的标题与说明。

        Returns:
            (标题, 说明)。有会话等待人工确认时优先提示确认；单个会话显示工作流与步骤详情，
            多个会话显示数量和名称。
        """
        items = list(self._items.values())
        for item in items:
            if item.blocked_reason:
                reason = item.blocked_reason
                if len(reason) > _REASON_MAX_CHARS:
                    reason = reason[:_REASON_MAX_CHARS] + "…"
                return f"等待人工确认 · {item.workflow_label}", reason
        if len(items) == 1:
            item = items[0]
            return f"正在执行自动化 · {item.workflow_label}", item.step_text
        names = "、".join(item.workflow_label for item in items)
        return f"正在执行自动化 · {len(items)} 个运行", names

    def _place_top_center(self) -> None:
        """把悬浮条放到参考窗口所在屏幕可用区域的顶部居中。"""
        screen = None
        if self._screen_anchor is not None:
            handle = self._screen_anchor.windowHandle()
            screen = handle.screen() if handle is not None else None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geometry = screen.availableGeometry()
        self.move(
            geometry.x() + (geometry.width() - self.width()) // 2,
            geometry.y() + 8,
        )

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """点击悬浮条时请求显示主窗口，自身不夺取焦点。"""
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)
