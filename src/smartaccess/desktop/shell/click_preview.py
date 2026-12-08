"""点击前高亮真实 Win32 坐标，预览窗口不接收输入。"""

from __future__ import annotations

import ctypes
from math import hypot
import sys
from ctypes import wintypes
from dataclasses import dataclass, field
from threading import Event

from PyQt6.QtCore import (
    QObject, QPoint, QPointF, QRectF, Qt, QThread, QTimer, QVariantAnimation, pyqtSignal,
)
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QScreen
from PyQt6.QtWidgets import QApplication, QWidget

from smartaccess.desktop.shell.run_feedback import RunFeedback
from smartaccess.runtime.application.ports import ClickTarget

CLICK_PREVIEW_MODES = (
    ("off", "关闭"),
    ("highlight", "高亮目标"),
    ("dim", "桌面遮罩"),
    ("swarm", "光标轨迹"),
)

_PREVIEW_MS = 500
_CURSOR_MS = 760
_REQUEST_TIMEOUT = 1.5


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("monitor", wintypes.RECT),
        ("work_area", wintypes.RECT),
        ("flags", wintypes.DWORD),
        ("device", wintypes.WCHAR * 32),
    ]


def map_target(target: ClickTarget, *, nearest_screen: bool = False) -> tuple[QScreen, QPointF, QRectF] | None:
    """将实际屏幕像素按目标显示器的原点和缩放转换到 Qt 坐标。"""

    screens = QApplication.screens()
    if not screens:
        return None
    x, y = target.x, target.y
    rect = QRectF(*target.bounds)
    if sys.platform != "win32" or QApplication.platformName() == "offscreen":
        screen = QApplication.screenAt(QPoint(x, y))
        return (screen, QPointF(x, y), rect) if screen is not None else None

    user32 = ctypes.windll.user32
    monitor_from_point = user32.MonitorFromPoint
    monitor_from_point.argtypes = [wintypes.POINT, wintypes.DWORD]
    monitor_from_point.restype = wintypes.HMONITOR
    get_monitor_info = user32.GetMonitorInfoW
    get_monitor_info.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    get_monitor_info.restype = wintypes.BOOL
    monitor = monitor_from_point(wintypes.POINT(x, y), 2 if nearest_screen else 0)
    info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    if not monitor or not get_monitor_info(monitor, ctypes.byref(info)):
        return None

    screen = next((s for s in screens if s.name().casefold() == info.device.casefold()), None)
    if screen is None:
        native_origin = QPoint(info.monitor.left, info.monitor.top)
        screen = next((s for s in screens if s.geometry().topLeft() == native_origin), None)
        if screen is None:
            return None
    area = screen.geometry()
    width = info.monitor.right - info.monitor.left
    height = info.monitor.bottom - info.monitor.top
    if width <= 0 or height <= 0:
        return None
    scale_x, scale_y = area.width() / width, area.height() / height
    native_x, native_y = info.monitor.left, info.monitor.top

    def translate(px: float, py: float) -> QPointF:
        return QPointF(
            area.left() + (px - native_x) * scale_x,
            area.top() + (py - native_y) * scale_y,
        )

    region = QRectF(translate(rect.x(), rect.y()), translate(rect.right(), rect.bottom()))
    return screen, translate(x, y), region


class PreviewWindow(QWidget):
    """悬在桌面上并透传输入的预览窗口。"""

    def __init__(self) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowStaysOnTopHint
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWindowTitle("SmartAccess 点击预览")


class ClickMarker(PreviewWindow):
    def __init__(
        self, screen: QScreen, *, dim: bool, point: QPointF | None, target: QRectF | None
    ) -> None:
        super().__init__()
        self._dim = dim
        rect = screen.geometry()
        if target is not None and point is not None:
            point_rect = QRectF(point - QPointF(7, 7), point + QPointF(7, 7))
            target = target.united(point_rect).adjusted(-3, -3, 3, 3)
            if not dim:
                rect = rect.intersected(target.adjusted(-5, -5, 5, 5).toAlignedRect())
        self.setGeometry(rect)
        origin = QPointF(rect.topLeft())
        self._point = point - origin if point is not None else None
        self._target = target.translated(-origin) if target is not None else None

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._dim:
            shade = QPainterPath()
            shade.addRect(QRectF(self.rect()))
            if self._target is not None:
                opening = QPainterPath()
                opening.addRoundedRect(self._target, 4, 4)
                shade = shade.subtracted(opening)
            painter.fillPath(shade, QColor(13, 25, 48, 142))
        if self._target is not None and self._point is not None:
            painter.setPen(QPen(QColor("#ffbf42"), 3))
            painter.drawRoundedRect(self._target, 4, 4)
            painter.setPen(QPen(QColor("#172b44"), 1.5))
            painter.setBrush(QColor("#ffe99a"))
            painter.drawEllipse(self._point, 4.0, 4.0)


class _CursorMarker(PreviewWindow):
    """让单个光标带着轨迹飞向下一次点击的位置。"""

    def __init__(
        self, screen: QScreen, point: QPointF, target: QRectF, previous: QPointF | None
    ) -> None:
        super().__init__()
        screen_rect = screen.geometry()
        incoming = previous - point if previous is not None else QPointF(-118, -64)
        distance = hypot(incoming.x(), incoming.y())
        if distance < 40:
            incoming = QPointF(-92, -55)
        elif distance > 245:
            incoming *= 245 / distance
        start = point + incoming
        if start.x() < screen_rect.left() + 45:
            start.setX(point.x() + 115)
        if start.y() < screen_rect.top() + 45:
            start.setY(point.y() + 70)
        start.setX(min(start.x(), screen_rect.right() - 45))
        start.setY(min(start.y(), screen_rect.bottom() - 45))

        bounds = target.united(QRectF(start, point).normalized()).adjusted(-69, -65, 110, 65)
        rect = screen_rect.intersected(bounds.toAlignedRect())
        self.setGeometry(rect)
        origin = QPointF(rect.topLeft())
        self._start = start - origin
        self._point = point - origin
        self._target = target.translated(-origin).adjusted(-4, -4, 4, 4)
        self._progress = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setDuration(_CURSOR_MS)
        self._animation.valueChanged.connect(self._advance)

    def start(self) -> None:
        self.show()
        self._animation.start()

    def _advance(self, progress: float) -> None:
        self._progress = progress
        self.update()

    def _cursor_position(self, progress: float) -> QPointF:
        eased = 1 - (1 - max(0.0, progress)) ** 3
        return self._start + (self._point - self._start) * eased

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        arrival = max(0.0, (self._progress - 0.58) / 0.42)

        if arrival > 0:
            color = QColor("#65e1bd")
            color.setAlphaF(min(1.0, arrival * 2.5))
            painter.setPen(QPen(color, 2))
            painter.drawRoundedRect(self._target, 5, 5)
            pulse = QColor(color)
            pulse.setAlphaF((1 - arrival) * 0.72)
            painter.setPen(QPen(pulse, 2))
            radius = 7 + 19 * arrival
            painter.drawEllipse(self._point, radius, radius)

        travel = min(1.0, self._progress / 0.65)
        tip = self._cursor_position(travel)
        color = QColor("#65e1bd")
        trail_color = QColor(color)
        trail_color.setAlphaF(0.5)
        trail = QPainterPath(self._cursor_position(travel - 0.16))
        trail.lineTo(tip)
        painter.setPen(QPen(trail_color, 2, cap=Qt.PenCapStyle.RoundCap))
        painter.drawPath(trail)

        arrow = QPainterPath(tip)
        for dx, dy in ((5, 20), (9, 14), (17, 13)):
            arrow.lineTo(tip + QPointF(dx, dy))
        arrow.closeSubpath()
        painter.setPen(QPen(QColor("#14243c"), 1.4, join=Qt.PenJoinStyle.RoundJoin))
        painter.fillPath(arrow, color)
        painter.drawPath(arrow)


@dataclass
class _Request:
    session_id: str
    target: ClickTarget
    done: Event = field(default_factory=Event)
    error: str = ""


class ClickPreview(QObject):
    """将后台点击预览交给 Qt，标记撤销后才继续鼠标动作。"""

    _requested = pyqtSignal(object)

    def __init__(self, feedback: RunFeedback, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.mode = "off"
        self._feedback = feedback
        self._active: _Request | None = None
        self._closed = False
        self._markers: list[PreviewWindow] = []
        self._previous_cursor: tuple[str, str, QPointF] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.clear)
        self._requested.connect(self._show, Qt.ConnectionType.QueuedConnection)

    def before_click(self, session_id: str, target: ClickTarget) -> None:
        if self._closed:
            raise RuntimeError("SmartAccess 正在退出")
        # 生产桌面运行走后台线程；同步调用只能即时调整卡片位置。
        if QThread.currentThread() == self.thread():
            self._avoid_target(target)
            return
        request = _Request(session_id, target)
        self._requested.emit(request)
        if not request.done.wait(_REQUEST_TIMEOUT):
            request.done.set()
            raise RuntimeError("运行状态窗口暂未响应，请检查界面后重试")
        if request.error:
            raise RuntimeError(request.error)

    def _avoid_target(self, target: ClickTarget) -> tuple[QScreen, QPointF, QRectF] | None:
        mapped = map_target(target)
        if mapped is not None:
            screen, point, _ = mapped
            self._feedback.avoid_click(point.toPoint(), screen.availableGeometry())
        return mapped

    def _show(self, request: _Request) -> None:
        if request.done.is_set():
            return
        if self._closed:
            request.error = "SmartAccess 正在退出"
            request.done.set()
            return
        if self._active is not None:
            request.error = "另一项点击正在预览，请稍后重试"
            request.done.set()
            return
        self._active = request
        try:
            mapped = self._avoid_target(request.target)
            if mapped is None:
                self._feedback.hide()
                if self.mode != "off":
                    request.error = "点击坐标未匹配到可用显示器，请检查屏幕布局后重试"
                self.clear()
                return
            if self.mode == "off":
                self.clear()
                return
            screen, point, region = mapped
            if self.mode == "swarm":
                location = (request.session_id, screen.name())
                previous = (
                    self._previous_cursor[2]
                    if self._previous_cursor is not None and self._previous_cursor[:2] == location
                    else None
                )
                marker = _CursorMarker(screen, point, region, previous)
                self._markers.append(marker)
                marker.start()
                self._previous_cursor = (*location, point)
                self._timer.start(_CURSOR_MS)
                return
            dim = self.mode == "dim"
            for display in QApplication.screens() if dim else [screen]:
                marker = ClickMarker(
                    display, dim=dim,
                    point=point if display == screen else None,
                    target=region if display == screen else None,
                )
                self._markers.append(marker)
                marker.show()
            self._timer.start(_PREVIEW_MS)
        except Exception:
            request.error = "无法显示点击预览，请检查显示器设置或关闭点击预览后重试"
            self.clear()

    def clear(self, session_id: str | None = None) -> None:
        request = self._active
        if request is None or (session_id is not None and request.session_id != session_id):
            return
        self._timer.stop()
        for marker in self._markers:
            marker.hide()
            marker.deleteLater()
        self._markers.clear()
        self._active = None
        request.done.set()

    def close(self) -> None:
        self._closed = True
        if self._active is not None:
            self._active.error = "SmartAccess 正在退出"
        self.clear()
