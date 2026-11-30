"""M1-1：能力描述加载、引用闭合、参数与工作流校验。"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from smartaccess.shared.contracts import (
    AnchorsContract,
    InstrumentCapability,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.station.capability import (
    CapabilityError,
    CapabilityStore,
    action_for_step,
    check_parameters,
    effective_risk_class,
    load_capability,
    validate_capability,
    validate_workflow_against_capability,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "docs/contracts/examples"


def _raw(name: str = "serial_debug_assistant_udp") -> dict:
    return yaml.safe_load((EXAMPLES / name / "instrument_capability.yaml").read_text("utf-8"))


def _anchors(name: str = "serial_debug_assistant_udp") -> AnchorsContract:
    return load_yaml_contract(EXAMPLES / name / "anchors.yaml", AnchorsContract)


def _capability(raw: dict) -> InstrumentCapability:
    return InstrumentCapability.model_validate(raw)


@pytest.mark.parametrize("name", ["windows_calculator", "serial_debug_assistant_udp"])
def test_examples_load_and_validate_against_anchors(name: str) -> None:
    base = EXAMPLES / name
    anchors = load_yaml_contract(base / "anchors.yaml", AnchorsContract)
    capability = load_capability(base / "instrument_capability.yaml", anchors=anchors)
    assert capability.revision == capability.content_revision
    workflow = load_yaml_contract(base / "workflow.yaml", WorkflowContract)
    assert validate_workflow_against_capability(workflow, capability, anchors) == []


def test_unknown_anchor_reference_is_rejected() -> None:
    raw = _raw()
    raw["actions"][0]["anchor_id"] = "not_an_anchor"
    issues = validate_capability(_capability(raw), _anchors())
    assert any("unknown anchor_id 'not_an_anchor'" in issue for issue in issues)


def test_r3_action_is_rejected_from_autonomous_set() -> None:
    raw = _raw()
    raw["actions"][0]["risk_class"] = "R3"
    issues = validate_capability(_capability(raw), _anchors())
    assert any("R3 actions are excluded" in issue for issue in issues)


def test_excluded_action_declared_as_executable_is_rejected() -> None:
    raw = _raw()
    raw["safety"]["excluded_actions"] = ["send_udp_payload"]
    issues = validate_capability(_capability(raw), _anchors())
    assert any("'send_udp_payload' is also declared" in issue for issue in issues)


def test_data_product_must_be_produced_by_declared_action() -> None:
    raw = _raw()
    raw["data_products"][0]["produced_by"] = "ghost_action"
    issues = validate_capability(_capability(raw), _anchors())
    assert any("produced_by 'ghost_action'" in issue for issue in issues)


def test_instrument_id_must_match_anchors_profile() -> None:
    raw = _raw()
    raw["instrument_id"] = "别的-设备-01"
    issues = validate_capability(_capability(raw), _anchors())
    assert any("does not match anchors.profile_id" in issue for issue in issues)


def test_window_signature_ref_must_resolve() -> None:
    raw = _raw()
    raw["instrument"]["window_signature_ref"] = "anchors.yaml#views.nope"
    issues = validate_capability(_capability(raw), _anchors())
    assert any("window_signature_ref" in issue for issue in issues)


def test_load_rejects_stale_hand_written_revision(tmp_path: Path) -> None:
    raw = _raw()
    raw["revision"] = "sha256:" + "0" * 64
    path = tmp_path / "instrument_capability.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(CapabilityError, match="revision mismatch"):
        load_capability(path)


def test_load_reports_every_issue_at_once(tmp_path: Path) -> None:
    raw = _raw()
    raw["actions"][0]["anchor_id"] = "missing_anchor"
    raw["actions"][0]["risk_class"] = "R3"
    path = tmp_path / "instrument_capability.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    with pytest.raises(CapabilityError) as excinfo:
        load_capability(path, anchors=_anchors())
    assert len(excinfo.value.issues) == 2


def test_parameter_out_of_range_is_reported() -> None:
    capability = _capability(_raw())
    action = capability.action_map()["set_local_port"]
    assert check_parameters(action, {"value": 80}) == [
        "action 'set_local_port': parameter 'value': 80端口 out of range [1024, 65535]"
    ]
    assert check_parameters(action, {"value": "8889"}) == []


def test_parameter_missing_required_and_unknown_are_reported() -> None:
    capability = _capability(_raw())
    action = capability.action_map()["set_local_port"]
    issues = check_parameters(action, {"other": 1})
    assert any("parameter 'value' is required" in issue for issue in issues)
    assert any("unknown parameter 'other'" in issue for issue in issues)


def test_parameter_type_and_choice_checks() -> None:
    capability = _capability(_raw())
    payload = capability.action_map()["input_udp_payload"]
    assert check_parameters(payload, {"value": 123}) == [
        "action 'input_udp_payload': parameter 'value': expected string, got int"
    ]
    choice_raw = _raw()
    choice_raw["actions"][1]["parameters"] = [
        {"name": "value", "type": "choice", "allowed_values": ["a", "b"]}
    ]
    choice = _capability(choice_raw).action_map()["set_local_port"]
    assert check_parameters(choice, {"value": "c"}) == [
        "action 'set_local_port': parameter 'value': 'c' not in allowed values ['a', 'b']"
    ]


def test_effective_risk_takes_the_higher_of_action_and_anchor() -> None:
    capability = _capability(_raw())
    anchors = _anchors()
    action = capability.action_map()["open_udp_service"]
    assert effective_risk_class(action, anchors.anchor_map()["open_udp_service_button"]) == "R2"
    assert effective_risk_class(action, None) == "R2"


def test_action_for_step_matches_kind_then_falls_back() -> None:
    capability = _capability(_raw())
    workflow = load_yaml_contract(
        EXAMPLES / "serial_debug_assistant_udp/workflow.yaml", WorkflowContract
    )
    steps = {step.id: step for step in workflow.steps}
    assert action_for_step(capability, steps["set_local_port"]).id == "set_local_port"
    assert action_for_step(capability, steps["observe_udp_service_opened"]).id == (
        "observe_udp_service_state"
    )
    assert action_for_step(capability, steps["open_udp_service"]).id == "open_udp_service"


def test_workflow_issues_for_unexposed_anchor_range_and_confirmation() -> None:
    anchors = _anchors()
    capability = load_capability(
        EXAMPLES / "serial_debug_assistant_udp/instrument_capability.yaml", anchors=anchors
    )
    raw_workflow = yaml.safe_load(
        (EXAMPLES / "serial_debug_assistant_udp/workflow.yaml").read_text("utf-8")
    )
    tampered = copy.deepcopy(raw_workflow)
    # 1) 参数越界
    tampered["steps"][1]["value"] = "80"
    # 2) R2 动作未声明 requires_confirmation
    tampered["steps"][2].pop("requires_confirmation", None)
    workflow = WorkflowContract.model_validate(tampered)
    issues = validate_workflow_against_capability(workflow, capability, anchors)
    assert any("parameter 'value': 80" in issue for issue in issues)
    assert any("requires confirmation" in issue for issue in issues)

    unexposed = copy.deepcopy(raw_workflow)
    unexposed["steps"][0]["anchor_id"] = "ghost_anchor"
    issues = validate_workflow_against_capability(
        WorkflowContract.model_validate(unexposed), capability, anchors
    )
    assert any("'ghost_anchor' is not exposed" in issue for issue in issues)


def test_workflow_placeholder_values_are_skipped_until_prepare() -> None:
    anchors = _anchors()
    capability = load_capability(
        EXAMPLES / "serial_debug_assistant_udp/instrument_capability.yaml", anchors=anchors
    )
    raw_workflow = yaml.safe_load(
        (EXAMPLES / "serial_debug_assistant_udp/workflow.yaml").read_text("utf-8")
    )
    raw_workflow["steps"][1]["value"] = "{input}"
    workflow = WorkflowContract.model_validate(raw_workflow)
    assert validate_workflow_against_capability(workflow, capability, anchors) == []


def test_capability_store_scans_workspace_and_records_errors(tmp_path: Path) -> None:
    good = tmp_path / "anchors" / "通用-演示环境-Windows计算器-01"
    good.mkdir(parents=True)
    (good / "anchors.yaml").write_bytes(
        (EXAMPLES / "windows_calculator/anchors.yaml").read_bytes()
    )
    (good / "instrument_capability.yaml").write_bytes(
        (EXAMPLES / "windows_calculator/instrument_capability.yaml").read_bytes()
    )
    bad = tmp_path / "anchors" / "broken-device"
    bad.mkdir()
    (bad / "instrument_capability.yaml").write_text(
        "instrument_id: broken-device\nactions: [{id: a, anchor_id: x, risk_class: R3}]\n",
        encoding="utf-8",
    )
    (tmp_path / "anchors" / "no-capability").mkdir()

    store = CapabilityStore(tmp_path)
    store.load_all()
    assert set(store.all()) == {"通用-演示环境-Windows计算器-01"}
    assert store.get("通用-演示环境-Windows计算器-01").revision  # type: ignore[union-attr]
    assert store.get("missing") is None
    assert len(store.errors) == 1
    assert "R3" in next(iter(store.errors.values()))
