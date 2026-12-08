"""Small recording controls that remain visible while the user operates the instrument."""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout, QWidget

from smartaccess.desktop.shell.click_preview import ClickMarker, map_target
from smartaccess.desktop.widgets.window_picker import WindowOutline
from smartaccess.runtime.adapters.window_click_recorder import WindowClickRecorder, make_recorded_actions
from smartaccess.runtime.adapters.window_scanner import WindowScanner
from smartaccess.runtime.application.ports import ClickTarget


class WorkflowRecorderDialog(QDialog):
    def __init__(self, recorder: WindowClickRecorder, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self._recorder = recorder
        self._outline = WindowOutline()
        self._marker: ClickMarker | None = None
        self._shown_clicks = 0
        self.setWindowTitle("录制操作")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        layout = QVBoxLayout(self)
        target = QLabel()
        target.setTextFormat(Qt.TextFormat.PlainText)
        target.setText(recorder.window.title)
        target.setWordWrap(True)
        layout.addWidget(target)
        hint = QLabel("请在上位机主窗口操作。录制左键点击、双击和点击间隔。")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._status = QLabel("正在准备录制")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        self._steps = QListWidget()
        self._steps.setAccessibleName("已录步骤")
        self._steps.setFixedHeight(145)
        self._steps.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addWidget(self._steps)
        buttons = QHBoxLayout()
        cancel = QPushButton("取消")
        cancel.setObjectName("Secondary")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self._finish = QPushButton("停止并生成")
        self._finish.setEnabled(False)
        self._finish.clicked.connect(self.accept)
        buttons.addWidget(self._finish)
        layout.addLayout(buttons)
        self.setFixedWidth(345)

        self._timer = QTimer(self, interval=150)
        self._timer.timeout.connect(self._refresh)
        self._start_timer = QTimer(self, singleShot=True, interval=0)
        self._start_timer.timeout.connect(self._start)
        self._marker_timer = QTimer(self, singleShot=True, interval=450)
        self._marker_timer.timeout.connect(self._clear_marker)

    def begin(self) -> None:
        area = self.parentWidget().screen().availableGeometry()
        self.adjustSize()
        self.move(area.right() - self.width() - 24, area.bottom() - self.height() - 42)
        self.open()
        self._start_timer.start()

    def _start(self) -> None:
        try:
            self._recorder.start()
        except (OSError, ValueError) as exc:
            self._status.setText(f"启动录制失败，{exc}")
            return
        self._timer.start()
        self._refresh()

    def _refresh(self) -> None:
        clicks = self._recorder.clicks
        issue = self._recorder.issue
        if not self._recorder.window_open:
            self._recorder.stop()
            self._timer.stop()
            status = "录制已停止 · 目标窗口已关闭"
        else:
            status = f"录制已暂停 · {issue}" if issue else "正在录制"
        self._status.setText(status)
        self._finish.setEnabled(bool(clicks))

        info = WindowScanner.external_window(self._recorder.window.hwnd) if not issue else None
        if info is None:
            self._outline.hide()
            self._clear_marker()
        else:
            self._outline.show_bounds(info[1])
        if len(clicks) == self._shown_clicks:
            return
        self._shown_clicks = len(clicks)
        actions, anchors = make_recorded_actions(
            clicks, self._recorder.profile, self._recorder.size,
            self._recorder.double_click_seconds, self._recorder.double_click_distance,
        )
        names = {
            anchor.id: f"新锚点 ({anchor.action_region.pixel.x:.0f}, {anchor.action_region.pixel.y:.0f})"
            for anchor in anchors
        }
        rows = []
        for index, action in enumerate(actions, start=1):
            label = "双击" if action.action == "double_click" else "单击"
            rows.append(f"{index:02d}  {label} · {names.get(action.anchor_id, action.anchor_id)}")
            if action.wait_seconds:
                rows.append(f"       等待 {action.wait_seconds:g} 秒")
        self._steps.clear()
        self._steps.addItems(rows)
        self._steps.scrollToBottom()
        if info is not None and clicks and clicks[-1].screen_position is not None:
            x, y = clicks[-1].screen_position
            self._clear_marker()
            mapped = map_target(ClickTarget(x, y, (x - 7, y - 7, 14, 14)))
            if mapped is not None:
                screen, point, region = mapped
                self._marker = ClickMarker(screen, dim=False, point=point, target=region)
                self._marker.show()
                self._marker_timer.start()

    def _clear_marker(self) -> None:
        self._marker_timer.stop()
        if self._marker is not None:
            self._marker.hide()
            self._marker.deleteLater()
            self._marker = None

    def done(self, result: int) -> None:
        self._start_timer.stop()
        self._timer.stop()
        self._recorder.stop()
        self._clear_marker()
        self._outline.close()
        self._outline.deleteLater()
        super().done(result)
