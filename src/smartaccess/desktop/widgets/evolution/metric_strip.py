"""评测指标带：4 / 2 / 1 列响应式重排，基线 → 候选 + 百分点 + p 值解释。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.viewmodels.evolution_vm import MetricTile
from smartaccess.desktop.widgets.empty_state import EmptyState


class MetricTileWidget(QFrame):
    """单个指标格；由外层指标带统一提供背景与分隔线。"""

    clicked = pyqtSignal(str)

    def __init__(self, tile: MetricTile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._key = tile.key
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("EvoMetricTile")
        self.setProperty("border_left", "false")
        self.setProperty("border_top", "false")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(98)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 9)
        layout.setSpacing(2)
        self._label = QLabel(tile.label, self)
        self._label.setObjectName("EvoMetricLabel")
        layout.addWidget(self._label)
        value_row = QHBoxLayout()
        value_row.setSpacing(4)
        self._prefix = QLabel(tile.prefix, self)
        self._prefix.setObjectName("EvoMetricPrefix")
        self._prefix.setVisible(bool(tile.prefix))
        value_row.addWidget(self._prefix, 0, Qt.AlignmentFlag.AlignBottom)
        self._value = QLabel(tile.value, self)
        self._value.setObjectName("EvoMetricValue")
        self._value.setProperty("tone", tile.kind)
        value_row.addWidget(self._value, 0, Qt.AlignmentFlag.AlignBottom)
        self._unit = QLabel(tile.unit, self)
        self._unit.setObjectName("EvoMetricUnit")
        self._unit.setVisible(bool(tile.unit))
        value_row.addWidget(self._unit, 0, Qt.AlignmentFlag.AlignBottom)
        value_row.addStretch(1)
        layout.addLayout(value_row)
        self._caption = QLabel(tile.caption, self)
        self._caption.setObjectName("EvoMetricCaption")
        self._caption.setWordWrap(True)
        layout.addWidget(self._caption)
        self._detail = QLabel(tile.detail, self)
        self._detail.setObjectName("EvoMetricDetail")
        self._detail.setWordWrap(True)
        layout.addWidget(self._detail)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
        super().mouseReleaseEvent(event)

    def set_tile(self, tile: MetricTile) -> None:
        self._key = tile.key
        self._label.setText(tile.label)
        self._prefix.setText(tile.prefix)
        self._prefix.setVisible(bool(tile.prefix))
        self._value.setText(tile.value)
        self._value.setProperty("tone", tile.kind)
        self._value.style().unpolish(self._value)
        self._value.style().polish(self._value)
        self._unit.setText(tile.unit)
        self._unit.setVisible(bool(tile.unit))
        self._caption.setText(tile.caption)
        self._detail.setText(tile.detail)


class MetricStrip(QFrame):
    """指标数据带；窄窗口自动从 4 列重排为 2 列或 1 列。"""

    tile_clicked = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EvoMetricStrip")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._stack = QStackedWidget(self)
        outer.addWidget(self._stack)
        self._grid_host = QWidget(self)
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(0)
        self._stack.addWidget(self._grid_host)
        self._empty = EmptyState("", "", self._stack)
        self._stack.addWidget(self._empty)
        self._tiles: list[MetricTileWidget] = []
        self._columns = 4
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set_tiles(self, tiles: list[MetricTile]) -> None:
        for tile_widget in self._tiles:
            self._grid.removeWidget(tile_widget)
            tile_widget.deleteLater()
        self._tiles = [MetricTileWidget(tile, self._grid_host) for tile in tiles]
        for tile_widget in self._tiles:
            tile_widget.clicked.connect(self.tile_clicked.emit)
        self._stack.setCurrentIndex(0)
        self._relayout(force=True)

    def set_empty(self, title: str, hint: str = "", *, busy: bool = False) -> None:
        self._empty.set_content(title, hint, icon="◌")
        self._empty.set_busy(busy)
        self._stack.setCurrentIndex(1)

    def columns(self) -> int:
        return self._columns

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self, *, force: bool = False) -> None:
        if not self._tiles:
            return
        width = max(1, self.width())
        columns = 4 if width >= 760 else 2 if width >= 440 else 1
        if not force and columns == self._columns:
            return
        self._columns = columns
        for tile_widget in self._tiles:
            self._grid.removeWidget(tile_widget)
        # 清空旧列拉伸，避免重排后残留。
        for column in range(8):
            self._grid.setColumnStretch(column, 0)
        for index, tile_widget in enumerate(self._tiles):
            row, column = divmod(index, columns)
            tile_widget.setProperty("border_left", "true" if column > 0 else "false")
            tile_widget.setProperty("border_top", "true" if row > 0 else "false")
            tile_widget.style().unpolish(tile_widget)
            tile_widget.style().polish(tile_widget)
            self._grid.addWidget(tile_widget, row, column)
            self._grid.setColumnStretch(column, 1)
        self._grid_host.setMinimumHeight(98 * ((len(self._tiles) + columns - 1) // columns))
        self.updateGeometry()
