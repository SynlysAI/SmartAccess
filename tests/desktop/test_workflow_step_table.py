from __future__ import annotations

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import (  # noqa: E402
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QPushButton,
)

from smartaccess.bootstrap import build_runtime_facade  # noqa: E402
from smartaccess.desktop.pages.workflow_page import WorkflowPage  # noqa: E402
from smartaccess.desktop.widgets.workflow_step_table import (  # noqa: E402
    ActionParameterDialog,
    IncrementRuleDialog,
    InputValueEditor,
    StepRow,
    WorkflowStepTable,
)
from smartaccess.shared.config.settings import AppSettings  # noqa: E402

_APP: QApplication | None = None
DEVICE_ID = "氟基-2236实验室-元能极片电阻仪-01"


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _combo_values(combo: QComboBox) -> list[str]:
    return [str(combo.itemData(index) or "") for index in range(combo.count())]


def _anchor(anchor_id: str) -> dict:
    return {
        "id": anchor_id,
        "action_region": {
            "pixel": {"x": 1, "y": 2, "width": 30, "height": 20},
            "normalized": {"x": 0.01, "y": 0.02, "width": 0.1, "height": 0.1},
        },
        "supported_actions": ["click"],
    }


def test_anchor_options_follow_selected_view() -> None:
    _app()
    table = WorkflowStepTable()
    table.set_steps(
        [StepRow(step_id="s1", action="click", view_id="main", anchor_id="main_box")],
        ["main_box", "dialog_button"],
        ["main", "view_1"],
        anchors_by_view={
            "main": ["main_box"],
            "view_1": ["dialog_button"],
        },
    )

    view = table.row_editor(0).view
    anchor = table.row_editor(0).anchor
    assert isinstance(view, QComboBox)
    assert isinstance(anchor, QComboBox)
    assert _combo_values(anchor) == ["", "main_box"]

    view.setCurrentIndex(view.findData("view_1"))

    anchor = table.row_editor(0).anchor
    assert isinstance(anchor, QComboBox)
    assert _combo_values(anchor) == ["", "dialog_button"]
    assert anchor.currentData() == ""


def test_wait_has_an_inline_duration_and_hides_target_controls() -> None:
    app = _app()
    table = WorkflowStepTable()
    table.set_steps([
        StepRow("wait_1", "wait", wait_seconds=0.123456, requires_confirmation=True),
    ], ["main_box"])
    table.show()
    app.processEvents()
    editor = table.row_editor(0)
    assert not editor.anchor.isVisible()
    assert editor.duration.isVisible() and editor.duration.isEnabled()
    assert table.rows()[0].wait_seconds == 0.123456
    editor.duration.setValue(6.5)
    row = table.rows()[0]
    assert (row.action, row.view_id, row.anchor_id, row.wait_seconds) == ("wait", "main", None, 6.5)
    assert row.requires_confirmation
    table.close()


def test_insert_wait_after_a_selected_step() -> None:
    _app()
    table = WorkflowStepTable()
    table.set_steps([], ["main_box"])
    table.insert_action(0)
    table.insert_action(1)
    table.selectRow(0)
    table.insert_wait(table.currentRow() + 1)
    assert [row.action for row in table.rows()] == ["click", "wait", "click"]
    assert table.currentRow() == 1


def test_type_step_keeps_its_input_mode_and_wait_keeps_its_duration() -> None:
    _app()
    table = WorkflowStepTable()
    table.set_steps([
        StepRow("sample_id", "type", anchor_id="input", input_mode="incrementing"),
        StepRow("wait_1", "wait", wait_seconds=1.0),
    ], ["input"])
    type_row, wait_row = table.rows()
    assert type_row.input_mode == "incrementing"
    assert type_row.anchor_id == "input"
    assert wait_row.input_mode == "free"
    assert wait_row.wait_seconds == 1.0


def test_increment_rule_round_trips_without_resetting_to_default() -> None:
    _app()
    custom_rule = {
        "pattern": "{workflow_id}-{counter:02d}",
        "start": 0,
        "width": 2,
        "sequence_key": "sample_name",
        "date_format": "%Y-%m-%d",
        "min_value": 0,
        "max_value": 100,
        "cycle": True,
    }
    table = WorkflowStepTable()
    table.set_steps(
        [
            StepRow(
                step_id="sample_id",
                action="type",
                anchor_id="input",
                input_mode="incrementing",
                increment_rule=custom_rule,
            )
        ],
        ["input"],
    )

    row = table.rows()[0]

    assert row.value is None
    assert row.input_mode == "incrementing"
    assert row.increment_rule == custom_rule


def test_parameters_button_saves_incrementing_input(monkeypatch) -> None:
    _app()
    table = WorkflowStepTable()
    table.set_steps([StepRow("sample_id", "type", anchor_id="input", value="abc")], ["input"])

    def choose_incrementing(dialog):
        mode = dialog._input_mode
        assert isinstance(mode, QComboBox)
        mode.setCurrentIndex(mode.findData("incrementing"))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ActionParameterDialog, "exec", choose_incrementing)
    assert table.rows()[0].value == "abc"
    table.row_editor(0).parameters.click()
    row = table.rows()[0]
    assert row.value is None
    assert row.input_mode == "incrementing"
    assert row.increment_rule["pattern"] == "{device_id}-{author}-{date}-{counter:03d}"


def test_increment_rule_dialog_updates_width_and_validates_pattern() -> None:
    app = _app()
    dialog = IncrementRuleDialog(
        {
            "pattern": "{workflow_id}-{counter:03d}",
            "start": 1,
            "width": 3,
            "sequence_key": "sample_name",
            "date_format": "%Y-%m-%d",
            "max_value": 10,
            "cycle": True,
        },
        {"workflow_id": "wf_demo"},
    )
    pattern = dialog._pattern

    dialog._width.setValue(4)
    app.processEvents()

    assert pattern.text() == "{workflow_id}-{counter:04d}"
    assert dialog.rule()["width"] == 4
    assert dialog.rule()["sequence_key"] == "sample_name"
    assert dialog.rule()["date_format"] == "%Y-%m-%d"
    assert dialog.rule()["max_value"] == 10
    assert dialog.rule()["cycle"] is True

    pattern.setText("{workflow_id}")
    app.processEvents()
    ok = dialog._buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert ok is not None
    assert ok.isEnabled() is False


def test_increment_value_editor_config_button_is_visible_for_incrementing() -> None:
    _app()
    editor = InputValueEditor(input_mode="incrementing")
    buttons = editor.findChildren(QPushButton)

    assert any(button.text() for button in buttons)
    assert editor.increment_rule() == {
        "pattern": "{device_id}-{author}-{date}-{counter:03d}",
        "start": 1,
        "width": 3,
        "sequence_key": "default",
        "date_format": "%Y%m%d",
        "min_value": None,
        "max_value": None,
        "cycle": False,
    }


def test_workflow_page_passes_view_anchor_mapping(tmp_path) -> None:
    _app()
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path))
    facade.create_calibration(
        device_id=DEVICE_ID,
        title_contains="Main",
        capture_width=800,
        capture_height=600,
        anchors=[],
        views=[
            {
                "view_id": "main",
                "window_signature": {"title_contains": "Main"},
                "anchors": [_anchor("main_box")],
            },
            {
                "view_id": "view_1",
                "window_signature": {"title_contains": "Dialog"},
                "anchors": [_anchor("dialog_button")],
            },
        ],
    )
    page = WorkflowPage(facade)
    page._steps.insert_action(0)

    view = page._steps.row_editor(0).view
    anchor = page._steps.row_editor(0).anchor
    assert isinstance(view, QComboBox)
    assert isinstance(anchor, QComboBox)
    assert _combo_values(anchor) == ["", "main_box"]

    view.setCurrentIndex(view.findData("view_1"))

    anchor = page._steps.row_editor(0).anchor
    assert isinstance(anchor, QComboBox)
    assert _combo_values(anchor) == ["", "dialog_button"]

def test_step_controls_fit_and_remain_usable_after_wrapping() -> None:
    app = _app()
    table = WorkflowStepTable()
    anchor = "main_toolbar_button_" * 12
    table.set_steps([
        StepRow("read", "ocr", anchor_id=anchor, expected_text="状态就绪", match_mode="contains"),
        StepRow("click", "click", anchor_id=anchor),
        StepRow("pause", "wait", wait_seconds=4),
    ], [anchor])
    table.resize(760, 440)
    table.show()
    app.processEvents()
    regular_height = table.rowHeight(0)
    table.resize(435, 440)
    app.processEvents()
    editor = table.row_editor(0)
    assert table.rowHeight(0) > regular_height
    assert table.horizontalScrollBar().maximum() == 0
    assert editor.layout().minimumSize().width() <= editor.width()
    assert editor.anchor.currentData() == anchor
    for button in editor.findChildren(QPushButton):
        assert button.isVisible()
        assert editor.rect().contains(button.mapTo(editor, button.rect().bottomRight()))
    next(button for button in editor.findChildren(QPushButton) if button.accessibleName() == "下移").click()
    assert [step.action for step in table.rows()] == ["click", "ocr", "wait"]
    assert table.rows()[1].expected_text == "状态就绪"
    table.close()
