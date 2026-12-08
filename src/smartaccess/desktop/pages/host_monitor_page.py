"""Local status of the computer running SmartAccess."""

from __future__ import annotations

from collections import deque
from datetime import datetime

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QProgressBar, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from smartaccess.desktop.viewmodels.host_monitor import Capacity, HostMonitor
from smartaccess.desktop.widgets.cards import create_card

_SAMPLE_COUNT = 60
_CPU_COLOR = "#2563eb"
_MEMORY_COLOR = "#008276"
_DISK_COLOR = "#5969ab"


def _bytes_text(count: int) -> str:
    return f"{count / 1024**3:,.1f} GiB"


def _uptime_text(seconds: int) -> str:
    hours, minutes = divmod(seconds // 60, 60)
    days, hours = divmod(hours, 24)
    return f"{days} 天 {hours} 小时 {minutes:02d} 分" if days else f"{hours} 小时 {minutes:02d} 分"


class _MetricCard(QWidget):
    def __init__(self, title: str, color: str) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card, layout = create_card(margins=(14, 13, 14, 13), spacing=7)
        heading = QLabel(title)
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)
        self.value = QLabel("—")
        self.value.setStyleSheet("background: transparent; font-size: 25px; font-weight: 650; color: #172e50;")
        layout.addWidget(self.value)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        self.bar.setAccessibleName(title)
        self.bar.setStyleSheet(
            "QProgressBar { background: #e8edf5; border: 0; border-radius: 2px; }"
            f"QProgressBar::chunk {{ background: {color}; border-radius: 2px; }}"
        )
        layout.addWidget(self.bar)
        self.detail = QLabel()
        self.detail.setObjectName("PageHint")
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        outer.addWidget(card)

    def update_value(self, value: float | None, detail: str) -> None:
        self.bar.setValue(round(value or 0))
        self.value.setText("—" if value is None else f"{value:.0f}%")
        self.detail.setText(detail)


class _UsageChart(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.samples: deque[tuple[float, float] | None] = deque(maxlen=_SAMPLE_COUNT)
        self.setMinimumHeight(130)
        self.setAccessibleName("最近一分钟的 CPU 与内存占用曲线")

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(400, 150)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(40, 9, -5, -22)
        for percent in (100, 50, 0):
            y = area.bottom() - area.height() * percent / 100
            painter.setPen(QPen(QColor("#e0e8f3"), 1))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            painter.setPen(QColor("#526987"))
            painter.drawText(QRectF(0, y - 9, 35, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                f"{percent}%",
            )
        painter.drawText(QPointF(area.left(), area.bottom() + 18), "−59 秒")
        painter.drawText(
            QRectF(area.right() - 46, area.bottom() + 3, 46, 17),
            Qt.AlignmentFlag.AlignRight, "现在",
        )
        for channel, color in enumerate((_CPU_COLOR, _MEMORY_COLOR)):
            painter.setPen(QPen(QColor(color), 2, cap=Qt.PenCapStyle.RoundCap))
            path = QPainterPath()
            previous = False
            for offset, sample in enumerate(self.samples, start=_SAMPLE_COUNT - len(self.samples)):
                if sample is None:
                    previous = False
                    continue
                point = QPointF(
                    area.left() + offset * area.width() / (_SAMPLE_COUNT - 1),
                    area.bottom() - area.height() * sample[channel] / 100,
                )
                if previous:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
                    painter.drawPoint(point)
                previous = True
            painter.drawPath(path)


class HostMonitorPage(QWidget):
    """Show one-second readings while the page is visible."""

    def __init__(self) -> None:
        super().__init__()
        self._monitor: HostMonitor | None = None
        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self._refresh)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        title = QLabel("工控机状态")
        title.setObjectName("PageTitle")
        root.addWidget(title)
        self._status = QLabel("本地监控")
        self._status.setObjectName("PageHint")
        self._status.setWordWrap(True)
        root.addWidget(self._status)

        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        root.addWidget(scroll, 1)
        contents = QWidget()
        layout = QVBoxLayout(contents)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(12)
        scroll.setWidget(contents)

        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        self._cpu = _MetricCard("CPU 占用", _CPU_COLOR)
        self._memory = _MetricCard("内存占用", _MEMORY_COLOR)
        self._disk = _MetricCard("系统盘占用", _DISK_COLOR)
        for card in (self._cpu, self._memory, self._disk):
            metrics.addWidget(card, 1)
        layout.addLayout(metrics)

        chart_card, chart_layout = create_card(margins=(14, 12, 14, 11), spacing=6)
        chart_head = QHBoxLayout()
        chart_title = QLabel("近一分钟")
        chart_title.setObjectName("SectionTitle")
        chart_head.addWidget(chart_title)
        chart_head.addStretch()
        for name, color in (("● CPU", _CPU_COLOR), ("● 内存", _MEMORY_COLOR)):
            legend = QLabel(name)
            legend.setStyleSheet(f"color: {color};")
            chart_head.addWidget(legend)
        chart_layout.addLayout(chart_head)
        self._chart = _UsageChart()
        chart_layout.addWidget(self._chart)
        layout.addWidget(chart_card)

        info_card, info_layout = create_card(margins=(14, 12, 14, 12), spacing=8)
        info_title = QLabel("本机信息")
        info_title.setObjectName("SectionTitle")
        info_layout.addWidget(info_title)
        fields = QGridLayout()
        fields.setColumnStretch(1, 1)
        fields.setVerticalSpacing(7)
        self._info = []
        for row, name in enumerate(("机器型号", "处理器", "操作系统", "开机时长", "SmartAccess 进程")):
            label = QLabel(name)
            label.setObjectName("PageHint")
            value = QLabel("—")
            value.setWordWrap(True)
            value.setStyleSheet("background: transparent;")
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            fields.addWidget(label, row, 0, Qt.AlignmentFlag.AlignTop)
            fields.addWidget(value, row, 1)
            self._info.append(value)
        info_layout.addLayout(fields)
        layout.addWidget(info_card)
        layout.addStretch()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._timer.isActive():
            return
        self._chart.samples.clear()
        self._chart.update()
        try:
            if self._monitor is None:
                self._monitor = HostMonitor()
            self._monitor.prime()
        except (OSError, RuntimeError) as exc:
            self._status.setText(f"无法启动本地监控 · {exc}")
            return
        info = self._monitor.info
        for label, value in zip(self._info, (info.model, info.processor, info.operating_system)):
            label.setText(value or "系统未提供")
        self._cpu.update_value(None, info.cores or "核心数未读取")
        self._memory.update_value(None, "正在读取")
        self._disk.update_value(None, "正在读取")
        self._info[3].setText("—")
        self._info[4].setText("—")
        self._status.setText("本地监控 · 正在采样")
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def _refresh(self) -> None:
        if self._monitor is None:
            return
        try:
            current = self._monitor.sample()
        except (OSError, RuntimeError):
            self._status.setText("未能读取本机指标 · 稍后重试")
            self._chart.samples.append(None)
        else:
            self._cpu.update_value(current.cpu_percent, self._monitor.info.cores or "核心数未读取")
            self._update_capacity(self._memory, current.memory)
            self._update_capacity(self._disk, current.disk)
            self._info[3].setText(_uptime_text(current.uptime))
            if current.process_cpu_percent is None or current.process_memory is None:
                self._info[4].setText("进程指标未读取")
            else:
                self._info[4].setText(
                    f"整机 CPU 的 {current.process_cpu_percent:.1f}%"
                    f" · 物理内存 {current.process_memory / 1024**2:,.0f} MiB"
                )
            self._status.setText(f"本地监控 · 每秒刷新 · {datetime.now():%H:%M:%S}")
            self._chart.samples.append((current.cpu_percent, current.memory.percent))
        self._chart.update()

    @staticmethod
    def _update_capacity(card: _MetricCard, capacity: Capacity | None) -> None:
        if capacity is None:
            card.update_value(None, "容量未读取")
            return
        card.update_value(capacity.percent, f"{_bytes_text(capacity.used)} / {_bytes_text(capacity.total)}")
