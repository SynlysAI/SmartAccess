"""桌面右下角的本地工作流状态。"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from smartaccess.runtime.domain.run_session import RunSession
from smartaccess.shared.events.bus import RuntimeEvent
from smartaccess.shared.events.runtime import RuntimeEventName as Event


_ACTIONS = {
    "click": "单击",
    "double_click": "双击",
    "type": "输入文本",
    "hotkey": "发送快捷键",
    "press_enter": "按回车",
    "ocr": "读取界面文字",
    "wait": "等待",
}

_PHASES = {
    Event.RUN_READY: "正在检查目标窗口",
    Event.RUN_STARTED: "正在运行",
    Event.RUN_STEP_PRECHECK_STARTED: "正在校验目标锚点",
    Event.RUN_STEP_PRECHECK_RETRYING: "正在重试锚点校验",
    Event.RUN_STEP_PRECHECK_PASSED: "目标锚点校验通过",
    Event.RUN_STEP_OCR_RETRYING: "正在等待 OCR 匹配",
    Event.RUN_RECOVERED: "正在继续运行",
    Event.RUN_STOPPING: "正在停止",
}

_RESULTS = {
    Event.RUN_COMPLETED: "运行完成",
    Event.RUN_CANCELLED: "已停止",
    Event.RUN_FAILED: "运行失败",
}


class RunFeedback(QWidget):
    """跟着当前会话更新，不因显示状态而激活窗口。"""

    details_requested = pyqtSignal(str)
    stop_requested = pyqtSignal(str)

    def __init__(self) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setObjectName("RunFeedback")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("SmartAccess 运行状态")
        self.setFixedWidth(318)
        self._session_id = ""
        self._step_numbers: dict[str, int] = {}
        self._completed = 0
        self._stopping = False
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self._build_ui()

    def _build_ui(self) -> None:
        self.setStyleSheet(
            "QFrame#RunCard {background:#f9fbff;border:1px solid #95afd4;border-radius:12px;}"
            "QLabel {color:#1e3555;background:transparent;}"
            "QLabel#RunWorkflow {font-size:15px;font-weight:bold;}"
            "QLabel#RunPhase {font-size:12px;color:#315a93;}"
            "QProgressBar {background:#e1e9f5;border:0;border-radius:3px;}"
            "QProgressBar::chunk {background:#3974c9;border-radius:3px;}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("RunCard")
        layout.addWidget(card)
        content = QVBoxLayout(card)
        content.setContentsMargins(15, 12, 15, 12)
        content.setSpacing(7)
        self._title = QLabel()
        self._title.setObjectName("RunWorkflow")
        self._phase = QLabel()
        self._phase.setObjectName("RunPhase")
        self._step = QLabel()
        self._detail = QLabel()
        for label in (self._title, self._step, self._phase, self._detail):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            content.addWidget(label)
        self._progress = QProgressBar()
        self._progress.setFixedHeight(5)
        self._progress.setTextVisible(False)
        content.addWidget(self._progress)
        buttons = QHBoxLayout()
        self._details_button = QPushButton("查看详情")
        self._details_button.setObjectName("Secondary")
        self._details_button.clicked.connect(lambda: self.details_requested.emit(self._session_id))
        self._stop_button = QPushButton("停止")
        self._stop_button.setObjectName("Danger")
        self._stop_button.clicked.connect(lambda: self.stop_requested.emit(self._session_id))
        self._dismiss_button = QPushButton("收起")
        self._dismiss_button.setObjectName("Secondary")
        self._dismiss_button.clicked.connect(self.hide)
        buttons.addWidget(self._details_button)
        buttons.addStretch()
        buttons.addWidget(self._stop_button)
        buttons.addWidget(self._dismiss_button)
        content.addLayout(buttons)

    def show_run(self, session: RunSession, screen_area: QRect) -> None:
        self._hide_timer.stop()
        self._session_id = session.session_id
        self._step_numbers = {step.step_id: n for n, step in enumerate(session.steps, 1)}
        self._completed = 0
        self._stopping = False
        self._title.setText(session.workflow_name or session.workflow_id)
        self._step.setText(f"共 {len(session.steps)} 步")
        self._progress.setRange(0, max(1, len(session.steps)))
        self._progress.setValue(0)
        self._stop_button.setEnabled(True)
        self._stop_button.show()
        self._dismiss_button.hide()
        self._set_phase("正在启动")
        self.adjustSize()
        self.move(
            screen_area.right() - self.width() - 16,
            screen_area.bottom() - self.height() - 16,
        )
        self.show()

    def receive(self, event: RuntimeEvent) -> None:
        if event.session_id != self._session_id:
            return
        name = event.name
        details = event.payload
        step_id = str(details.get("step_id") or "")
        if self._stopping and name not in _RESULTS and name != Event.RUN_STOPPING:
            return
        if name == Event.RUN_STEP_STARTED:
            number = self._step_numbers.get(step_id)
            step_text = f"第 {number}/{len(self._step_numbers)} 步" if number else "当前步骤"
            self._step.setText(f"{step_text} · {step_id}")
            action = str(details.get("action") or "")
            phase = _ACTIONS.get(action, "正在执行")
            description = str(details.get("anchor_id") or "")
            if action == "wait" and details.get("wait_seconds") is not None:
                description = f"{details['wait_seconds']:g} 秒"
            self._set_phase(phase, description)
        elif name == Event.RUN_STEP_SUCCEEDED:
            self._completed = max(self._completed, self._step_numbers.get(step_id, 0))
            self._progress.setValue(self._completed)
            self._set_phase("当前步骤完成")
        elif name == Event.RUN_BLOCKED:
            reason = str(details.get("reason") or details.get("detail") or "")
            phase = "等待人工确认" if "确认" in reason else "运行阻塞"
            self._set_phase(phase, reason)
        elif name in _RESULTS:
            if name == Event.RUN_COMPLETED:
                self._progress.setValue(self._progress.maximum())
            self._set_phase(_RESULTS[name], str(details.get("detail") or details.get("error") or ""))
            self._stop_button.hide()
            self._dismiss_button.show()
            self._hide_timer.start(12000)
        elif name in _PHASES:
            if name == Event.RUN_STOPPING:
                self._stopping = True
                self._stop_button.setEnabled(False)
            attempt = details.get("attempt")
            self._set_phase(_PHASES[name], f"第 {attempt} 次尝试" if attempt else "")

    def _set_phase(self, phase: str, detail: str = "") -> None:
        bottom = self.geometry().bottom()
        self._phase.setText(phase)
        self._detail.setText(detail if len(detail) <= 112 else f"{detail[:111]}…")
        self._detail.setToolTip(detail)
        self._detail.setVisible(bool(detail))
        self.adjustSize()
        if self.isVisible():
            self.move(self.x(), bottom - self.height() + 1)

    def avoid_click(self, point: QPoint, screen_area: QRect) -> None:
        """让开工作流实际要发送鼠标输入的位置。"""

        if not self.isVisible() or not self.geometry().contains(point):
            return
        x = screen_area.left() + 16 if point.x() > screen_area.center().x() else (
            screen_area.right() - self.width() - 16
        )
        self.move(x, self.y())
        if self.geometry().contains(point):
            self.move(x, screen_area.top() + 16)
