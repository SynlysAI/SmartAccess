"""生命周期步骤条与灰度进度条：连续轨道 + 语义状态，不再是一排孤立圆点。"""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from smartaccess.desktop.shell.theme import (
    BORDER_STRONG,
    DANGER,
    DANGER_SOFT,
    PRIMARY,
    PRIMARY_HOVER,
    SUCCESS,
    SURFACE,
    SURFACE_MUTED,
    TEXT,
    TEXT_SUBTLE,
)
from smartaccess.desktop.viewmodels.evolution_vm import CanaryProgress, StepView

_STEP_SYMBOL = {"done": "✓", "current": "", "pending": "", "failed": "✕", "rejected": "⊘", "reverted": "↩"}


class LifecycleStepper(QWidget):
    """四段生命周期步骤条；状态与文案由 ViewModel 提供。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._steps: tuple[StepView, ...] = ()
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumWidth(240)
        self.setAccessibleName("提案生命周期步骤")

    def set_steps(self, steps: tuple[StepView, ...]) -> None:
        self._steps = tuple(steps)
        self.updateGeometry()
        self.update()

    def states(self) -> list[str]:
        return [step.state for step in self._steps]

    def heightForWidth(self, width: int) -> int:
        return 76 if width >= 560 else 58

    def sizeHint(self) -> QSize:
        return QSize(420, self.heightForWidth(420))

    def minimumSizeHint(self) -> QSize:
        return QSize(240, 58)

    def paintEvent(self, event) -> None:
        if not self._steps:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        content = self.rect().adjusted(8, 10, -8, -6)
        count = len(self._steps)
        if count == 0:
            return
        column = max(1.0, content.width() / count)
        radius = 11
        center_y = content.top() + radius
        centers = [content.left() + column * (index + 0.5) for index in range(count)]
        show_detail = self.width() >= 560

        # 轨道：已完成段为蓝色，其余为浅灰。
        for index in range(count - 1):
            x1 = int(centers[index] + radius + 3)
            x2 = int(centers[index + 1] - radius - 3)
            color = PRIMARY if self._steps[index].state == "done" else BORDER_STRONG
            painter.setPen(QPen(QColor(color), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(x1, center_y, x2, center_y)

        label_font = QFont(self.font())
        label_font.setPixelSize(12)
        detail_font = QFont(self.font())
        detail_font.setPixelSize(10)
        symbol_font = QFont(self.font())
        symbol_font.setPixelSize(11)
        symbol_font.setBold(True)
        for index, step in enumerate(self._steps):
            cx = int(centers[index])
            state = step.state
            if state == "done":
                painter.setBrush(QColor(PRIMARY))
                painter.setPen(QPen(QColor(PRIMARY), 1))
                symbol, symbol_color = "✓", "#FFFFFF"
            elif state == "current":
                painter.setBrush(QColor(SURFACE))
                painter.setPen(QPen(QColor(PRIMARY), 2))
                symbol, symbol_color = str(index + 1), PRIMARY
            elif state in {"failed", "rejected", "reverted"}:
                painter.setBrush(QColor(DANGER_SOFT))
                painter.setPen(QPen(QColor(DANGER), 1))
                symbol, symbol_color = _STEP_SYMBOL[state], DANGER
            else:
                painter.setBrush(QColor(SURFACE_MUTED))
                painter.setPen(QPen(QColor(BORDER_STRONG), 1))
                symbol, symbol_color = str(index + 1), TEXT_SUBTLE
            painter.drawEllipse(cx - radius, center_y - radius, radius * 2, radius * 2)
            painter.setFont(symbol_font)
            painter.setPen(QColor(symbol_color))
            painter.drawText(
                cx - radius,
                center_y - radius,
                radius * 2,
                radius * 2,
                Qt.AlignmentFlag.AlignCenter,
                symbol,
            )

            if state == "current":
                label_color = PRIMARY_HOVER
                label_font.setBold(True)
            elif state in {"failed", "rejected", "reverted"}:
                label_color = DANGER
                label_font.setBold(False)
            elif state == "done":
                label_color = TEXT
                label_font.setBold(False)
            else:
                label_color = TEXT_SUBTLE
                label_font.setBold(False)
            painter.setFont(label_font)
            painter.setPen(QColor(label_color))
            label_rect = (
                int(cx - column / 2 + 2),
                center_y + radius + 7,
                int(column - 4),
                18,
            )
            text = painter.fontMetrics().elidedText(step.label, Qt.TextElideMode.ElideRight, label_rect[2])
            painter.drawText(*label_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, text)
            if show_detail and step.detail:
                detail_font.setBold(False)
                painter.setFont(detail_font)
                painter.setPen(QColor(TEXT_SUBTLE if state != "current" else PRIMARY_HOVER))
                detail_rect = (label_rect[0], label_rect[1] + 18, label_rect[2], 16)
                detail = painter.fontMetrics().elidedText(step.detail, Qt.TextElideMode.ElideRight, detail_rect[2])
                painter.drawText(*detail_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, detail)
        painter.end()


class _SegmentBar(QWidget):
    """5 段灰度进度。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._segments: tuple[str, ...] = ()
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_segments(self, segments: tuple[str, ...]) -> None:
        self._segments = tuple(segments)
        self.update()

    def segments(self) -> tuple[str, ...]:
        return self._segments

    def paintEvent(self, event) -> None:
        if not self._segments:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        gap = 4
        width = max(1, (self.width() - gap * (len(self._segments) - 1)) // len(self._segments))
        for index, state in enumerate(self._segments):
            if state == "done":
                color = SUCCESS
            elif state in {"failed", "reverted"}:
                color = DANGER
            else:
                color = BORDER_STRONG
            painter.setPen(QPen(QColor(color), 1))
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(index * (width + gap), 1, width, 6, 3, 3)
        painter.end()


class CanaryProgressBar(QWidget):
    """灰度阶段进度：段式进度条 + 当前计数 + 说明。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(10)
        self._title = QLabel("灰度进度")
        self._title.setObjectName("EvoBody")
        font = self._title.font()
        font.setBold(True)
        self._title.setFont(font)
        row.addWidget(self._title)
        self._bar = _SegmentBar(self)
        row.addWidget(self._bar, 1)
        self._text = QLabel("")
        self._text.setObjectName("EvoBody")
        font = self._text.font()
        font.setBold(True)
        self._text.setFont(font)
        row.addWidget(self._text)
        layout.addLayout(row)
        self._note = QLabel("")
        self._note.setObjectName("EvoMicro")
        self._note.setWordWrap(True)
        layout.addWidget(self._note)
        self.setVisible(False)

    def set_progress(self, progress: CanaryProgress) -> None:
        self.setVisible(progress.visible)
        if not progress.visible:
            return
        self._bar.set_segments(progress.segments)
        self._text.setText(progress.text)
        self._note.setText(progress.note)
        self._note.setStyleSheet(f"color: {DANGER if progress.kind == 'error' else TEXT_SUBTLE};")
