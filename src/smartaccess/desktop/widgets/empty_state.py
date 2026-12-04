"""通用空状态：克制的图标、标题、说明与可选忙碌条。"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class EmptyState(QWidget):
    """内容为空时的占位；不展示空白表格。"""

    def __init__(self, title: str = "", hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EvoEmptyPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 24, 16, 24)
        layout.setSpacing(6)
        layout.addStretch(1)
        self._icon = QLabel("—", self)
        self._icon.setObjectName("EvoEmptyIcon")
        self._icon.setFixedSize(36, 36)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self._title = QLabel(title, self)
        self._title.setObjectName("EvoEmptyTitle")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        layout.addWidget(self._title)
        self._hint = QLabel(hint, self)
        self._hint.setObjectName("EvoEmptyHint")
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setWordWrap(True)
        self._hint.setMaximumWidth(420)
        self._hint.setMinimumHeight(54)
        self._hint.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout.addWidget(self._hint, 0, Qt.AlignmentFlag.AlignHCenter)
        self._action_callback: Callable[[], None] | None = None
        self._action = QPushButton(self)
        self._action.hide()
        self._action.clicked.connect(self._on_action)
        layout.addWidget(self._action, 0, Qt.AlignmentFlag.AlignHCenter)
        self._busy = QProgressBar(self)
        self._busy.setObjectName("EvoBusy")
        self._busy.setRange(0, 0)
        self._busy.setTextVisible(False)
        self._busy.setFixedWidth(160)
        self._busy.hide()
        layout.addWidget(self._busy, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        self.set_content(title, hint)

    def set_content(self, title: str, hint: str = "", *, icon: str = "—") -> None:
        self._icon.setText(icon)
        self._title.setText(title)
        self._hint.setText(hint)
        self._hint.setVisible(bool(hint))

    def set_action(
        self,
        text: str,
        callback: Callable[[], None],
        *,
        primary: bool = True,
    ) -> None:
        """给空状态一个明确的下一步动作。"""

        self._action_callback = callback
        self._action.setText(text)
        self._action.setObjectName("" if primary else "Secondary")
        self._action.show()

    def clear_action(self) -> None:
        """移除空状态动作。"""

        self._action_callback = None
        self._action.hide()

    def _on_action(self) -> None:
        if self._action_callback is not None:
            self._action_callback()

    def set_busy(self, busy: bool) -> None:
        self._busy.setVisible(busy)
