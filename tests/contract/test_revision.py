"""M0-2：契约内容哈希。

哈希必须满足三件事：
1. 同一语义内容（键序、空白、注释不同）得到同一哈希；
2. 任一语义值变化都改变哈希；
3. 自引用字段（metadata.revision）与证据字段（validation）不参与哈希，
   否则 revision 永远不稳定。
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from smartaccess.shared.contracts import (
    AnchorsContract,
    WorkflowContract,
    compute_revision,
    is_revision,
    load_yaml_contract,
)
from smartaccess.shared.contracts.revision import canonical_payload

REPO_ROOT = Path(__file__).resolve().parents[2]



def _anchors_payload(**overrides) -> dict:
    payload = {
        "profile_id": "氟基-2236实验室-元能极片电阻仪-01",
        "window_signature": {"title_contains": "ElectroChem Console"},
        "anchors": [
            {
                "id": "start_run",
                "action_region": {
                    "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                    "normalized": {"x": 0.01, "y": 0.01, "width": 0.08, "height": 0.03},
                },
                "supported_actions": ["click"],
            }
        ],
    }
    payload.update(overrides)
    return payload


def test_key_order_does_not_change_revision() -> None:
    left = {"b": 1, "a": {"d": 2, "c": 3}}
    right = {"a": {"c": 3, "d": 2}, "b": 1}

    assert compute_revision(left) == compute_revision(right)


def test_value_change_changes_revision() -> None:
    assert compute_revision({"a": 1}) != compute_revision({"a": 2})


def test_list_order_matters() -> None:
    assert compute_revision([1, 2, 3]) != compute_revision([3, 2, 1])


def test_missing_and_none_hash_the_same() -> None:
    assert compute_revision({"a": None}) == compute_revision({})


def test_model_and_dump_hash_the_same() -> None:
    class Demo(BaseModel):
        a: int = 1
        b: str | None = None

    model = Demo(a=1, b=None)

    assert compute_revision(model) == compute_revision({"a": 1})


def test_yaml_formatting_does_not_change_revision() -> None:
    compact = (
        "profile_id: 氟基-2236实验室-元能极片电阻仪-01\n"
        "window_signature: {title_contains: ElectroChem Console}\n"
        "anchors:\n"
        "  - id: start_run\n"
        "    action_region:\n"
        "      pixel: {x: 10, y: 10, width: 80, height: 32}\n"
        "      normalized: {x: 0.01, y: 0.01, width: 0.08, height: 0.03}\n"
        "    supported_actions: [click]\n"
    )
    verbose = (
        "# 注释不应影响哈希\n"
        "profile_id: 氟基-2236实验室-元能极片电阻仪-01\n"
        "\n"
        "window_signature:\n"
        "  title_contains: ElectroChem Console\n"
        "anchors:\n"
        "  - id: start_run\n"
        "    action_region:\n"
        "      pixel:\n"
        "        x: 10\n"
        "        y: 10\n"
        "        width: 80\n"
        "        height: 32\n"
        "      normalized:\n"
        "        x: 0.01\n"
        "        y: 0.01\n"
        "        width: 0.08\n"
        "        height: 0.03\n"
        "    supported_actions:\n"
        "      - click\n"
    )
    import io
    import yaml

    left = AnchorsContract.model_validate(yaml.safe_load(io.StringIO(compact)))
    right = AnchorsContract.model_validate(yaml.safe_load(io.StringIO(verbose)))

    assert compute_revision(left) == compute_revision(right)


def test_revision_prefix_and_shape() -> None:
    value = compute_revision({"a": 1})

    assert value.startswith("sha256:")
    assert len(value) == len("sha256:") + 64
    assert is_revision(value)
    assert not is_revision("sha256:short")
    assert not is_revision("md5:abc")


def test_domain_separates_namespaces() -> None:
    assert compute_revision({"a": 1}, domain="anchors") != compute_revision(
        {"a": 1}, domain="workflow"
    )


def test_excluded_keys_do_not_affect_revision() -> None:
    base = {"a": 1, "validation": {"count": 1}}
    changed = {"a": 1, "validation": {"count": 99}}

    assert compute_revision(base, exclude_keys={"validation"}) == compute_revision(
        changed, exclude_keys={"validation"}
    )


def test_canonical_payload_sorts_nested_dicts() -> None:
    canonical = canonical_payload({"b": {"d": 1, "c": 2}, "a": 3})

    assert list(canonical) == ["a", "b"]
    assert list(canonical["b"]) == ["c", "d"]


# ------------------------------------------------- 契约上的便捷属性


def test_anchors_content_revision_ignores_validation_record() -> None:
    base = AnchorsContract.model_validate(_anchors_payload())
    changed = AnchorsContract.model_validate(
        _anchors_payload(
            anchors=[
                {
                    "id": "start_run",
                    "action_region": {
                        "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                        "normalized": {"x": 0.01, "y": 0.01, "width": 0.08, "height": 0.03},
                    },
                    "supported_actions": ["click"],
                    "validation": {"count": 99, "last_at": "2026-11-30"},
                }
            ]
        )
    )

    assert base.content_revision == changed.content_revision
    assert is_revision(base.content_revision)


def test_anchors_content_revision_changes_with_geometry() -> None:
    base = AnchorsContract.model_validate(_anchors_payload())
    moved = AnchorsContract.model_validate(
        _anchors_payload(
            anchors=[
                {
                    "id": "start_run",
                    "action_region": {
                        "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                        "normalized": {"x": 0.02, "y": 0.01, "width": 0.08, "height": 0.03},
                    },
                    "supported_actions": ["click"],
                }
            ]
        )
    )

    assert base.content_revision != moved.content_revision


def test_workflow_content_revision_is_self_stable() -> None:
    workflow = WorkflowContract.model_validate(
        {
            "metadata": {
                "workflow_id": "wf_x",
                "anchor_profile": "dev-1",
                "author": "tester",
                "lifecycle_state": "Draft",
            },
            "steps": [{"id": "s1", "anchor_id": "a1", "action": "click"}],
        }
    )
    first = workflow.content_revision

    workflow.metadata.revision = first
    assert workflow.content_revision == first


def test_workflow_content_revision_changes_with_steps() -> None:
    base = WorkflowContract.model_validate(
        {
            "metadata": {
                "workflow_id": "wf_x",
                "anchor_profile": "dev-1",
                "author": "tester",
                "lifecycle_state": "Draft",
            },
            "steps": [{"id": "s1", "anchor_id": "a1", "action": "click"}],
        }
    )
    changed = base.model_copy(deep=True)
    changed.steps[0].anchor_id = "a2"

    assert base.content_revision != changed.content_revision


# ------------------------------------------------- 持久化往返


def test_revision_survives_yaml_round_trip(tmp_path) -> None:
    from smartaccess.shared.contracts import dump_yaml_contract, load_yaml_contract

    anchors = load_yaml_contract(
        REPO_ROOT / "docs/contracts/examples/anchors.yaml", AnchorsContract
    )
    workflow = load_yaml_contract(
        REPO_ROOT / "docs/contracts/examples/workflow.yaml", WorkflowContract
    )
    anchors_before = anchors.content_revision
    workflow_before = workflow.content_revision

    anchors_path = dump_yaml_contract(anchors, tmp_path / "anchors.yaml")
    workflow_path = dump_yaml_contract(workflow, tmp_path / "workflow.yaml")

    assert load_yaml_contract(anchors_path, AnchorsContract).content_revision == anchors_before
    assert (
        load_yaml_contract(workflow_path, WorkflowContract).content_revision
        == workflow_before
    )


def test_example_contracts_produce_valid_revisions() -> None:
    anchors = load_yaml_contract(
        REPO_ROOT / "docs/contracts/examples/anchors.yaml", AnchorsContract
    )
    workflow = load_yaml_contract(
        REPO_ROOT / "docs/contracts/examples/workflow.yaml", WorkflowContract
    )

    assert is_revision(anchors.content_revision)
    assert is_revision(workflow.content_revision)
    assert anchors.content_revision != workflow.content_revision
