"""轻量光谱图：QPainter 折线 + 峰标记，不引入绘图库。

输入是 ``spectrum.csv`` 引擎的输出（``x_values`` / ``y_values`` / ``peaks`` / 轴名与单位）。
只做展示：坐标轴自动量程、1-2-5 刻度、峰位标注；不交互、不缩放。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QSizePolicy, QWidget

from smartaccess.desktop.shell.theme import (
    BORDER,
    PRIMARY,
    SUCCESS,
    SURFACE,
    TEXT_MUTED,
    TEXT_SUBTLE,
)

_MARGINS = (64, 18, 18, 44)


def _nice_step(span: float, target: int) -> float:
    if span <= 0 or not math.isfinite(span):
        return 1.0
    raw = span / max(target, 1)
    magnitude = 10 ** math.floor(math.log10(raw))
    for multiple in (1, 2, 5, 10):
        if raw <= multiple * magnitude:
            return multiple * magnitude
    return magnitude


def _format_tick(value: float) -> str:
    if value == 0:
        return "0"
    magnitude = abs(value)
    if magnitude >= 1e5 or magnitude < 1e-3:
        return f"{value:.1e}"
    if magnitude >= 100:
        return f"{value:,.0f}"
    return f"{value:.3f}".rstrip("0").rstrip(".")


class SpectrumPlot(QWidget):
    """光谱折线图。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._xs: list[float] = []
        self._ys: list[float] = []
        self._peaks: list[dict[str, Any]] = []
        self._x_label = ""
        self._y_label = ""
        self.setMinimumSize(280, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self):  # noqa: N802
        from PyQt6.QtCore import QSize

        return QSize(520, 260)

    def set_spectrum(self, output: Mapping[str, Any] | None) -> None:
        """用引擎输出更新图；``None`` 或非光谱输出清空。"""

        self._xs = []
        self._ys = []
        self._peaks = []
        if output and output.get("kind") == "spectrum":
            try:
                self._xs = [float(value) for value in output.get("x_values") or []]
                self._ys = [float(value) for value in output.get("y_values") or []]
            except (TypeError, ValueError):
                self._xs, self._ys = [], []
            self._peaks = [dict(item) for item in output.get("peaks") or [] if isinstance(item, Mapping)]
            x_axis = output.get("x") or {}
            y_axis = output.get("y") or {}
            self._x_label = _axis_label(x_axis)
            self._y_label = _axis_label(y_axis)
        else:
            self._x_label = self._y_label = ""
        self.update()

    def has_data(self) -> bool:
        return len(self._xs) >= 2 and len(self._xs) == len(self._ys)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(SURFACE))
        left, top, right, bottom = _MARGINS
        plot = QRectF(
            left,
            top,
            max(10.0, self.width() - left - right),
            max(10.0, self.height() - top - bottom),
        )
        painter.setPen(QPen(QColor(BORDER), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(plot)
        if not self.has_data():
            painter.setPen(QColor(TEXT_SUBTLE))
            painter.drawText(plot, Qt.AlignmentFlag.AlignCenter, "无光谱数据")
            return

        xs, ys = self._xs, self._ys
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)
        if x_max - x_min <= 0:
            x_min, x_max = x_min - 1, x_max + 1
        pad = (y_max - y_min) * 0.06 or max(abs(y_max) * 0.1, 1.0)
        y_min -= pad
        y_max += pad

        def map_x(value: float) -> float:
            return plot.left() + (value - x_min) / (x_max - x_min) * plot.width()

        def map_y(value: float) -> float:
            return plot.bottom() - (value - y_min) / (y_max - y_min) * plot.height()

        font = QFont(painter.font())
        font.setPointSizeF(8.5)
        painter.setFont(font)

        # 横向网格 + y 刻度
        y_step = _nice_step(y_max - y_min, 4)
        y_tick = math.ceil(y_min / y_step) * y_step
        while y_tick <= y_max:
            y = map_y(y_tick)
            painter.setPen(QPen(QColor(BORDER), 1, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            painter.setPen(QColor(TEXT_SUBTLE))
            painter.drawText(
                QRectF(4, y - 9, left - 10, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                _format_tick(y_tick),
            )
            y_tick += y_step

        # x 刻度
        x_step = _nice_step(x_max - x_min, 5)
        x_tick = math.ceil(x_min / x_step) * x_step
        while x_tick <= x_max:
            x = map_x(x_tick)
            painter.setPen(QColor(TEXT_SUBTLE))
            painter.drawText(
                QRectF(x - 40, plot.bottom() + 4, 80, 18),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                _format_tick(x_tick),
            )
            x_tick += x_step

        # 轴名
        painter.setPen(QColor(TEXT_MUTED))
        if self._x_label:
            painter.drawText(
                QRectF(plot.left(), plot.bottom() + 22, plot.width(), 18),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                self._x_label,
            )
        if self._y_label:
            painter.save()
            painter.translate(14, plot.center().y())
            painter.rotate(-90)
            painter.drawText(
                QRectF(-plot.height() / 2, -8, plot.height(), 16),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                self._y_label,
            )
            painter.restore()

        # 折线
        polygon = QPolygonF([QPointF(map_x(x), map_y(y)) for x, y in zip(xs, ys)])
        painter.setPen(QPen(QColor(PRIMARY), 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(polygon)

        # 峰标记
        painter.setPen(QPen(QColor(SUCCESS), 1))
        painter.setBrush(QColor(SUCCESS))
        for peak in self._peaks:
            try:
                px = map_x(float(peak.get("x")))
                py = map_y(float(peak.get("y")))
            except (TypeError, ValueError):
                continue
            painter.drawEllipse(QPointF(px, py), 3.5, 3.5)
            painter.setPen(QColor(SUCCESS))
            painter.drawText(
                QRectF(px - 40, py - 20, 80, 16),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                _format_tick(float(peak.get("x"))),
            )
            painter.setPen(QPen(QColor(SUCCESS), 1))
            painter.setBrush(QColor(SUCCESS))


def _axis_label(axis: Mapping[str, Any]) -> str:
    name = str(axis.get("name") or "").strip()
    unit = str(axis.get("unit") or "").strip()
    if name and unit:
        return f"{name} ({unit})"
    return name or unit
