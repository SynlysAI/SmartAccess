"""原生置顶弹窗：主窗口缩到托盘时代替网页提醒，样式对齐 Web 界面的设计 token。"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

# 与 frontend/src/styles/tokens.css 保持一致
SURFACE = "#ffffff"
BORDER = "#e5e5e7"
TEXT = "#18181b"
TEXT_MUTED = "#6b6b74"
ACCENT = "#2563eb"
ACCENT_SOFT = "#eff6ff"
WARNING = "#c77900"
WARNING_SOFT = "#fffbeb"
DANGER = "#dc2626"
DANGER_SOFT = "#fef2f2"

# 图标色调 → (符号, 前景, 底色)
_TONES: dict[str, tuple[str, str, str]] = {
    "question": ("?", ACCENT, ACCENT_SOFT),
    "critical": ("!", DANGER, DANGER_SOFT),
    "warning": ("!", WARNING, WARNING_SOFT),
    "info": ("i", ACCENT, ACCENT_SOFT),
}


def _button_style(role: str) -> str:
    """生成按钮样式（含悬停态）。

    Args:
        role: primary / danger / default。

    Returns:
        QSS 片段。
    """
    base = "border-radius:6px;padding:0 14px;font-size:13px;font-weight:500;"
    if role == "primary":
        return (
            f"QPushButton{{background:{TEXT};color:#ffffff;border:1px solid {TEXT};{base}}}"
            f"QPushButton:hover{{background:#27272a;border-color:#27272a;}}"
        )
    if role == "danger":
        return (
            f"QPushButton{{background:{DANGER};color:#ffffff;border:1px solid {DANGER};{base}}}"
            f"QPushButton:hover{{background:#b91c1c;border-color:#b91c1c;}}"
        )
    return (
        f"QPushButton{{background:{SURFACE};color:{TEXT};border:1px solid {BORDER};{base}}}"
        f"QPushButton:hover{{background:#f4f4f5;border-color:#d4d4d8;}}"
        f"QPushButton:disabled{{color:{TEXT_MUTED};}}"
    )


class TokenDialog(QDialog):
    """Web 风格的原生对话框：标题 16px/600、可选中文本、黑底主按钮与描边次按钮。

    回车触发默认按钮，Esc 触发取消按钮（与旧 QMessageBox 行为一致）。
    """

    def __init__(
        self,
        parent: QWidget | None,
        *,
        title: str,
        message: str,
        tone: str = "info",
        buttons: list[tuple[str, str]],
        default_index: int = 0,
        cancel_index: int | None = None,
    ) -> None:
        """初始化对话框。

        Args:
            parent: 父窗口。
            title: 标题。
            message: 正文，可多行。
            tone: 图标色调：question / critical / warning / info。
            buttons: 按钮列表，每项为 (文本, 角色)，角色为 primary / default / danger。
            default_index: 回车默认触发的按钮下标。
            cancel_index: Esc 触发的按钮下标；为空时取 default_index。
        """
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(420)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.clicked_index: int | None = None
        self._default_index = default_index
        self._cancel_index = cancel_index if cancel_index is not None else default_index
        self._buttons: list[QPushButton] = []

        symbol, color, soft = _TONES.get(tone, _TONES["info"])
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(12)
        icon = QLabel(symbol)
        icon.setFixedSize(32, 32)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet(f"background:{soft};color:{color};border-radius:16px;font-weight:700;font-size:15px;")
        head.addWidget(icon)
        title_label = QLabel(title)
        title_label.setStyleSheet(f"color:{TEXT};font-size:16px;font-weight:600;")
        title_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        head.addWidget(title_label, 1)
        root.addLayout(head)

        body = QLabel(message)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setStyleSheet(f"color:{TEXT_MUTED};font-size:13px;")
        root.addWidget(body)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        for index, (text, role) in enumerate(buttons):
            actions.addWidget(self._make_button(text, role, index))
        root.addLayout(actions)

    def _make_button(self, text: str, role: str, index: int) -> QPushButton:
        """创建一个按钮。"""
        button = QPushButton(text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFixedHeight(32)
        button.setMinimumWidth(84)
        button.setStyleSheet(_button_style(role))
        button.clicked.connect(lambda _=False, i=index: self._choose(i))
        self._buttons.append(button)
        return button

    def _choose(self, index: int) -> None:
        """记录所选按钮并关闭。"""
        self.clicked_index = index
        self.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """回车触发默认按钮，Esc 触发取消按钮。"""
        if event.key() == Qt.Key.Key_Escape:
            self._choose(self._cancel_index)
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._default_index < len(self._buttons):
            self._choose(self._default_index)
            return
        super().keyPressEvent(event)

    def run(self) -> int:
        """显示、置顶并进入模态循环；返回所选按钮下标。"""
        if self._default_index < len(self._buttons):
            self._buttons[self._default_index].setFocus()
        self.show()
        self.raise_()
        self.activateWindow()
        self.exec()
        return self.clicked_index if self.clicked_index is not None else self._cancel_index


def ask_confirmation(parent: QWidget | None, reason: str) -> bool:
    """需要人工确认的置顶对话框；默认「保持阻塞」，与旧版一致。

    Args:
        parent: 父窗口。
        reason: 阻塞原因。

    Returns:
        用户选择「确认继续」为 True。
    """
    dialog = TokenDialog(
        parent,
        title="需要人工确认",
        message=f"{reason}\n\n确认后继续运行，取消后工作流保持阻塞。",
        tone="question",
        buttons=[("保持阻塞", "default"), ("确认继续", "primary")],
        default_index=1,
        cancel_index=0,
    )
    return dialog.run() == 1


def notify_run_failed(parent: QWidget | None, workflow: str, step: str, reason: str) -> bool:
    """运行失败的置顶提醒。

    Args:
        parent: 父窗口。
        workflow: 工作流 ID。
        step: 失败步骤。
        reason: 失败原因。

    Returns:
        用户选择「查看运行日志」为 True。
    """
    dialog = TokenDialog(
        parent,
        title="运行失败",
        message=f"工作流 {workflow} 运行失败。\n\n失败步骤：{step}\n原因：{reason}",
        tone="critical",
        buttons=[("关闭", "default"), ("查看运行日志", "primary")],
        default_index=1,
        cancel_index=0,
    )
    return dialog.run() == 1


def confirm_quit(parent: QWidget | None, reasons: list[str]) -> bool:
    """退出确认。

    Args:
        parent: 父窗口。
        reasons: 退出会中断的事项说明。

    Returns:
        用户选择「退出」为 True。
    """
    if reasons:
        message = "退出后以下事项将被中断：\n\n" + "\n".join(f"· {item}" for item in reasons)
    else:
        message = "确定退出吗？"
    dialog = TokenDialog(
        parent,
        title="退出确认",
        message=message,
        tone="warning",
        buttons=[("取消", "default"), ("退出", "danger")],
        default_index=1,
        cancel_index=0,
    )
    return dialog.run() == 1
