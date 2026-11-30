"""M1-1：instrument_capability.yaml 契约模型。"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from smartaccess.shared.contracts import (
    AnchorsContract,
    InstrumentCapability,
    WorkflowContract,
    dump_yaml_contract,
    load_yaml_contract,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "docs/contracts/examples"


def _load_example(name: str) -> tuple[InstrumentCapability, AnchorsContract, WorkflowContract]:
    base = EXAMPLES / name
    return (
        load_yaml_contract(base / "instrument_capability.yaml", InstrumentCapability),
        load_yaml_contract(base / "anchors.yaml", AnchorsContract),
        load_yaml_contract(base / "workflow.yaml", WorkflowContract),
    )


@pytest.mark.parametrize("name", ["windows_calculator", "serial_debug_assistant_udp"])
def test_example_capability_loads_and_matches_its_anchors(name: str) -> None:
    capability, anchors, _ = _load_example(name)
    assert capability.instrument_id == anchors.profile_id
    assert capability.content_revision.startswith("sha256:")
    assert len(capability.content_revision) == len("sha256:") + 64
    anchor_ids = set(anchors.anchor_map())
    assert all(action.anchor_id in anchor_ids for action in capability.actions)
    assert all(action.risk_class != "R3" for action in capability.actions)


def test_revision_ignores_evidence_and_key_order_but_not_values() -> None:
    capability, _, _ = _load_example("windows_calculator")
    raw = yaml.safe_load(
        (EXAMPLES / "windows_calculator/instrument_capability.yaml").read_text("utf-8")
    )

    # 键顺序打乱 + 证据字段变化 → 哈希不变
    shuffled = dict(reversed(list(raw.items())))
    shuffled["actions"] = [dict(a) for a in raw["actions"]]
    shuffled["actions"][0]["evidence"] = {"validated_runs": 99, "last_validated_at": "2026-11-30"}
    reordered = InstrumentCapability.model_validate(shuffled)
    assert reordered.content_revision == capability.content_revision

    # 改语义值 → 哈希改变
    shuffled["actions"][0]["summary"] = "另一个说明"
    changed = InstrumentCapability.model_validate(shuffled)
    assert changed.content_revision != capability.content_revision


def test_round_trip_keeps_revision_and_content(tmp_path: Path) -> None:
    capability, _, _ = _load_example("windows_calculator")
    stamped = capability.model_copy(update={"revision": capability.content_revision})
    path = dump_yaml_contract(stamped, tmp_path / "capability.yaml")
    reloaded = load_yaml_contract(path, InstrumentCapability)
    assert reloaded.revision == stamped.revision
    assert reloaded.content_revision == stamped.content_revision


@pytest.mark.parametrize(
    ("parameter", "fragment"),
    [
        ("range min > max", {"name": "value", "type": "number", "range": [5.0, 1.0]}),
        (
            "choice without allowed_values",
            {"name": "mode", "type": "choice"},
        ),
        (
            "number with allowed_values",
            {"name": "value", "type": "number", "allowed_values": ["1"]},
        ),
        ("string with range", {"name": "value", "type": "string", "range": [0, 1]}),
    ],
)
def test_parameter_shape_is_rejected(parameter: str, fragment: dict) -> None:
    with pytest.raises(ValidationError, match=fragment["name"]):
        InstrumentCapability.model_validate(
            {
                "instrument_id": "a-b-c-d",
                "actions": [
                    {"id": "act", "anchor_id": "x", "parameters": [fragment]},
                ],
            }
        )


def test_duplicate_action_ids_are_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate action ids"):
        InstrumentCapability.model_validate(
            {
                "instrument_id": "a-b-c-d",
                "actions": [
                    {"id": "act", "anchor_id": "x"},
                    {"id": "act", "anchor_id": "y"},
                ],
            }
        )
