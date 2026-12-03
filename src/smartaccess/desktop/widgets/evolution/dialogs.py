"""进化页对话框与轻提示：理由必填、高风险二次确认、操作反馈。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class ReasonDialog(QDialog):
    """必须填写理由的对话框；理由会写入审计。"""

    def __init__(
        self,
        title: str,
        description: str,
        parent: QWidget | None = None,
        *,
        confirm_text: str = "确认",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        heading = QLabel(title, self)
        heading.setObjectName("EvoHeadline")
        heading.setStyleSheet("font-size:16px;")
        layout.addWidget(heading)
        self._description = QLabel(description, self)
        self._description.setObjectName("EvoBody")
        self._description.setWordWrap(True)
        layout.addWidget(self._description)
        self._editor = QPlainTextEdit(self)
        self._editor.setPlaceholderText("请填写理由（必填，写入审计）")
        self._editor.setMinimumHeight(96)
        self._editor.textChanged.connect(self._validate)
        layout.addWidget(self._editor)
        self._error = QLabel("理由不能为空。", self)
        self._error.setObjectName("FormError")
        self._error.hide()
        layout.addWidget(self._error)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.setObjectName("Secondary")
        cancel.clicked.connect(self.reject)
        self._ok = QPushButton(confirm_text, self)
        self._ok.setEnabled(False)
        self._ok.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self._ok)
        layout.addLayout(buttons)
        self._editor.setFocus()

    def reason(self) -> str:
        return self._editor.toPlainText().strip()

    def _validate(self) -> None:
        valid = bool(self.reason())
        self._ok.setEnabled(valid)
        self._error.setVisible(not valid and bool(self._editor.toPlainText()))

    def _accept(self) -> None:
        if not self.reason():
            self._error.show()
            return
        super().accept()


class ConfirmDialog(QDialog):
    """普通 / 高风险确认；高风险必须勾选已了解风险。"""

    def __init__(
        self,
        title: str,
        message: str,
        parent: QWidget | None = None,
        *,
        detail: str = "",
        high_risk: bool = False,
        confirm_text: str = "确认",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        heading = QLabel(title, self)
        heading.setObjectName("EvoHeadline")
        heading.setStyleSheet("font-size:16px;")
        layout.addWidget(heading)
        body = QLabel(message, self)
        body.setObjectName("EvoBody")
        body.setWordWrap(True)
        layout.addWidget(body)
        if detail:
            detail_label = QLabel(detail, self)
            detail_label.setObjectName("EvoMeta")
            detail_label.setWordWrap(True)
            layout.addWidget(detail_label)
        if high_risk:
            warning = QFrame(self)
            warning.setObjectName("EvoRiskNote")
            warning_layout = QHBoxLayout(warning)
            warning_layout.setContentsMargins(10, 8, 10, 8)
            text = QLabel("高风险操作：候选可能写入正式配置并影响真实运行。", warning)
            text.setObjectName("EvoRiskNoteText")
            text.setWordWrap(True)
            warning_layout.addWidget(text)
            layout.addWidget(warning)
            self._ack = QCheckBox("我已了解风险，确认继续", self)
            self._ack.toggled.connect(self._sync_ok)
            layout.addWidget(self._ack)
        else:
            self._ack = None
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消", self)
        cancel.setObjectName("Secondary")
        cancel.clicked.connect(self.reject)
        self._ok = QPushButton(confirm_text, self)
        self._ok.clicked.connect(self.accept)
        if self._ack is not None:
            self._ok.setEnabled(False)
        buttons.addWidget(cancel)
        buttons.addWidget(self._ok)
        layout.addLayout(buttons)

    def _sync_ok(self, checked: bool) -> None:
        self._ok.setEnabled(checked)

    def accept(self) -> None:
        if self._ack is not None and not self._ack.isChecked():
            return
        super().accept()


class Toast(QFrame):
    """右下角非阻塞反馈。"""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("EvoToast")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setVisible(False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 9, 16, 9)
        layout.setSpacing(8)
        self._icon = QLabel("✓", self)
        self._icon.setObjectName("EvoToastIcon")
        layout.addWidget(self._icon)
        self._text = QLabel("", self)
        self._text.setObjectName("EvoToastText")
        self._text.setWordWrap(True)
        self._text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self._text)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def show_message(self, text: str, kind: str = "ok") -> None:
        self._text.setText(text)
        self._icon.setText("✓" if kind == "ok" else "!" if kind == "error" else "·")
        self._icon.setStyleSheet(f"color: {'#6EE7B7' if kind == 'ok' else '#FCA5A5' if kind == 'error' else '#93C5FD'};")
        self.adjustSize()
        self.setFixedWidth(min(max(self.sizeHint().width(), 260), 520))
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        self._timer.start(4000)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        x = max(12, parent.width() - self.width() - 24)
        y = max(12, parent.height() - self.height() - 24)
        self.move(x, y)
