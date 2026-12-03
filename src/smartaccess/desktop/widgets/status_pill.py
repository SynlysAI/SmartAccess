"""桌面端统一的状态徽标（顶栏、设置页、能力详情共用）。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QLabel, QWidget

#: 业务状态 → QSS ``state`` 属性。running/active 绿、error 红、draft/warning 琥珀，其余中性。
_STATE_BY_KIND: dict[str, str] = {
    "running": "running",
    "active": "running",
    "ok": "running",
    "error": "error",
    "failed": "error",
    "draft": "warning",
    "warning": "warning",
    "info": "info",
}


def pill_state(kind: str | None) -> str:
    """把业务状态映射为 QSS 状态属性。"""

    return _STATE_BY_KIND.get((kind or "").lower(), "neutral")


class StatusPill(QLabel):
    """可点击的圆角状态徽标；颜色由 ``state`` 属性决定，文案由调用方给出。"""

    clicked = pyqtSignal()

    def __init__(
        self,
        text: str = "",
        parent: QWidget | None = None,
        *,
        clickable: bool = True,
        compact: bool = False,
    ) -> None:
        super().__init__(text, parent)
        self.setObjectName("StatusPill")
        self.setProperty("state", "neutral")
        self.setProperty("compact", "true" if compact else "false")
        self._clickable = clickable
        self.setCursor(
            Qt.CursorShape.PointingHandCursor if clickable else Qt.CursorShape.ArrowCursor
        )
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_state(self, text: str, kind: str | None) -> None:
        """更新文案与状态并重新套用样式。"""

        self.setText(text)
        self.setProperty("state", pill_state(kind))
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, event) -> None:
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)
