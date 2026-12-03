"""通用空状态：克制的图标、标题、说明与可选忙碌条。"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QProgressBar, QSizePolicy, QVBoxLayout, QWidget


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

    def set_busy(self, busy: bool) -> None:
        self._busy.setVisible(busy)
