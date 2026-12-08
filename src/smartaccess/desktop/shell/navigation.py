"""Animate the selection behind the standard sidebar list items."""

from PyQt6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QListWidget

from smartaccess.desktop.shell.theme import PRIMARY, PRIMARY_SOFT


class NavigationList(QListWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("NavList")
        self._selection_top: int | None = None
        self._slide = QVariantAnimation(
            self, duration=200, easingCurve=QEasingCurve.Type.OutCubic,
        )
        self._slide.valueChanged.connect(self._move_selection)
        self.currentRowChanged.connect(self._select_row)

    def _select_row(self, row: int) -> None:
        self._slide.stop()
        item = self.item(row) if row >= 0 else None
        if item is None:
            self._selection_top = None
            self.viewport().update()
            return
        target = self.visualItemRect(item).top() + self.verticalOffset()
        if self._selection_top is None or not self.isVisible() or self._selection_top == target:
            self._move_selection(target)
            return
        self._slide.setStartValue(self._selection_top)
        self._slide.setEndValue(target)
        self._slide.start()

    def _move_selection(self, top: int) -> None:
        self._selection_top = top
        self.viewport().update()

    def paintEvent(self, event) -> None:  # noqa: N802
        item = self.currentItem()
        if item is not None and item.isSelected():
            rect = QRectF(self.visualItemRect(item))
            if self._slide.state() == QVariantAnimation.State.Running and self._selection_top is not None:
                rect.moveTop(self._selection_top - self.verticalOffset())
            rect.adjust(0, 2, 0, -2)
            painter = QPainter(self.viewport())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(PRIMARY_SOFT))
            painter.drawRoundedRect(rect, 8, 8)
            painter.setBrush(QColor(PRIMARY))
            painter.drawRoundedRect(QRectF(rect.left() + 2, rect.top() + 9, 3, rect.height() - 18), 1.5, 1.5)
            painter.end()
        super().paintEvent(event)
