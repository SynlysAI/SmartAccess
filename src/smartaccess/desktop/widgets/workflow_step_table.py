"""工作流步骤表格组件。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from string import Formatter
import re
from typing import Any, Callable

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.widgets.condition_editor import ConditionEditor
from smartaccess.desktop.widgets.table_style import (
    NoWheelComboBox,
    NoWheelDoubleSpinBox,
    configure_data_table,
    set_embedded_editor_height,
)
from smartaccess.shared.contracts.anchors import RecordedWindowLayout
from smartaccess.shared.contracts.workflow import (
    DEFAULT_ACTION_WAIT_SECONDS,
    DEFAULT_OCR_POLL_INTERVAL_SECONDS,
    DEFAULT_OCR_TIMEOUT_SECONDS,
)

ACTION_OPTIONS = [
    ("click", "单击"),
    ("double_click", "双击"),
    ("type", "输入"),
    ("hotkey", "快捷键"),
    ("press_enter", "回车"),
    ("ocr", "OCR识别"),
    ("wait", "等待"),
]


INPUT_MODE_OPTIONS = [
    ("free", "自由输入"),
    ("incrementing", "递增式"),
]
DEFAULT_INCREMENT_RULE = {
    "pattern": "{device_id}-{author}-{date}-{counter:03d}",
    "start": 1,
    "width": 3,
    "sequence_key": "default",
    "date_format": "%Y%m%d",
    "min_value": None,
    "max_value": None,
    "cycle": False,
}
INCREMENT_PLACEHOLDERS = {
    "device_id",
    "author",
    "date",
    "counter",
    "workflow_id",
    "workflow_name",
    "session",
}
COUNTER_TOKEN_RE = re.compile(r"\{counter(?::0?\d*d)?\}")


def _increment_rule(rule: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a normalized increment rule dictionary."""

    normalized = dict(DEFAULT_INCREMENT_RULE)
    if rule:
        normalized.update(
            {
                key: value
                for key, value in rule.items()
                if key
                in {
                    "pattern",
                    "start",
                    "width",
                    "sequence_key",
                    "date_format",
                    "min_value",
                    "max_value",
                    "cycle",
                }
            }
        )
    if not normalized.get("pattern"):
        normalized["pattern"] = DEFAULT_INCREMENT_RULE["pattern"]
    if normalized.get("start") is None:
        normalized["start"] = DEFAULT_INCREMENT_RULE["start"]
    if normalized.get("width") is None:
        normalized["width"] = DEFAULT_INCREMENT_RULE["width"]
    if not normalized.get("sequence_key"):
        normalized["sequence_key"] = DEFAULT_INCREMENT_RULE["sequence_key"]
    if not normalized.get("date_format"):
        normalized["date_format"] = DEFAULT_INCREMENT_RULE["date_format"]
    normalized["pattern"] = str(normalized["pattern"])
    normalized["start"] = int(normalized["start"])
    normalized["width"] = int(normalized["width"])
    normalized["sequence_key"] = str(normalized["sequence_key"])
    normalized["date_format"] = str(normalized["date_format"])
    normalized["min_value"] = (
        int(normalized["min_value"])
        if normalized.get("min_value") is not None
        else None
    )
    normalized["max_value"] = (
        int(normalized["max_value"])
        if normalized.get("max_value") is not None
        else None
    )
    normalized["cycle"] = bool(normalized.get("cycle"))
    return normalized


def _increment_context(context: dict[str, str] | None = None) -> dict[str, str]:
    """Return preview values used by the increment template editor."""

    values = {
        "device_id": "设备ID",
        "author": "作者",
        "workflow_id": "workflow_id",
        "workflow_name": "workflow_id",
        "session": "session",
        "date": datetime.now().strftime("%Y%m%d"),
    }
    if context:
        values.update({key: str(value) for key, value in context.items() if value})
    return values


def _format_increment_preview(
    rule: dict[str, Any] | None,
    context: dict[str, str] | None = None,
    counter: int | None = None,
) -> tuple[str, str | None]:
    """Format an increment rule preview and return an optional validation error."""

    rule = _increment_rule(rule)
    values = _increment_context(context)
    values["date"] = datetime.now().strftime(str(rule["date_format"]))
    values["counter"] = int(rule["start"] if counter is None else counter)
    try:
        _validate_increment_pattern(rule["pattern"])
        _validate_increment_rule(rule)
        return rule["pattern"].format(**values), None
    except Exception as exc:  # noqa: BLE001 - shown as form validation text.
        return "", str(exc)


def _validate_increment_pattern(pattern: str) -> None:
    """Validate supported increment template fields."""

    fields = []
    for _literal, field_name, format_spec, _conversion in Formatter().parse(pattern):
        if not field_name:
            continue
        name = field_name.split(".", 1)[0].split("[", 1)[0]
        fields.append(name)
        if name not in INCREMENT_PLACEHOLDERS:
            raise ValueError(f"Unsupported placeholder: {{{name}}}")
        if name == "counter" and format_spec and not re.fullmatch(r"0?\d*d", format_spec):
            raise ValueError("Counter format must look like {counter} or {counter:03d}")
    if "counter" not in fields:
        raise ValueError("Pattern must include {counter}")


def _validate_increment_rule(rule: dict[str, Any]) -> None:
    """Validate UI-editable increment rule fields."""

    datetime.now().strftime(str(rule["date_format"]))
    lower = rule["min_value"] if rule["min_value"] is not None else rule["start"]
    if rule["max_value"] is not None and rule["max_value"] < lower:
        raise ValueError("max_value must be >= min_value/start")
    if rule["cycle"] and rule["max_value"] is None:
        raise ValueError("cycle requires max_value")


def _sync_counter_width(pattern: str, width: int) -> str:
    """Apply the configured width to the first counter placeholder."""

    replacement = f"{{counter:0{width}d}}"
    if COUNTER_TOKEN_RE.search(pattern):
        return COUNTER_TOKEN_RE.sub(replacement, pattern, count=1)
    return pattern


class IncrementRuleDialog(QDialog):
    """Dialog for editing a single row's incrementing input template."""

    def __init__(
        self,
        rule: dict[str, Any] | None,
        context: dict[str, str] | None = None,
        preview_counter: Callable[[dict[str, Any]], int | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("配置递增式输入")
        self._context = _increment_context(context)
        self._preview_counter = preview_counter
        self._syncing_width = False
        current = _increment_rule(rule)

        self._sequence_key = QLineEdit(str(current["sequence_key"]))
        self._date_format = QLineEdit(str(current["date_format"]))
        self._pattern = QLineEdit(str(current["pattern"]))
        self._start = QSpinBox()
        self._start.setRange(0, 999999)
        self._start.setValue(int(current["start"]))
        self._width = QSpinBox()
        self._width.setRange(1, 12)
        self._width.setValue(int(current["width"]))
        self._min_value = QSpinBox()
        self._min_value.setRange(-1, 999999)
        self._min_value.setSpecialValueText("未设置")
        self._min_value.setValue(
            int(current["min_value"]) if current["min_value"] is not None else -1
        )
        self._max_value = QSpinBox()
        self._max_value.setRange(-1, 999999)
        self._max_value.setSpecialValueText("未设置")
        self._max_value.setValue(
            int(current["max_value"]) if current["max_value"] is not None else -1
        )
        self._cycle = QCheckBox("达到最大值后循环")
        self._cycle.setChecked(bool(current["cycle"]))
        self._preview = QLineEdit()
        self._preview.setReadOnly(True)
        self._error = QLabel("")
        self._error.setObjectName("FormError")
        self._hint = QLabel(
            "可用占位符：{device_id}、{author}、{date}、{counter}、"
            "{workflow_id}、{workflow_name}、{session}"
        )
        self._hint.setWordWrap(True)

        form = QFormLayout()
        form.addRow("变量名", self._sequence_key)
        form.addRow("模板", self._pattern)
        form.addRow("日期格式", self._date_format)
        form.addRow("起始值", self._start)
        form.addRow("计数位数", self._width)
        form.addRow("最小值", self._min_value)
        form.addRow("最大值", self._max_value)
        form.addRow("循环", self._cycle)
        form.addRow("本次预览值", self._preview)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self._hint)
        layout.addWidget(self._error)
        layout.addWidget(self._buttons)

        self._pattern.textChanged.connect(lambda _text: self._refresh_preview())
        self._sequence_key.textChanged.connect(lambda _text: self._refresh_preview())
        self._date_format.textChanged.connect(lambda _text: self._refresh_preview())
        self._start.valueChanged.connect(lambda _value: self._refresh_preview())
        self._width.valueChanged.connect(self._width_changed)
        self._min_value.valueChanged.connect(lambda _value: self._refresh_preview())
        self._max_value.valueChanged.connect(lambda _value: self._refresh_preview())
        self._cycle.toggled.connect(lambda _checked: self._refresh_preview())
        self._refresh_preview()

    def rule(self) -> dict[str, Any]:
        """Return the edited increment rule."""

        return {
            "pattern": self._pattern.text().strip(),
            "start": int(self._start.value()),
            "width": int(self._width.value()),
            "sequence_key": self._sequence_key.text().strip() or "default",
            "date_format": self._date_format.text().strip() or "%Y%m%d",
            "min_value": (
                int(self._min_value.value())
                if self._min_value.value() >= 0
                else None
            ),
            "max_value": (
                int(self._max_value.value())
                if self._max_value.value() >= 0
                else None
            ),
            "cycle": bool(self._cycle.isChecked()),
        }

    def _width_changed(self, width: int) -> None:
        if self._syncing_width:
            return
        self._syncing_width = True
        try:
            updated = _sync_counter_width(self._pattern.text(), int(width))
            if updated != self._pattern.text():
                self._pattern.setText(updated)
        finally:
            self._syncing_width = False
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        rule = self.rule()
        counter = self._preview_counter(rule) if self._preview_counter else None
        preview, error = _format_increment_preview(rule, self._context, counter)
        self._preview.setText(preview)
        self._error.setText(error or "")
        button = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        if button is not None:
            button.setEnabled(error is None and bool(rule["pattern"]))


class InputValueEditor(QWidget):
    """Value cell editor that switches between free and incrementing input."""

    changed = pyqtSignal()

    def __init__(
        self,
        *,
        value: Any | None = None,
        input_mode: str = "free",
        increment_rule: dict[str, Any] | None = None,
        context: dict[str, str] | None = None,
        preview_counter: Callable[[dict[str, Any]], int | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._mode = "free"
        self._rule = _increment_rule(increment_rule) if increment_rule is not None else None
        self._context = _increment_context(context)
        self._preview_counter = preview_counter

        self._free_value = QLineEdit("" if value is None else str(value))
        set_embedded_editor_height(self._free_value)
        self._free_value.textChanged.connect(lambda _text: self.changed.emit())
        self._preview = QLineEdit()
        self._preview.setReadOnly(True)
        self._preview.setToolTip("递增式输入预览，运行时会写入 trace 的 action.value")
        set_embedded_editor_height(self._preview)
        self._config = QPushButton("配置")
        self._config.setObjectName("TableAction")
        self._config.setToolTip("配置本行的递增式输入模板")
        self._config.clicked.connect(self._configure_rule)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self._free_value, 1)
        layout.addWidget(self._preview, 1)
        layout.addWidget(self._config)
        self.set_input_mode(input_mode)

    def set_context(
        self,
        context: dict[str, str] | None,
        preview_counter: Callable[[dict[str, Any]], int | None] | None = None,
    ) -> None:
        self._context = _increment_context(context)
        self._preview_counter = preview_counter
        self._refresh_preview()

    def set_input_mode(self, mode: str) -> None:
        self._mode = "incrementing" if mode == "incrementing" else "free"
        if self._mode == "incrementing" and self._rule is None:
            self._rule = _increment_rule()
        self._free_value.setVisible(self._mode == "free")
        self._preview.setVisible(self._mode == "incrementing")
        self._config.setVisible(self._mode == "incrementing")
        self._refresh_preview()

    def clear_value(self) -> None:
        self._free_value.clear()

    def value_text(self) -> str:
        return self._free_value.text().strip() if self._mode == "free" else ""

    def increment_rule(self) -> dict[str, Any] | None:
        if self._mode != "incrementing":
            return None
        return _increment_rule(self._rule)

    def _configure_rule(self) -> None:
        dialog = IncrementRuleDialog(
            self._rule,
            self._context,
            preview_counter=self._preview_counter,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._rule = dialog.rule()
            self._refresh_preview()
            self.changed.emit()

    def _refresh_preview(self) -> None:
        if self._mode != "incrementing":
            return
        counter = self._preview_counter(self._rule) if self._preview_counter else None
        preview, error = _format_increment_preview(self._rule, self._context, counter)
        self._preview.setText(preview if not error else error)


@dataclass(slots=True)
class StepRow:
    """工作流步骤行模型。"""

    step_id: str
    action: str
    view_id: str = "main"
    anchor_id: str | None = None
    value: Any | None = None
    input_mode: str = "free"
    increment_rule: dict[str, Any] | None = None
    wait_seconds: float | None = None
    match_mode: str = "none"
    expected_text: str | list[str] | None = None
    expected_candidates: list[str] | None = None
    timeout_seconds: float | None = None
    poll_interval_seconds: float | None = None
    min_confidence: float | None = None
    ignore_case: bool = False
    normalize_text: bool = False
    requires_confirmation: bool = False
    recorded_layout: RecordedWindowLayout | None = None


def _renumber_steps(steps: list[StepRow]) -> list[StepRow]:
    """按照当前表格顺序重新生成连续步骤 ID。

    Args:
        steps: 当前工作流步骤列表。

    Returns:
        步骤 ID 已更新为连续编号的新列表。
    """

    return [
        replace(step, step_id=f"step_{index}")
        for index, step in enumerate(steps, start=1)
    ]


def _parameter_summary(
    step: StepRow,
    *,
    default_action_wait_seconds: float = DEFAULT_ACTION_WAIT_SECONDS,
    default_ocr_timeout_seconds: float = DEFAULT_OCR_TIMEOUT_SECONDS,
    default_ocr_poll_interval_seconds: float = DEFAULT_OCR_POLL_INTERVAL_SECONDS,
) -> str:
    """生成动作专属参数摘要。

    Args:
        step: 工作流步骤行。
        default_action_wait_seconds: 默认动作后等待秒数。
        default_ocr_timeout_seconds: 默认 OCR 超时秒数。
        default_ocr_poll_interval_seconds: 默认 OCR 轮询间隔秒数。

    Returns:
        适合在表格中展示的简短摘要。
    """

    if step.action == "type":
        if step.input_mode == "incrementing":
            rule = _increment_rule(step.increment_rule)
            return f"递增输入：{rule['pattern']}"
        return f"输入：{step.value or '未填写'}"
    if step.action == "hotkey":
        return f"快捷键：{step.value or '未填写'}"
    if step.action == "ocr":
        mode_labels = {
            "contains": "包含",
            "equals": "等于",
            "regex": "正则",
            "not_empty": "非空",
        }
        expected = step.expected_text or step.expected_candidates or "-"
        if isinstance(expected, list):
            expected = " | ".join(str(item) for item in expected)
        timeout = (
            step.timeout_seconds
            if step.timeout_seconds is not None
            else default_ocr_timeout_seconds
        )
        poll_interval = (
            step.poll_interval_seconds
            if step.poll_interval_seconds is not None
            else default_ocr_poll_interval_seconds
        )
        return (
            f"{mode_labels.get(step.match_mode, step.match_mode)}：{expected}；"
            f"超时 {timeout:g}s；间隔 {poll_interval:g}s"
        )
    if step.action == "wait":
        duration = (
            step.wait_seconds
            if step.wait_seconds is not None
            else default_action_wait_seconds
        )
        return f"等待 {duration:g}s"
    return "无额外参数"


class ActionParameterDialog(QDialog):
    """根据动作类型编辑步骤专属参数。"""

    def __init__(
        self,
        step: StepRow,
        *,
        context: dict[str, str] | None = None,
        preview_counter: Callable[[dict[str, Any]], int | None] | None = None,
        default_action_wait_seconds: float = DEFAULT_ACTION_WAIT_SECONDS,
        default_ocr_timeout_seconds: float = DEFAULT_OCR_TIMEOUT_SECONDS,
        default_ocr_poll_interval_seconds: float = DEFAULT_OCR_POLL_INTERVAL_SECONDS,
        parent: QWidget | None = None,
    ) -> None:
        """初始化动作参数弹窗。

        Args:
            step: 当前工作流步骤。
            context: 递增输入预览上下文。
            preview_counter: 递增计数预览回调。
            default_action_wait_seconds: 默认动作后等待秒数。
            default_ocr_timeout_seconds: 默认 OCR 超时秒数。
            default_ocr_poll_interval_seconds: 默认 OCR 轮询间隔秒数。
            parent: Qt 父组件。
        """

        super().__init__(parent)
        self._step = replace(step)
        self._input_mode: QComboBox | None = None
        self._value_editor: InputValueEditor | None = None
        self._hotkey: QLineEdit | None = None
        self._condition: ConditionEditor | None = None
        self._wait_duration: QDoubleSpinBox | None = None
        self._default_action_wait_seconds = default_action_wait_seconds
        self._default_ocr_timeout_seconds = default_ocr_timeout_seconds
        self._default_ocr_poll_interval_seconds = default_ocr_poll_interval_seconds
        self.setWindowTitle("动作参数配置")
        self.setMinimumWidth(640)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        action_label = dict(ACTION_OPTIONS).get(step.action, step.action)
        form.addRow("动作", QLabel(action_label))

        if step.action == "type":
            self._input_mode = NoWheelComboBox()
            for key, label in INPUT_MODE_OPTIONS:
                self._input_mode.addItem(label, key)
            index = self._input_mode.findData(step.input_mode)
            self._input_mode.setCurrentIndex(max(0, index))
            self._value_editor = InputValueEditor(
                value=step.value,
                input_mode=step.input_mode,
                increment_rule=step.increment_rule,
                context=context,
                preview_counter=preview_counter,
            )
            self._input_mode.currentIndexChanged.connect(
                lambda _index: self._value_editor.set_input_mode(
                    str(self._input_mode.currentData() or "free")
                )
            )
            form.addRow("输入模式", self._input_mode)
            form.addRow("输入内容", self._value_editor)
            placeholder_hint = QLabel(
                "自由输入模式支持占位符：{input}（运行前填写）和 {date}（自动替换为唯一时间标识）。"
            )
            placeholder_hint.setObjectName("PageHint")
            placeholder_hint.setWordWrap(True)
            form.addRow("", placeholder_hint)
        elif step.action == "hotkey":
            self._hotkey = QLineEdit(str(step.value or ""))
            self._hotkey.setPlaceholderText("例如：ctrl+v")
            form.addRow("快捷键", self._hotkey)
        elif step.action == "ocr":
            self._condition = ConditionEditor()
            self._condition.set_condition(
                match_mode=step.match_mode,
                expected_text=step.expected_text or step.expected_candidates,
                timeout_seconds=(
                    step.timeout_seconds
                    if step.timeout_seconds is not None
                    else self._default_ocr_timeout_seconds
                ),
                poll_interval_seconds=(
                    step.poll_interval_seconds
                    if step.poll_interval_seconds is not None
                    else self._default_ocr_poll_interval_seconds
                ),
            )
            form.addRow("OCR条件", self._condition)
        elif step.action == "wait":
            self._wait_duration = NoWheelDoubleSpinBox()
            self._wait_duration.setRange(0, 3600)
            self._wait_duration.setDecimals(1)
            self._wait_duration.setSingleStep(0.5)
            self._wait_duration.setSuffix(" s")
            self._wait_duration.setValue(
                float(
                    step.wait_seconds
                    if step.wait_seconds is not None
                    else self._default_action_wait_seconds
                )
            )
            form.addRow("等待时长", self._wait_duration)
        else:
            form.addRow("参数", QLabel("该动作没有额外参数"))

        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def step(self) -> StepRow:
        """返回应用弹窗配置后的步骤。"""

        step = replace(self._step)
        step.value = None
        step.input_mode = "free"
        step.increment_rule = None
        step.match_mode = "none"
        step.expected_text = None
        step.expected_candidates = None
        step.timeout_seconds = None
        step.poll_interval_seconds = None
        if step.action == "type" and self._input_mode and self._value_editor:
            step.input_mode = str(self._input_mode.currentData() or "free")
            step.value = self._value_editor.value_text() or None
            step.increment_rule = (
                self._value_editor.increment_rule()
                if step.input_mode == "incrementing"
                else None
            )
        elif step.action == "hotkey" and self._hotkey:
            step.value = self._hotkey.text().strip() or None
        elif step.action == "ocr" and self._condition:
            condition = self._condition.condition()
            step.match_mode = str(condition.get("match_mode") or "not_empty")
            step.expected_text = condition.get("expected_text")
            step.expected_candidates = condition.get("expected_candidates")
            step.timeout_seconds = (
                float(condition["timeout_seconds"])
                if condition.get("timeout_seconds") is not None
                else self._default_ocr_timeout_seconds
            )
            step.poll_interval_seconds = (
                float(condition["poll_interval_seconds"])
                if condition.get("poll_interval_seconds") is not None
                else self._default_ocr_poll_interval_seconds
            )
        elif step.action == "wait" and self._wait_duration:
            step.wait_seconds = float(self._wait_duration.value())
        return step


class _ElidedLabel(QLabel):
    """缩略长 ID 和摘要，悬停时仍可读完整内容。"""

    def __init__(self) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text: str) -> None:
        self.setToolTip(text)
        self._refresh_text()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._refresh_text()

    def _refresh_text(self) -> None:
        self.setText(self.fontMetrics().elidedText(self.toolTip(), Qt.TextElideMode.ElideRight, self.width()))


class _StepEditor(QWidget):
    """一条步骤的编辑控件，窄屏时把视图和锚点单独换行。"""

    activated = pyqtSignal()

    def __init__(
        self, action: QComboBox, view: QComboBox, anchor: QComboBox, duration: QDoubleSpinBox,
        confirm: QCheckBox, operations: QWidget, parameters: QPushButton,
    ) -> None:
        super().__init__()
        self.action, self.view, self.anchor = action, view, anchor
        self.duration, self.confirm, self.parameters = duration, confirm, parameters
        self.step_label = _ElidedLabel()
        self.step_label.setMinimumWidth(60)
        self.step_label.setMaximumWidth(108)
        self.step_label.setObjectName("WorkflowStepId")
        self.summary = _ElidedLabel()
        self.summary.setObjectName("PageHint")
        self.duration_label = QLabel()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(10, 7, 10, 7)
        self._layout.setSpacing(5)
        self._first = QHBoxLayout()
        self._first.setSpacing(7)
        self._first.addWidget(self.step_label, 1)
        self._first.addWidget(action)
        self._row_space = self._first.count()
        self._first.addStretch()
        self._first.addWidget(operations)
        self._layout.addLayout(self._first)

        self._target = QWidget()
        targets = QHBoxLayout(self._target)
        targets.setContentsMargins(0, 0, 0, 0)
        targets.setSpacing(7)
        targets.addWidget(QLabel("视图"))
        targets.addWidget(view)
        targets.addWidget(QLabel("锚点"))
        targets.addWidget(anchor, 1)
        self._layout.addWidget(self._target)
        self._narrow: bool | None = None

        details = QHBoxLayout()
        details.setSpacing(7)
        details.addWidget(self.duration_label)
        details.addWidget(duration)
        details.addWidget(confirm)
        details.addWidget(self.summary, 1)
        details.addWidget(parameters)
        self._layout.addLayout(details)

        for control in (
            self, self.step_label, self.summary, action, view, anchor, duration, confirm,
            parameters, *operations.findChildren(QPushButton),
        ):
            control.installEventFilter(self)

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() in {QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn}:
            self.activated.emit()
        return super().eventFilter(obj, event)

    def arrange(self, *, narrow: bool) -> int:
        is_wait = self.action.currentData() == "wait"
        if self._narrow != narrow:
            self._first.removeWidget(self._target)
            self._layout.removeWidget(self._target)
            if narrow:
                self._layout.insertWidget(1, self._target)
            else:
                self._first.insertWidget(self._row_space, self._target, 1)
            self._narrow = narrow
        space_index = self._row_space if narrow else self._row_space + 1
        self._first.setStretch(space_index, int(narrow or is_wait))
        self._target.setVisible(not is_wait)
        self.duration_label.setText("等待时长" if is_wait else "动作后等待")
        self.parameters.setVisible(self.action.currentData() in {"type", "hotkey", "ocr"})
        self._layout.activate()
        return self._layout.sizeHint().height() + 2


class WorkflowStepTable(QTableWidget):
    """工作流步骤编辑表格。"""

    rows_changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        """初始化步骤表。"""

        super().__init__(0, 1, parent)
        self._anchor_ids: list[str] = []
        self._anchors_by_view: dict[str, list[str]] = {}
        self._view_ids: list[str] = ["main"]
        self._increment_context: dict[str, str] = {}
        self._preview_counter: Callable[[dict[str, Any]], int | None] | None = None
        self._default_action_wait_seconds = DEFAULT_ACTION_WAIT_SECONDS
        self._default_ocr_timeout_seconds = DEFAULT_OCR_TIMEOUT_SECONDS
        self._default_ocr_poll_interval_seconds = DEFAULT_OCR_POLL_INTERVAL_SECONDS
        configure_data_table(self, stretch_last=True)
        self.setObjectName("WorkflowSteps")
        self.setStyleSheet("QTableWidget#WorkflowSteps::item { padding: 0; }")
        self.horizontalHeader().hide()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumHeight(150)
        self.setAccessibleName("工作流步骤")

    def row_editor(self, row: int) -> _StepEditor:
        """返回指定步骤的编辑控件。"""

        return self.cellWidget(row, 0)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        for row in range(self.rowCount()):
            self._arrange_editor(row)

    def _arrange_editor(self, row: int) -> None:
        editor = self.row_editor(row)
        if editor is not None:
            self.setRowHeight(row, editor.arrange(narrow=self.viewport().width() < 590))

    def configure_defaults(
        self,
        *,
        action_wait_seconds: float,
        ocr_timeout_seconds: float,
        ocr_poll_interval_seconds: float,
    ) -> None:
        """设置新建步骤使用的工作流参数默认值。

        Args:
            action_wait_seconds: 默认动作后等待秒数。
            ocr_timeout_seconds: 默认 OCR 超时秒数。
            ocr_poll_interval_seconds: 默认 OCR 轮询间隔秒数。
        """

        self._default_action_wait_seconds = action_wait_seconds
        self._default_ocr_timeout_seconds = ocr_timeout_seconds
        self._default_ocr_poll_interval_seconds = ocr_poll_interval_seconds

    def set_steps(
        self,
        steps: list[StepRow],
        anchor_ids: list[str],
        view_ids: list[str] | None = None,
        *,
        anchors_by_view: dict[str, list[str]] | None = None,
    ) -> None:
        """替换全部步骤。"""

        self._anchor_ids = list(anchor_ids)
        self._view_ids = list(view_ids or ["main"])
        self._anchors_by_view = {
            view_id: list(values)
            for view_id, values in (anchors_by_view or {}).items()
        }
        self.setRowCount(0)
        for step in steps:
            self.add_step(step, anchor_ids, self._view_ids)

    def set_increment_context(
        self,
        context: dict[str, str] | None = None,
        preview_counter: Callable[[dict[str, Any]], int | None] | None = None,
    ) -> None:
        """Set values used to preview incrementing input templates."""

        self._increment_context = dict(context or {})
        self._preview_counter = preview_counter

    def add_step(
        self,
        step: StepRow,
        anchor_ids: list[str],
        view_ids: list[str] | None = None,
    ) -> int:
        """新增步骤行。"""

        if step.wait_seconds is None:
            step = replace(step, wait_seconds=self._default_action_wait_seconds)
        row = self.rowCount()
        self.insertRow(row)
        self._set_row_model(row, step)
        action = self._action_combo(step.action)
        view = self._view_combo(view_ids or ["main"], step.view_id)
        anchor = self._anchor_combo()
        wait = NoWheelDoubleSpinBox()
        wait.setObjectName("TableSpinBox")
        set_embedded_editor_height(wait)
        wait.setAccessibleName("等待时间（秒）")
        wait.setRange(0, max(3600, float(step.wait_seconds)))
        wait.setDecimals(3)
        wait.setSingleStep(0.5)
        wait.setSuffix(" s")
        wait.setFixedWidth(106)
        wait.setValue(float(step.wait_seconds))
        confirm = QCheckBox("执行前确认")
        confirm.setChecked(step.requires_confirmation)
        parameters = QPushButton("配置参数")
        parameters.setObjectName("TableAction")
        parameters.setMinimumSize(76, 26)
        parameters.clicked.connect(lambda: self._configure_parameters(row))
        editor = _StepEditor(action, view, anchor, wait, confirm, self._row_buttons(row), parameters)
        editor.step_label.set_full_text(step.step_id)
        self.setCellWidget(row, 0, editor)
        self._refresh_anchor_combo(row, anchor_id=step.anchor_id, fallback=anchor_ids)
        self._set_parameter_summary(row, step)
        self._arrange_editor(row)
        editor.activated.connect(lambda: self.setCurrentCell(row, 0))
        action.currentIndexChanged.connect(lambda: self._action_changed(row))
        view.currentIndexChanged.connect(lambda: self._view_changed(row))
        anchor.currentIndexChanged.connect(lambda: self.rows_changed.emit())
        confirm.toggled.connect(lambda: self.rows_changed.emit())
        wait.valueChanged.connect(lambda value: self._wait_changed(row, value))
        self.rows_changed.emit()
        return row

    def insert_action(self, row: int | None = None) -> None:
        """插入普通动作步骤。

        Args:
            row: 插入位置；为空或小于 0 时追加到末尾。
        """

        target = self.rowCount() if row is None or row < 0 else row
        view_id = self._view_ids[0] if self._view_ids else "main"
        view_anchor_ids = self._anchor_ids_for_view(view_id)
        anchor_id = view_anchor_ids[0] if view_anchor_ids else None
        rows = self.rows()
        rows.insert(
            target,
            StepRow(
                step_id=self._next_step_id("step"),
                action="click",
                view_id=view_id,
                anchor_id=anchor_id,
                wait_seconds=self._default_action_wait_seconds,
                match_mode="none",
            ),
        )
        rows = _renumber_steps(rows)
        self.set_steps(
            rows,
            self._anchor_ids,
            self._view_ids,
            anchors_by_view=self._anchors_by_view,
        )
        self.selectRow(target)

    def insert_wait(self, row: int | None = None) -> None:
        """插入等待步骤。"""

        target = self.rowCount() if row is None or row < 0 else row
        rows = self.rows()
        rows.insert(
            target,
            StepRow(
                step_id=self._next_step_id("wait"),
                action="wait",
                wait_seconds=self._default_action_wait_seconds,
            ),
        )
        rows = _renumber_steps(rows)
        self.set_steps(
            rows,
            self._anchor_ids,
            self._view_ids,
            anchors_by_view=self._anchors_by_view,
        )
        self.selectRow(target)

    def rows(self) -> list[StepRow]:
        """返回全部步骤行模型。"""

        return [
            step for row in range(self.rowCount())
            if (step := self._current_step(row)) is not None
        ]

    def _new_combo(self, name: str) -> QComboBox:
        combo = NoWheelComboBox()
        combo.setObjectName("TableComboBox")
        combo.setAccessibleName(name)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.currentTextChanged.connect(combo.setToolTip)
        set_embedded_editor_height(combo)
        return combo

    def _action_combo(self, action: str) -> QComboBox:
        """创建动作下拉框。"""

        combo = self._new_combo("动作")
        combo.setFixedWidth(92)
        for key, label in ACTION_OPTIONS:
            combo.addItem(label, key)
        index = combo.findData(action)
        combo.setCurrentIndex(max(0, index))
        return combo

    def _view_combo(self, view_ids: list[str], view_id: str | None) -> QComboBox:
        """创建视图下拉框。"""

        combo = self._new_combo("视图")
        combo.setMinimumWidth(82)
        combo.setMaximumWidth(150)
        for item in view_ids or ["main"]:
            combo.addItem(item, item)
        index = combo.findData(view_id or "main")
        combo.setCurrentIndex(max(0, index))
        return combo

    def _anchor_combo(self) -> QComboBox:
        """创建锚点下拉框。"""

        combo = self._new_combo("锚点")
        combo.setMinimumWidth(75)
        return combo

    def _anchor_ids_for_view(self, view_id: str | None) -> list[str]:
        """Return anchors available in the selected view."""

        if not self._anchors_by_view:
            return list(self._anchor_ids)
        return list(self._anchors_by_view.get(view_id or "main", []))

    def _view_changed(self, row: int) -> None:
        """Refresh the row anchor choices when its view changes."""

        self._refresh_anchor_combo(row)
        self.rows_changed.emit()

    def _refresh_anchor_combo(
        self, row: int, *, anchor_id: str | None = None, fallback: list[str] | None = None
    ) -> None:
        """更新当前视图下的锚点列表，保留仍可用的选择。"""

        editor = self.row_editor(row)
        combo = editor.anchor
        current = anchor_id or combo.currentData() or ""
        view_id = editor.view.currentData() or "main"
        anchor_ids = self._anchor_ids_for_view(view_id)
        if not self._anchors_by_view and fallback is not None:
            anchor_ids = fallback
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("请选择", "")
        for item in anchor_ids:
            combo.addItem(item, item)
        combo.setCurrentIndex(max(0, combo.findData(current)))
        combo.blockSignals(False)
        combo.setToolTip(combo.currentText())

    def _row_buttons(self, row: int) -> QWidget:
        """创建行操作按钮。"""

        widget = QWidget()
        widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for label, tooltip, danger, callback in [
            ("↑", "上移", False, lambda _checked=False, r=row: self._move_row(r, -1)),
            ("↓", "下移", False, lambda _checked=False, r=row: self._move_row(r, 1)),
            ("×", "删除", True, lambda _checked=False, r=row: self._delete_row(r)),
        ]:
            button = QPushButton(label)
            button.setToolTip(tooltip)
            button.setAccessibleName(tooltip)
            button.setObjectName("TableDanger" if danger else "TableAction")
            button.setFixedSize(28, 26)
            button.clicked.connect(callback)
            layout.addWidget(button)
        return widget

    def _action_changed(self, row: int) -> None:
        """动作变化时同步控件启用状态。"""

        editor = self.row_editor(row)
        stored = self._row_model(row)
        action = str(editor.action.currentData() or "click")
        if stored is None or stored.action == action:
            return
        current = replace(
            stored,
            view_id=str(editor.view.currentData() or "main"),
            anchor_id=editor.anchor.currentData() or None,
            requires_confirmation=editor.confirm.isChecked(),
        )
        updated = self._step_for_action(current, action)
        self._set_row_model(row, updated)
        editor.duration.blockSignals(True)
        editor.duration.setValue(float(updated.wait_seconds))
        editor.duration.blockSignals(False)
        if action == "wait":
            editor.view.setCurrentIndex(max(0, editor.view.findData("main")))
            editor.anchor.setCurrentIndex(0)
        self._set_parameter_summary(row, updated)
        self._arrange_editor(row)
        self.rows_changed.emit()

    def _wait_changed(self, row: int, value: float) -> None:
        stored = self._row_model(row)
        if stored is not None:
            updated = replace(stored, wait_seconds=value)
            self._set_row_model(row, updated)
            self._set_parameter_summary(row, updated)
            self.rows_changed.emit()

    def _configure_parameters(self, row: int) -> None:
        """打开指定步骤的动作参数配置弹窗。

        Args:
            row: 待配置的表格行号。
        """

        step = self._current_step(row)
        if step is None:
            return
        dialog = ActionParameterDialog(
            step,
            context=self._increment_context,
            preview_counter=self._preview_counter,
            default_action_wait_seconds=self._default_action_wait_seconds,
            default_ocr_timeout_seconds=self._default_ocr_timeout_seconds,
            default_ocr_poll_interval_seconds=(
                self._default_ocr_poll_interval_seconds
            ),
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dialog.step()
        self._set_row_model(row, updated)
        self._set_parameter_summary(row, updated)
        self.rows_changed.emit()

    def _current_step(self, row: int) -> StepRow | None:
        """合并行控件和隐藏模型，返回当前步骤。"""

        stored = self._row_model(row)
        if stored is None:
            return None
        editor = self.row_editor(row)
        action = str(editor.action.currentData() or stored.action)
        return replace(
            stored,
            action=action,
            view_id=(
                "main"
                if action == "wait"
                else str(editor.view.currentData() or "main")
            ),
            anchor_id=(
                None
                if action == "wait"
                else editor.anchor.currentData() or None
            ),
            requires_confirmation=editor.confirm.isChecked(),
        )

    def _step_for_action(self, step: StepRow, action: str) -> StepRow:
        """切换动作时清理不适用参数并生成默认配置。"""

        wait_seconds = (
            step.wait_seconds
            if step.action != "wait" and action != "wait"
            else self._default_action_wait_seconds
        )
        updated = StepRow(
            step_id=step.step_id,
            action=action,
            view_id="main" if action == "wait" else step.view_id,
            anchor_id=None if action == "wait" else step.anchor_id,
            wait_seconds=wait_seconds,
            requires_confirmation=step.requires_confirmation,
            recorded_layout=step.recorded_layout if action in {"click", "double_click"} else None,
        )
        if action == "ocr":
            updated.match_mode = "not_empty"
            updated.timeout_seconds = self._default_ocr_timeout_seconds
            updated.poll_interval_seconds = self._default_ocr_poll_interval_seconds
        return updated

    def _set_row_model(self, row: int, step: StepRow) -> None:
        """保存步骤行隐藏模型。"""

        item = self.item(row, 0)
        if item is None:
            item = QTableWidgetItem()
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.setItem(row, 0, item)
        item.setData(Qt.ItemDataRole.UserRole, step)

    def _row_model(self, row: int) -> StepRow | None:
        """读取步骤行隐藏模型。"""

        item = self.item(row, 0)
        if item is None:
            return None
        model = item.data(Qt.ItemDataRole.UserRole)
        return model if isinstance(model, StepRow) else None

    def _set_parameter_summary(self, row: int, step: StepRow) -> None:
        """刷新步骤参数摘要。"""

        summary = _parameter_summary(
            step,
            default_action_wait_seconds=self._default_action_wait_seconds,
            default_ocr_timeout_seconds=self._default_ocr_timeout_seconds,
            default_ocr_poll_interval_seconds=(
                self._default_ocr_poll_interval_seconds
            ),
        )
        editor = self.row_editor(row)
        editor.summary.set_full_text(
            summary if step.action in {"type", "hotkey", "ocr"} else ""
        )

    def _move_row(self, row: int, delta: int) -> None:
        """移动行。"""

        target = row + delta
        if row < 0 or target < 0 or target >= self.rowCount():
            return
        rows = self.rows()
        rows[row], rows[target] = rows[target], rows[row]
        rows = _renumber_steps(rows)
        self.set_steps(
            rows,
            self._anchor_ids,
            self._view_ids,
            anchors_by_view=self._anchors_by_view,
        )
        self.selectRow(target)

    def _delete_row(self, row: int) -> None:
        """删除行。"""

        if 0 <= row < self.rowCount():
            rows = self.rows()
            rows.pop(row)
            self.set_steps(
                _renumber_steps(rows),
                self._anchor_ids,
                self._view_ids,
                anchors_by_view=self._anchors_by_view,
            )
            if self.rowCount() > 0:
                self.selectRow(min(row, self.rowCount() - 1))

    def _next_step_id(self, prefix: str) -> str:
        """生成步骤 ID。"""

        existing = {
            model.step_id
            for row in range(self.rowCount())
            if (model := self._row_model(row)) is not None
        }
        index = 1
        while f"{prefix}_{index}" in existing:
            index += 1
        return f"{prefix}_{index}"
