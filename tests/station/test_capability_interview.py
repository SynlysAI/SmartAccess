"""M1-8：AI 能力访谈引擎——扫描、归一化、逐条确认、落盘、draft 拒绝执行。"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.adapters.ai_generator import SmartAccessAiGenerator
from smartaccess.runtime.application.ports import OcrReading, WindowInfo
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import (
    AnchorsContract,
    InstrumentCapability,
    load_yaml_contract,
)
from smartaccess.station.capability import (
    CapabilityError,
    activate_capability,
    capability_path,
    load_capability,
    save_capability,
)
from smartaccess.station.capability_interview import (
    ActionDecision,
    UiAControl,
    apply_decisions,
    normalize_capability_draft,
    scan_instrument,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "docs/contracts/examples/serial_debug_assistant_udp"
SERIAL = "serial_debug_assistant_udp"
SECRET = "interview-test-secret"
OCR_TEXT = {
    "local_port_input": "本地端口 8889",
    "open_udp_service_button": "打开UDP服务 已打开",
    "send_text_input": "发送文本",
    "send_button": "发送",
}


def _profile() -> AnchorsContract:
    return load_yaml_contract(EXAMPLE / "anchors.yaml", AnchorsContract)


def _png(width: int = 1280, height: int = 860) -> bytes:
    import cv2

    image = np.full((height, width, 3), 200, dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    return encoded.tobytes()


def _ocr(_capture: bytes, anchor) -> OcrReading:
    return OcrReading(roi=anchor.id, text=OCR_TEXT.get(anchor.id, ""), confidence=0.9)


def _uia(_window: WindowInfo) -> list[UiAControl]:
    return [
        UiAControl(control_type="TabItem", name="UDP", left=46, top=86, width=138, height=34),
        UiAControl(control_type="Edit", name="本地端口", automation_id="txtPort",
                   left=174, top=142, width=110, height=28),
        UiAControl(control_type="Button", name="打开UDP服务", left=304, top=138,
                   width=118, height=34),
        UiAControl(control_type="Edit", name="发送区", left=46, top=670, width=792, height=72),
        UiAControl(control_type="Button", name="发送", left=862, top=686, width=112, height=42),
    ]


def _window() -> WindowInfo:
    return WindowInfo(title="串口调试助手", width=1280, height=860, matched=True)


# ---------------------------------------------------------------------- scan
def test_scan_collects_crops_ocr_and_uia_hints() -> None:
    scan = scan_instrument(
        _profile(), capture=_png(), window=_window(), ocr=_ocr, uia=_uia
    )
    assert scan.uia_available is True
    assert scan.window_width == 1280 and scan.window_height == 860
    assert scan.window_image_base64

    port = scan.anchor("local_port_input")
    assert port is not None
    assert port.ocr_text == "本地端口 8889"
    assert port.uia is not None
    assert port.uia.control_type == "Edit"
    assert port.uia.overlap_ratio > 0.95
    assert port.suggested_kind == "parameter"
    assert port.crop_base64
    import cv2

    crop = cv2.imdecode(np.frombuffer(base64.b64decode(port.crop_base64), np.uint8), cv2.IMREAD_COLOR)
    assert crop is not None and crop.shape[0] > 0 and crop.shape[1] > 0

    open_button = scan.anchor("open_udp_service_button")
    assert open_button is not None and open_button.uia is not None
    assert open_button.suggested_kind == "command"
    assert open_button.has_observe_region is True

    payload = json.dumps(scan.to_prompt_payload(), ensure_ascii=False)
    assert "base64" not in payload  # 给模型的上下文不带图片本体
    assert payload.count("anchor_id") >= 5


def test_scan_degrades_without_capture_and_uia() -> None:
    scan = scan_instrument(_profile())
    assert scan.uia_available is False
    assert any("no window capture" in warning for warning in scan.warnings)
    assert any("UIA reader not provided" in warning for warning in scan.warnings)
    assert scan.window_image_base64 is None
    port = scan.anchor("local_port_input")
    assert port is not None
    assert port.crop_base64 is None and port.ocr_text is None
    assert port.suggested_kind == "parameter"  # supported_actions 含 type


def test_uia_reader_failure_only_degrades() -> None:
    def boom(_window: WindowInfo) -> list[UiAControl]:
        raise RuntimeError("pywinauto is not installed")

    scan = scan_instrument(_profile(), window=_window(), uia=boom)
    assert scan.uia_available is False
    assert any("UIA unavailable" in warning for warning in scan.warnings)


# -------------------------------------------------------------------- draft
def _raw_draft() -> dict:
    """一份「正常」的模型输出：与示例工作流兼容，激活后即可执行。"""

    return {
        "display_name": "串口调试助手",
        "notes": "给工程师：端口范围请按实际确认",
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
                "confidence": 0.8,
            },
            {
                "anchor_id": "send_text_input",
                "id": "input_udp_payload",
                "kind": "parameter",
                "summary": "填写待发送文本",
                "risk_class": "R1",
                "parameters": [{"name": "value", "type": "string"}],
                "confidence": 0.6,
            },
            {
                "anchor_id": "send_button",
                "id": "send_payload",
                "kind": "command",
                "summary": "点击发送",
                "risk_class": "R1",
                "confidence": 0.85,
            },
        ],
        "data_products": [
            {"id": "udp_log", "format": "txt", "produced_by": "send_payload"},
        ],
        "excluded_actions": ["laser_on"],
    }


def _raw_draft_adversarial() -> dict:
    """在正常输出上叠加各类错误，验证夹紧与丢弃。"""

    raw = _raw_draft()
    actions = raw["actions"]
    actions[1]["risk_class"] = "R3"  # 永远不允许 → 夹到 R2
    actions[1]["parameters"] = [
        {"name": "value", "type": "number", "range": [65535, 1024]}  # 非法 → 丢弃后补默认
    ]
    actions[2]["risk_class"] = "R0"  # 低于锚点 R1 → 抬到 R1（R2 规则随之不再触发）
    actions[2]["requires_confirmation"] = False
    actions[3]["id"] = "set_local_port"  # 重复 id → 改名
    actions[3]["kind"] = "bogus"  # 非法 kind → 推断
    actions[3]["parameters"] = [
        {"name": "value", "type": "number", "allowed_values": ["a"]}  # 非法 → 丢弃
    ]
    actions[3].pop("confidence")  # 缺 confidence → 0.5
    actions[4]["preconditions"] = [{"anchor_id": "nowhere", "state": "visible"}]
    actions.extend(
        [
            {  # 同锚点第二条 → 丢弃
                "anchor_id": "open_udp_service_button",
                "id": "read_service_state",
                "kind": "query",
                "summary": "读状态",
                "risk_class": "R0",
                "confidence": 0.5,
            },
            {  # 未知锚点 → 丢弃
                "anchor_id": "ghost_anchor",
                "id": "ghost",
                "kind": "command",
                "risk_class": "R0",
            },
        ]
    )
    raw["data_products"].append({"id": "ghost_product", "format": "csv", "produced_by": "ghost"})
    raw["excluded_actions"].insert(0, "send_payload")  # 也是已声明动作 → 从排除里丢弃
    return raw


def test_normalize_clamps_drops_and_explains() -> None:
    scan = scan_instrument(_profile(), capture=_png(), window=_window(), ocr=_ocr, uia=_uia)
    draft = normalize_capability_draft(_raw_draft_adversarial(), scan)
    by_anchor = {item.action.anchor_id: item for item in draft.actions}

    assert set(by_anchor) == {
        "protocol_udp_tab",
        "local_port_input",
        "open_udp_service_button",
        "send_text_input",
        "send_button",
    }
    port = by_anchor["local_port_input"]
    assert port.action.risk_class == "R2"
    assert port.action.requires_confirmation is True
    assert port.action.parameters == [] or port.action.parameters[0].name == "value"
    assert port.action.kind == "parameter"
    assert any("clamped to R2" in note for note in port.rationale)
    assert any("dropped" in note for note in port.rationale)
    assert port.needs_review is True

    open_button = by_anchor["open_udp_service_button"]
    assert open_button.action.risk_class == "R1"
    assert any("raised from R0" in note for note in open_button.rationale)

    payload = by_anchor["send_text_input"]
    assert payload.action.id == "set_local_port_2"
    assert payload.action.kind == "parameter"
    assert payload.action.parameters[0].name == "value"
    assert payload.confidence == 0.5 and payload.needs_review is True

    send = by_anchor["send_button"]
    assert send.action.preconditions == []
    assert any("unknown anchor dropped" in note for note in send.rationale)

    assert draft.display_name == "串口调试助手"
    assert draft.model_reasoning == "给工程师：端口范围请按实际确认"
    assert [p.id for p in draft.data_products] == ["udp_log"]
    assert draft.excluded_actions == ["laser_on"]
    joined = "\n".join(draft.warnings)
    assert "unknown anchor_id 'ghost_anchor'" in joined
    assert "already has an action" in joined
    assert "produced_by 'ghost'" in joined
    assert "'send_payload' is also a drafted action" in joined

    table = draft.to_confirm_table()
    assert len(table) == 5
    assert {"anchor_id", "action", "confidence", "rationale", "needs_review"} <= set(table[0])


def test_normalize_rejects_non_object() -> None:
    scan = scan_instrument(_profile())
    with pytest.raises(ValueError):
        normalize_capability_draft(["not", "an", "object"], scan)  # type: ignore[arg-type]


# ---------------------------------------------------------------- decisions
def _accept_all(draft) -> dict[str, ActionDecision]:
    return {item.action.anchor_id: ActionDecision(decision="accept") for item in draft.actions}


def test_apply_decisions_requires_every_drafted_action() -> None:
    scan = scan_instrument(_profile())
    draft = normalize_capability_draft(_raw_draft(), scan)
    decisions = _accept_all(draft)
    decisions.pop("send_button")
    with pytest.raises(ValueError, match="send_button"):
        apply_decisions(draft, decisions, profile=_profile())
    with pytest.raises(ValueError, match="invalid decision"):
        apply_decisions(
            draft, {**_accept_all(draft), "send_button": {"decision": "maybe"}}, profile=_profile()
        )


def test_apply_decisions_reject_exclude_modify_and_save_as_draft(tmp_path: Path) -> None:
    profile = _profile()
    scan = scan_instrument(profile)
    draft = normalize_capability_draft(_raw_draft(), scan)
    decisions = _accept_all(draft)
    decisions["send_button"] = ActionDecision(decision="exclude")
    decisions["local_port_input"] = ActionDecision(
        decision="modify",
        overrides={
            "risk_class": "R1",
            "requires_confirmation": False,
            "parameters": [
                {"name": "value", "type": "number", "unit": "端口", "range": [1024, 65535]}
            ],
        },
    )
    decisions["protocol_udp_tab"] = ActionDecision(decision="reject")

    capability = apply_decisions(draft, decisions, profile=profile)
    assert capability.lifecycle == "draft"
    ids = {action.id for action in capability.actions}
    assert ids == {"set_local_port", "open_udp_service", "input_udp_payload"}
    assert capability.safety.excluded_actions == ["laser_on", "send_button"]
    port = next(a for a in capability.actions if a.id == "set_local_port")
    assert port.risk_class == "R1" and port.parameters[0].range == [1024.0, 65535.0]

    path = capability_path(tmp_path, SERIAL)
    saved = save_capability(capability, path, anchors=profile)
    assert saved.revision == saved.content_revision
    reloaded = load_capability(path, anchors=profile)
    assert reloaded.lifecycle == "draft"
    assert reloaded.revision == saved.revision
    assert yaml.safe_load(path.read_text("utf-8"))["lifecycle"] == "draft"

    activated = activate_capability(path, anchors=profile)
    assert activated.lifecycle == "active"
    assert activated.revision != saved.revision  # 状态变了，版本必须变
    with pytest.raises(CapabilityError, match="only draft"):
        activate_capability(path, anchors=profile)


def test_modify_cannot_break_safety_rules() -> None:
    profile = _profile()
    draft = normalize_capability_draft(_raw_draft(), scan_instrument(profile))
    decisions = _accept_all(draft)
    decisions["send_button"] = ActionDecision(decision="modify", overrides={"risk_class": "R3"})
    with pytest.raises(ValueError, match="R3"):
        apply_decisions(draft, decisions, profile=profile)
    decisions["send_button"] = ActionDecision(
        decision="modify", overrides={"risk_class": "R2", "requires_confirmation": False}
    )
    with pytest.raises(ValueError, match="requires_confirmation"):
        apply_decisions(draft, decisions, profile=profile)
    decisions["send_button"] = ActionDecision(decision="modify", overrides={"anchor_id": "ghost"})
    with pytest.raises((ValueError, CapabilityError)):
        apply_decisions(draft, decisions, profile=profile)


def test_apply_decisions_accepts_plain_dicts() -> None:
    profile = _profile()
    draft = normalize_capability_draft(_raw_draft(), scan_instrument(profile))
    decisions = {item.action.anchor_id: {"decision": "accept"} for item in draft.actions}
    capability = apply_decisions(draft, decisions, profile=profile)
    assert len(capability.actions) == 5


# ------------------------------------------------- facade + prepare_run gate
class FakeGenerator:
    """返回固定 JSON 的生成器，模拟 ``draft_capability_profile``。"""

    def __init__(self, raw: dict) -> None:
        self.raw = raw
        self.calls: list[dict] = []

    def draft_capability_profile(self, prompt: str, context: dict) -> dict:
        self.calls.append({"prompt": prompt, "context_keys": sorted(context)})
        return self.raw


def _facade(tmp_path: Path):
    facade = build_runtime_facade(
        AppSettings(workspace_dir=tmp_path, ocr_mode="stub")
    )
    facade.save_instrument(load_yaml_contract(EXAMPLE / "anchors.yaml", AnchorsContract))
    facade.providers()["automation"]._window_title = "串口调试助手"
    facade._orchestrator._observer._vision.read_roi_text = _ocr
    return facade


def test_draft_capability_flows_through_facade_and_shares_store(tmp_path: Path) -> None:
    """门面链路：扫描 → 草稿 → 落盘 draft → 共享存储可见 → 激活后版本变化。"""

    facade = _facade(tmp_path)
    assert facade.capabilities is not None
    generator = FakeGenerator(_raw_draft())
    facade._ai_generator = generator

    scan = facade.scan_instrument_capability(SERIAL, use_uia=False)
    draft = facade.draft_capability(scan, "串口调试助手，UDP 回环")
    assert generator.calls and generator.calls[0]["context_keys"] == ["device_id", "scan", "screenshot"]
    saved = facade.save_capability_draft(draft, _accept_all(draft))
    assert saved.lifecycle == "draft"
    assert capability_path(tmp_path, SERIAL).exists()
    assert facade.capabilities.get(SERIAL).lifecycle == "draft"  # type: ignore[union-attr]

    activated = facade.activate_capability(SERIAL)
    assert activated.lifecycle == "active"
    assert activated.revision != saved.revision
    assert facade.capabilities.get(SERIAL).lifecycle == "active"  # type: ignore[union-attr]


def test_draft_capability_requires_generator_support(tmp_path: Path) -> None:
    facade = _facade(tmp_path)
    facade._ai_generator = object()
    scan = facade.scan_instrument_capability(SERIAL, use_uia=False)
    with pytest.raises(RuntimeError, match="不支持能力访谈"):
        facade.draft_capability(scan, "prompt")
    with pytest.raises(ValueError, match="设备不存在"):
        facade.scan_instrument_capability("ghost")


def test_scan_skips_stub_ocr_and_says_so(tmp_path: Path) -> None:
    """stub OCR 会按 ROI 名返回占位文本（如 "OK"），不能当作观测喂给模型：门面跳过并在 warnings 说明。"""

    facade = _facade(tmp_path)

    scan = facade.scan_instrument_capability(SERIAL, use_uia=False)

    assert scan.anchors
    assert all(anchor.ocr_text is None for anchor in scan.anchors)
    assert any("OCR 未配置" in warning for warning in scan.warnings)


# --------------------------------------------------------------- generator
def test_generator_builds_capability_payload_and_extracts_json(monkeypatch) -> None:
    generator = SmartAccessAiGenerator(
        api_key="k", base_url="http://example.test/v1", model="m", provider="qwen"
    )
    scan = scan_instrument(_profile(), capture=_png(), window=_window(), ocr=_ocr, uia=_uia)
    payload = generator._capability_payload(
        "提示",
        {"scan": scan.to_prompt_payload(), "screenshot": {"data": "AAA", "mime_type": "image/png"}},
    )
    system = payload["messages"][0]["content"]
    assert "instrument_capability" in system and "绝不输出 R3" in system
    user_content = payload["messages"][1]["content"]
    assert isinstance(user_content, list)
    assert user_content[1]["image_url"]["url"].startswith("data:image/png;base64,AAA")
    user = json.loads(user_content[0]["text"])
    assert user["required"]["instrument_id"] == SERIAL
    assert len(user["required"]["anchor_ids"]) == 5

    monkeypatch.setattr(
        generator, "_send", lambda *_args, **_kwargs: '{"actions": [], "notes": "空的"}'
    )
    raw = generator.draft_capability_profile("提示", {"scan": scan.to_prompt_payload()})
    assert raw == {"actions": [], "notes": "空的"}
    assert generator.last_reasoning == "空的"


def test_generator_reports_failures(monkeypatch) -> None:
    generator = SmartAccessAiGenerator(
        api_key="k", base_url="http://example.test/v1", model="m", provider="qwen"
    )

    def boom(*_args, **_kwargs):
        raise ConnectionError("down")

    monkeypatch.setattr(generator, "_send", boom)
    with pytest.raises(RuntimeError, match="能力访谈生成失败"):
        generator.draft_capability_profile("提示", {"scan": {}})
    assert "down" in generator.last_error


# ----------------------------------------------------------------- contract
def test_capability_lifecycle_defaults_to_active_and_is_validated() -> None:
    capability = InstrumentCapability.model_validate({"instrument_id": "a-b-c-d"})
    assert capability.lifecycle == "active"
    with pytest.raises(ValueError):
        InstrumentCapability.model_validate(
            {"instrument_id": "a-b-c-d", "lifecycle": "maybe"}
        )
