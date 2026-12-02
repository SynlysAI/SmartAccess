"""M-UI UI-2：能力访谈向导复用已有引擎，逐条确认后保存 / 激活；设备列表显示能力徽标。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QDialog, QApplication, QMessageBox  # noqa: E402

from smartaccess.bootstrap import build_runtime_facade  # noqa: E402
from smartaccess.desktop.pages import calibration_page as calibration_module  # noqa: E402
from smartaccess.desktop.widgets import capability_dialogs  # noqa: E402
from smartaccess.desktop.widgets.capability_dialogs import (  # noqa: E402
    _CHOICES,
    CapabilityDetailDialog,
    CapabilityInterviewDialog,
    format_instrument_info,
)
from smartaccess.runtime.application.ports import OcrReading  # noqa: E402
from smartaccess.shared.config.settings import AppSettings  # noqa: E402
from smartaccess.shared.contracts import AnchorsContract, load_yaml_contract  # noqa: E402
from smartaccess.station.capability import capability_path  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "docs/contracts/examples/serial_debug_assistant_udp"
SERIAL = "serial_debug_assistant_udp"

_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def _wait_until(predicate, timeout: float = 15.0) -> None:
    app = _app()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


class FakeGenerator:
    def __init__(self, raw: dict) -> None:
        self.raw = raw
        self.prompts: list[str] = []

    def draft_capability_profile(self, prompt: str, context: dict) -> dict:
        self.prompts.append(prompt)
        return self.raw


def _raw_draft() -> dict:
    return {
        "display_name": "串口调试助手",
        "actions": [
            {
                "anchor_id": "protocol_udp_tab",
                "id": "select_udp_mode",
                "kind": "command",
                "summary": "切换到 UDP 页签",
                "risk_class": "R1",
                "confidence": 0.9,
                "rationale": ["UIA: TabItem"],
            },
            {
                "anchor_id": "local_port_input",
                "id": "set_local_port",
                "kind": "parameter",
                "summary": "设置本地端口",
                "risk_class": "R1",
                "parameters": [
                    {"name": "value", "type": "number", "unit": "端口", "range": [1024, 65535]}
                ],
                "confidence": 0.7,
            },
            {
                "anchor_id": "open_udp_service_button",
                "id": "open_udp_service",
                "kind": "command",
                "summary": "打开 UDP 服务",
                "risk_class": "R2",
                "requires_confirmation": True,
                "confidence": 0.55,
            },
        ],
        "data_products": [
            {"id": "udp_log", "format": "txt", "produced_by": "open_udp_service"}
        ],
    }


def _facade(tmp_path: Path, *, with_ai: bool = True):
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))
    facade.save_instrument(load_yaml_contract(EXAMPLE / "anchors.yaml", AnchorsContract))
    facade.providers()["automation"]._window_title = "串口调试助手"
    facade._orchestrator._observer._vision.read_roi_text = (
        lambda *, screenshot, anchor, roi=None: OcrReading(roi=anchor.id, text="8889", confidence=0.9)
    )
    if with_ai:
        facade._ai_generator = FakeGenerator(_raw_draft())
    else:
        facade._ai_generator = None
    return facade


def _open_draft_page(dialog: CapabilityInterviewDialog) -> None:
    _wait_until(lambda: dialog._scan is not None and not dialog._status.text().startswith("正在扫描"))
    dialog._prompt.setPlainText("UDP 回环测试")
    dialog._go_next()
    _wait_until(lambda: dialog._draft is not None)


def test_wizard_scans_then_generates_draft_and_requires_every_decision(tmp_path: Path) -> None:
    _app()
    facade = _facade(tmp_path)
    dialog = CapabilityInterviewDialog(facade, SERIAL)

    _wait_until(lambda: dialog._scan is not None and dialog._stack.currentIndex() == 0)
    assert "扫描结果" in dialog._scan_summary.text()
    assert "锚点: " in dialog._scan_summary.text()
    assert dialog._next_btn.isEnabled()

    dialog._prompt.setPlainText("UDP 回环测试")
    dialog._go_next()
    _wait_until(lambda: dialog._draft is not None)

    assert facade._ai_generator.prompts == ["UDP 回环测试"]  # type: ignore[union-attr]
    assert dialog._stack.currentIndex() == 1
    assert dialog._confirm_table.rowCount() == 3
    assert dialog._progress.text() == "已处理 0 / 3"
    assert dialog._next_btn.isEnabled() is False  # 未处理完不能保存

    combo = dialog._combo(0)
    assert combo is not None
    combo.setCurrentIndex(_CHOICES.index("接受"))
    assert dialog._decisions["protocol_udp_tab"].decision == "accept"
    assert dialog._next_btn.isEnabled() is False

    dialog._accept_high_confidence()
    assert set(dialog._decisions) == {"protocol_udp_tab", "local_port_input"}
    assert dialog._next_btn.isEnabled() is False  # 0.55 置信度仍待人工

    low = dialog._combo(2)
    assert low is not None
    low.setCurrentIndex(_CHOICES.index("排除"))
    assert dialog._next_btn.isEnabled()

    dialog._go_next()
    assert dialog._stack.currentIndex() == 2
    assert "排除: " in dialog._save_summary.text()
    assert dialog._close_btn.text() == "关闭"  # 未保存前关闭 = 取消

    dialog._save(activate=False)
    saved = dialog.saved
    assert saved is not None and saved.lifecycle == "draft"
    assert dialog._close_btn.text() == "完成"  # 保存成功后关闭 = 完成（accept）
    assert capability_path(tmp_path, SERIAL).exists()
    stored = facade.capabilities.get(SERIAL) if facade.capabilities else None
    assert stored is not None and stored.lifecycle == "draft"
    assert stored.revision == saved.revision
    assert [a.id for a in stored.actions] == ["select_udp_mode", "set_local_port"]
    assert stored.safety.excluded_actions == ["open_udp_service_button"]
    assert stored.data_products == []  # 产物依附于被排除的动作
    assert "lifecycle=draft" in dialog._save_result.text()
    dialog.close()


def test_modify_goes_through_overrides_and_safety_recheck(tmp_path: Path, monkeypatch) -> None:
    _app()

    class FakeEdit:
        def __init__(self, action, parent) -> None:
            self.action = action

        def exec(self):
            return QDialog.DialogCode.Accepted

        def overrides(self):
            return {"risk_class": "R2", "requires_confirmation": True}

    monkeypatch.setattr(capability_dialogs, "ActionEditDialog", FakeEdit)
    facade = _facade(tmp_path)
    dialog = CapabilityInterviewDialog(facade, SERIAL)
    _open_draft_page(dialog)

    combo = dialog._combo(1)
    assert combo is not None
    combo.setCurrentIndex(_CHOICES.index("修改…"))
    assert dialog._decisions["local_port_input"].decision == "modify"
    assert dialog._decisions["local_port_input"].overrides == {
        "risk_class": "R2",
        "requires_confirmation": True,
    }
    dialog._accept_high_confidence()
    low = dialog._combo(2)
    assert low is not None
    low.setCurrentIndex(_CHOICES.index("接受"))
    dialog._go_next()
    dialog._save(activate=False)

    stored = facade.capabilities.get(SERIAL)
    modified = next(a for a in stored.actions if a.id == "set_local_port")  # type: ignore[union-attr]
    assert modified.risk_class == "R2" and modified.requires_confirmation is True

    # 把修改改成违规（R2 不需确认）：apply_decisions 的安全复核必须拒绝
    dialog._overrides.clear()
    dialog._decisions["local_port_input"] = capability_dialogs.ActionDecision(
        "modify", {"risk_class": "R2", "requires_confirmation": False}
    )
    dialog._save(activate=False)
    assert "未保存" in dialog._save_result.text()


def test_wizard_degrades_when_ai_is_unavailable(tmp_path: Path) -> None:
    _app()
    facade = _facade(tmp_path, with_ai=False)
    dialog = CapabilityInterviewDialog(facade, SERIAL)
    _wait_until(lambda: dialog._scan is not None and dialog._status.text())

    assert dialog._next_btn.isEnabled() is False
    assert "AI 多模态能力未配置" in dialog._status.text()
    assert dialog._draft is None
    dialog.close()


def test_save_and_activate_requires_human_confirmation(tmp_path: Path, monkeypatch) -> None:
    _app()
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    answers = iter([False, True])
    monkeypatch.setattr(capability_dialogs, "_confirm_activation", lambda *args: next(answers))
    facade = _facade(tmp_path)
    dialog = CapabilityInterviewDialog(facade, SERIAL)
    _open_draft_page(dialog)
    dialog._accept_high_confidence()
    for row in range(dialog._confirm_table.rowCount()):
        combo = dialog._combo(row)
        assert combo is not None
        if combo.currentText() == "待处理":
            combo.setCurrentIndex(_CHOICES.index("接受"))
    dialog._go_next()

    dialog._save(activate=True)  # 第一次人工取消：不落盘
    assert dialog.saved is None
    assert not capability_path(tmp_path, SERIAL).exists()

    dialog._save(activate=True)  # 第二次确认：草稿落盘并激活
    assert dialog.saved is not None and dialog.saved.lifecycle == "draft"
    assert dialog.activated is not None and dialog.activated.lifecycle == "active"
    assert facade.capabilities.get(SERIAL).lifecycle == "active"  # type: ignore[union-attr]
    assert "人工确认" in dialog._save_result.text()


def test_detail_dialog_shows_contract_fields_and_activates_draft(tmp_path: Path, monkeypatch) -> None:
    _app()
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: None)
    monkeypatch.setattr(capability_dialogs, "_confirm_activation", lambda *args: True)
    facade = _facade(tmp_path)
    dialog = CapabilityInterviewDialog(facade, SERIAL)
    _open_draft_page(dialog)
    dialog._accept_high_confidence()
    for row in range(dialog._confirm_table.rowCount()):
        combo = dialog._combo(row)
        assert combo is not None
        if combo.currentText() == "待处理":
            combo.setCurrentIndex(_CHOICES.index("接受"))
    dialog._go_next()
    dialog._save(activate=False)

    detail = CapabilityDetailDialog(facade, SERIAL)
    assert detail._pill.text() == "草稿"
    assert detail._pill.property("state") == "warning"
    assert "instrument: {" not in detail._meta.text()
    assert "仪器: " in detail._meta.text()
    assert detail._actions.rowCount() == 3
    assert detail._actions.item(0, 0).text() == "select_udp_mode"
    assert detail._actions.item(2, 3).text() == "R2"
    assert detail._products.rowCount() == 1
    assert dialog.saved.revision in detail._meta.text()  # type: ignore[union-attr]
    assert detail._activate_btn.isEnabled()

    detail._activate()
    assert detail.activated is not None and detail.activated.lifecycle == "active"
    assert detail._pill.text() == "已激活"
    assert detail._activate_btn.isEnabled() is False


def test_format_instrument_info_is_readable_not_json() -> None:
    assert format_instrument_info({}) == "-"
    text = format_instrument_info(
        {"vendor": "Renishaw", "model": "inVia", "software_version": None, "extra": {"firmware": "1.2"}}
    )
    assert text == "厂商: Renishaw、型号: inVia、extra（固件: 1.2）"


def test_calibration_page_lists_capability_badge_and_opens_wizard(tmp_path: Path, monkeypatch) -> None:
    _app()
    opened: list[tuple[str, str]] = []
    warnings: list[str] = []

    class FakeWizard:
        saved = None

        def __init__(self, facade, device_id, parent=None) -> None:
            opened.append((device_id, type(facade).__name__))

        def exec(self):
            return 0

    monkeypatch.setattr(calibration_module, "CapabilityInterviewDialog", FakeWizard)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args[2]))
    facade = _facade(tmp_path)
    page = calibration_module.CalibrationPage(facade)
    page._refresh_instruments()

    assert "能力未编写" in page._instruments.item(0).text()

    # 未保存的设备：向导不会打开，给出提示
    page._device_id.setText("不存在的设备")
    page._capability_interview()
    assert opened == [] and warnings and "锚点配置并保存" in warnings[0]

    page._device_id.setText(SERIAL)
    page._capability_interview()
    assert opened == [(SERIAL, "RuntimeFacade")]

    # 表单没填设备 ID 时回退到设备列表当前选中项
    page._device_id.setText("")
    page._instruments.setCurrentRow(0)
    page._capability_interview()
    assert opened[-1] == (SERIAL, "RuntimeFacade")

    # 落盘一份 draft 后，列表徽标与颜色随之变化
    scan = facade.scan_instrument_capability(SERIAL, use_uia=False)
    draft = facade.draft_capability(scan, "")
    facade.save_capability_draft(
        draft, {a.action.anchor_id: {"decision": "accept"} for a in draft.actions}
    )
    page._refresh_instruments()
    assert "能力 draft" in page._instruments.item(0).text()


def test_calibration_page_places_capability_actions_under_saved_devices(tmp_path: Path, monkeypatch) -> None:
    """设备级入口放在左侧「已保存设备」列表下方：能力访谈 + 能力详情；锚点工具栏不再重复。"""

    _app()
    from PyQt6.QtWidgets import QPushButton  # noqa: PLC0415

    opened: list[str] = []
    warnings: list[str] = []

    class FakeDetail:
        def __init__(self, facade, device_id, parent=None) -> None:
            opened.append(device_id)

        def exec(self):
            return 0

    monkeypatch.setattr(calibration_module, "CapabilityDetailDialog", FakeDetail)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args[2]))
    page = calibration_module.CalibrationPage(_facade(tmp_path))
    page._refresh_instruments()

    buttons = {b.text(): b for b in page.findChildren(QPushButton)}
    interview_buttons = [b for b in page.findChildren(QPushButton) if b.text() == "能力访谈"]
    assert len(interview_buttons) == 1
    assert interview_buttons[0].objectName() == "Secondary"
    assert buttons["能力详情"].objectName() == "Secondary"
    # 锚点工具栏只剩锚点级动作
    assert [b.text() for b in page.findChildren(QPushButton) if b.objectName() == "TableToolbarButton"] == [
        "添加锚点",
        "AI辅助接入",
        "校验预览",
    ]

    # 未选中设备：详情不打开，给出提示
    page._device_id.setText("")
    page._instruments.setCurrentRow(-1)
    buttons["能力详情"].click()
    assert opened == [] and warnings and "选中一台设备" in warnings[0]

    # 选中设备后打开详情
    page._instruments.setCurrentRow(0)
    buttons["能力详情"].click()
    assert opened == [SERIAL]
