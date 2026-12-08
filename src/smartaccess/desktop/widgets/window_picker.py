"""Select an external window by switching to it and confirming its outline."""

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from smartaccess.desktop.shell.click_preview import PreviewWindow, map_target
from smartaccess.runtime.adapters.window_scanner import WindowScanner
from smartaccess.runtime.application.ports import ClickTarget


class WindowOutline(PreviewWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SmartAccess 窗口高亮")

    def show_bounds(self, bounds: tuple[int, int, int, int]) -> None:
        x, y, width, height = bounds
        mapped = map_target(ClickTarget(x + width // 2, y + height // 2, bounds), nearest_screen=True)
        if mapped is None:
            self.hide()
            return
        _, _, rect = mapped
        geometry = rect.toAlignedRect()
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        self.show()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#1556d1"), 4))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), 6, 6)
        painter.setPen(QPen(QColor("#b9d6ff"), 1.5))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), 6, 6)


class ForegroundWindowPicker(QDialog):
    """Show the foreground external window before assigning it to calibration."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("选取窗口")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self._scanner = WindowScanner()
        self._outline = WindowOutline()
        self._candidate: int | None = None
        self.selected_handle: int | None = None

        layout = QVBoxLayout(self)
        instructions = QLabel("切到上位机窗口，看到蓝色描边后点「使用此窗口」。")
        instructions.setWordWrap(True)
        layout.addWidget(instructions)
        self._status = QLabel()
        self._status.setWordWrap(True)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setObjectName("PageHint")
        layout.addWidget(self._status)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("取消")
        cancel.setObjectName("Secondary")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self._choose = QPushButton("使用此窗口")
        self._choose.setEnabled(False)
        self._choose.clicked.connect(self._confirm)
        buttons.addWidget(self._choose)
        layout.addLayout(buttons)
        self.setFixedWidth(332)

        self._timer = QTimer(self, interval=120)
        self._timer.timeout.connect(self._refresh)

    def begin(self) -> None:
        area = self.parentWidget().screen().availableGeometry()
        self.adjustSize()
        self.move(area.right() - self.width() - 20, area.top() + 45)
        self.open()
        self._refresh()
        self._timer.start()

    def _refresh(self) -> None:
        foreground = self._scanner.foreground_handle()
        if foreground and foreground != int(self.winId()):
            self._candidate = foreground
        info = self._scanner.external_window(self._candidate) if self._candidate else None
        self._choose.setEnabled(info is not None)
        if info is None:
            self._status.setText("从任务栏或 Alt+Tab 切到要选取的窗口。")
            self._outline.hide()
            return
        title, bounds = info
        self._status.setText(title)
        self._outline.show_bounds(bounds)

    def _confirm(self) -> None:
        self._refresh()
        if self._choose.isEnabled():
            self.selected_handle = self._candidate
            self.accept()

    def done(self, result: int) -> None:
        self._timer.stop()
        self._outline.close()
        self._outline.deleteLater()
        super().done(result)
