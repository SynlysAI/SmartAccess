"""M3-2：Proposal intake——12 项校验、服务端 target_revision、白名单 mutation、证据、幂等。

夹具用真实的 ``RuntimeFacade`` + 计算器样例（anchors / capability / workflow）+ 内置 parser，
证据 bundle 用 ``pack_evidence_bundle`` 真打包到 ``<workspace>/bundles/``。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.evolution import (
    EvidenceVerifier,
    ProposalConflict,
    ProposalIntake,
    ProposalStore,
    ProposalStoreError,
    WorkspaceArtifactResolver,
    apply_mutation,
    check_invariants,
    revalidate,
)
from smartaccess.runtime.evolution.mutations import MutationError
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import (
    AnchorsContract,
    RunTraceRecord,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.shared.contracts.evolution import ImprovementProposal
from smartaccess.shared.contracts.evolution.proposal import SetObserveRegion
from smartaccess.station.evidence import pack_evidence_bundle

REPO_ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = REPO_ROOT / "docs/contracts/examples"
CALC = "通用-演示环境-Windows计算器-01"
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _trace_record(session_id: str) -> RunTraceRecord:
    return RunTraceRecord.model_validate(
        {
            "timestamp": NOW.isoformat(),
            "session_id": session_id,
            "workflow_id": "wf_calculator_12_plus_34",
            "step_id": "observe_result",
            "anchor_id": "display",
            "action": {"type": "ocr", "value": None},
            "wait_strategy": {"type": "ocr_poll", "timeout_seconds": 10.0},
            "expected_text": "46",
            "actual_text": "46",
            "match_mode": "contains",
            "matched": True,
            "status": "success",
        }
    )


class Workbench:
    """真实门面 + 计算器样例 + 一份可校验的证据 bundle。"""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.facade = build_runtime_facade(
            AppSettings(workspace_dir=tmp_path, ocr_mode="stub")
        )
        self.anchors = load_yaml_contract(EXAMPLES / "windows_calculator/anchors.yaml", AnchorsContract)
        self.facade.save_instrument(self.anchors)
        cap_dir = tmp_path / "anchors" / self.anchors.profile_id
        cap_dir.mkdir(parents=True, exist_ok=True)
        (cap_dir / "instrument_capability.yaml").write_bytes(
            (EXAMPLES / "windows_calculator/instrument_capability.yaml").read_bytes()
        )
        self.workflow: WorkflowContract = self.facade.save_workflow(
            load_yaml_contract(EXAMPLES / "windows_calculator/workflow.yaml", WorkflowContract)
        )
        self.bundle = pack_evidence_bundle(
            session_id="run_bundle_0001",
            trace=[_trace_record("run_bundle_0001")],
            artifacts={"derived/summary.json": b'{"ok": true}'},
            output_dir=tmp_path / "bundles",
        )
        self.store = ProposalStore(tmp_path)
        self.intake = ProposalIntake(
            store=self.store,
            resolver=WorkspaceArtifactResolver(
                self.facade, capability_lookup=self.facade.capabilities.get
            ),
            evidence=EvidenceVerifier(tmp_path),
            clock=lambda: NOW,
        )

    # -- current revisions ------------------------------------------------
    @property
    def anchors_revision(self) -> str:
        return self.facade.get_instrument(CALC).content_revision

    @property
    def workflow_revision(self) -> str:
        return self.facade.get_workflow(self.workflow.metadata.workflow_id).content_revision

    @property
    def parser_config_hash(self) -> str:
        return self.facade.data_intelligence.registry.get("spectrum.csv", "1.0.0").config_hash

    # -- proposal builders -----------------------------------------------
    def anchor_proposal(self, **overrides) -> dict:
        payload = {
            "proposal_id": "prop_anchor_001",
            "source_system": "science_discovery",
            "artifact_type": "anchor",
            "artifact_id": CALC,
            "base_revision": self.anchors_revision,
            "mutation": [
                {
                    "op": "set_observe_region",
                    "anchor_id": "display",
                    "region": {"x": 0.1, "y": 0.8, "width": 0.6, "height": 0.1},
                }
            ],
            "evidence_refs": [{"kind": "eval_case", "ref": "windows_calculator_ocr"}],
            "risk_level": "R1",
            "rationale": "observation region misses the right edge",
            "created_at": NOW.isoformat(),
        }
        payload.update(overrides)
        return payload

    def workflow_proposal(self, **overrides) -> dict:
        payload = {
            "proposal_id": "prop_workflow_001",
            "source_system": "science_discovery",
            "artifact_type": "workflow",
            "artifact_id": self.workflow.metadata.workflow_id,
            "base_revision": self.workflow_revision,
            "mutation": [{"op": "set_match_mode", "step_id": "observe_result", "match_mode": "regex"}],
            "evidence_refs": [{"kind": "evidence_bundle", "ref": self.bundle.bundle_hash}],
            "risk_level": "R1",
            "rationale": "status text has a prefix",
            "created_at": NOW.isoformat(),
        }
        payload.update(overrides)
        return payload

    def parser_proposal(self, **overrides) -> dict:
        payload = {
            "proposal_id": "prop_parser_001",
            "source_system": "science_discovery",
            "artifact_type": "parser",
            "artifact_id": "spectrum.csv@1.0.0",
            "base_revision": self.parser_config_hash,
            "mutation": [{"op": "set_config", "path": "peaks.min_prominence", "value": 0.07}],
            "evidence_refs": [{"kind": "eval_case", "ref": "windows_calculator_ocr"}],
            "risk_level": "R0",
            "rationale": "wider peak window for noisy samples",
            "created_at": NOW.isoformat(),
        }
        payload.update(overrides)
        return payload

    def submit(self, payload: dict):
        return self.intake.submit(ImprovementProposal.model_validate(payload))


@pytest.fixture
def bench(tmp_path: Path) -> Workbench:
    return Workbench(tmp_path)


def _codes(result) -> set[str]:
    return {issue.code for issue in result.issues}


def _check(result, name: str):
    return next(check for check in result.checks if check.name == name)


# ------------------------------------------------------------------ happy path


def test_anchor_proposal_becomes_candidate_with_server_side_target(bench: Workbench) -> None:
    result = bench.submit(bench.anchor_proposal())

    assert result.status == "candidate", result.to_response()
    assert not result.issues
    assert [check.name for check in result.checks] == [
        "schema",
        "source_system",
        "artifact_exists",
        "base_revision_current",
        "mutation_ops_whitelisted",
        "mutation_applied",
        "safety_invariants",
        "target_revision_recomputed",
        "evidence_verifiable",
        "risk_level_consistent",
        "evaluation_requirements_known",
        "persisted",
    ]
    assert all(check.passed for check in result.checks)
    assert result.target_revision != bench.anchors_revision
    assert result.effective_risk_level == "R1"

    # 服务端重算的 target_revision 必须等于「把 op 应用到当前产物再复验」的 content_revision。
    snapshot = bench.facade.get_instrument(CALC).model_dump(mode="json", exclude_none=True)
    op = SetObserveRegion.model_validate(bench.anchor_proposal()["mutation"][0])
    outcome = apply_mutation("anchor", snapshot, [op])
    revalidated = revalidate("anchor", outcome.candidate, anchors=None, capability=None)
    assert result.target_revision == revalidated.revision

    stored = bench.store.load("prop_anchor_001")
    assert stored is not None and stored.status == "candidate"
    assert stored.proposal["proposal"]["mutation"][0]["anchor_id"] == "display"
    assert stored.validation["target_revision"] == result.target_revision


def test_workflow_proposal_revalidates_against_capability(bench: Workbench) -> None:
    result = bench.submit(bench.workflow_proposal())

    assert result.status == "candidate", result.to_response()
    assert result.target_revision != bench.workflow_revision
    assert result.effective_risk_level == "R1"
    # 候选不改变当前工作流：intake 只落盘，不写回。
    current = bench.facade.get_workflow(bench.workflow.metadata.workflow_id)
    assert current.content_revision == bench.workflow_revision
    assert current.steps[-1].match_mode == "contains"


def test_parser_proposal_targets_config_hash(bench: Workbench) -> None:
    result = bench.submit(bench.parser_proposal())

    assert result.status == "candidate", result.to_response()
    assert result.target_revision != bench.parser_config_hash
    assert result.effective_risk_level == "R0"
    spec = bench.facade.data_intelligence.registry.get("spectrum.csv", "1.0.0")
    assert spec.config_hash == bench.parser_config_hash  # 注册表未被改动


# ------------------------------------------------------------------- rejects


def test_stale_base_revision_is_rejected_with_current_revision(bench: Workbench) -> None:
    result = bench.submit(bench.anchor_proposal(base_revision="sha256:" + "0" * 64))

    assert result.status == "rejected"
    assert "STALE_BASE_REVISION" in _codes(result)
    issue = next(issue for issue in result.issues if issue.code == "STALE_BASE_REVISION")
    assert issue.details["current_revision"] == bench.anchors_revision
    assert _check(result, "mutation_applied").passed is False
    assert result.target_revision is None


def test_target_revision_hint_must_match_server(bench: Workbench) -> None:
    result = bench.submit(bench.anchor_proposal(target_revision="sha256:" + "f" * 64))

    assert result.status == "rejected"
    assert "TARGET_REVISION_MISMATCH" in _codes(result)


def test_op_outside_artifact_whitelist_is_rejected(bench: Workbench) -> None:
    result = bench.submit(
        bench.anchor_proposal(
            proposal_id="prop_anchor_cross",
            mutation=[{"op": "set_config", "path": "peaks.min_prominence", "value": 0.1}],
        )
    )

    assert result.status == "rejected"
    assert "MUTATION_OP_NOT_ALLOWED" in _codes(result)
    assert _check(result, "mutation_ops_whitelisted").passed is False


def test_missing_mutation_target_is_rejected(bench: Workbench) -> None:
    result = bench.submit(
        bench.anchor_proposal(
            proposal_id="prop_anchor_missing",
            mutation=[
                {
                    "op": "set_observe_region",
                    "anchor_id": "no_such_anchor",
                    "region": {"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1},
                }
            ],
        )
    )
    result_wf = bench.submit(
        bench.workflow_proposal(
            proposal_id="prop_wf_missing",
            mutation=[{"op": "set_match_mode", "step_id": "no_such_step", "match_mode": "regex"}],
        )
    )

    assert "MUTATION_TARGET_NOT_FOUND" in _codes(result)
    assert "MUTATION_TARGET_NOT_FOUND" in _codes(result_wf)


def test_mutation_preconditions_are_enforced(bench: Workbench) -> None:
    lowered = bench.submit(
        bench.anchor_proposal(
            proposal_id="prop_anchor_lower",
            mutation=[{"op": "raise_risk_class", "anchor_id": "display", "risk_class": "R0"}],
        )
    )
    outside = bench.submit(
        bench.anchor_proposal(
            proposal_id="prop_anchor_outside",
            mutation=[
                {
                    "op": "set_observe_region",
                    "anchor_id": "display",
                    "region": {"x": 0.95, "y": 0.95, "width": 0.2, "height": 0.2},
                }
            ],
        )
    )
    unknown_parser_key = bench.submit(
        bench.parser_proposal(
            proposal_id="prop_parser_newkey",
            mutation=[{"op": "set_config", "path": "peaks.does_not_exist", "value": 1}],
        )
    )

    assert "MUTATION_PRECONDITION_FAILED" in _codes(lowered)
    assert "MUTATION_PRECONDITION_FAILED" in _codes(outside)
    assert "MUTATION_TARGET_NOT_FOUND" in _codes(unknown_parser_key)


def test_mutation_that_breaks_the_contract_fails_revalidation(bench: Workbench) -> None:
    # op 模型允许任意 value，但 ParserSpec 复验会拒绝 max_peaks=0（引擎配置模型 ge=1）。
    result = bench.submit(
        bench.parser_proposal(
            proposal_id="prop_parser_invalid",
            mutation=[{"op": "set_config", "path": "peaks.max_peaks", "value": 0}],
        )
    )

    assert result.status == "rejected"
    assert "MUTATION_PRECONDITION_FAILED" in _codes(result)
    assert _check(result, "mutation_applied").passed is False


def test_evidence_missing_and_tampered_are_rejected(bench: Workbench, tmp_path: Path) -> None:
    unknown_case = bench.submit(
        bench.anchor_proposal(
            proposal_id="prop_anchor_ev1",
            evidence_refs=[{"kind": "eval_case", "ref": "not_a_case"}],
        )
    )
    missing_bundle = bench.submit(
        bench.anchor_proposal(
            proposal_id="prop_anchor_ev2",
            evidence_refs=[{"kind": "evidence_bundle", "ref": "sha256:" + "e" * 64}],
        )
    )
    tampered_dir = bench.bundle.path / "derived" / "summary.json"
    tampered_dir.write_bytes(b'{"ok": false}')
    tampered = bench.submit(
        bench.anchor_proposal(
            proposal_id="prop_anchor_ev3",
            evidence_refs=[{"kind": "evidence_bundle", "ref": bench.bundle.bundle_hash}],
        )
    )

    assert "EVIDENCE_MISSING" in _codes(unknown_case)
    assert "EVIDENCE_MISSING" in _codes(missing_bundle)
    assert "EVIDENCE_INVALID" in _codes(tampered)
    assert _check(tampered, "evidence_verifiable").passed is False


def test_understated_risk_is_rejected(bench: Workbench) -> None:
    result = bench.submit(bench.anchor_proposal(proposal_id="prop_anchor_risk", risk_level="R0"))

    assert result.status == "rejected"
    assert "RISK_LEVEL_UNDERSTATED" in _codes(result)
    assert result.effective_risk_level == "R1"


def test_unknown_artifact_is_rejected(bench: Workbench) -> None:
    result = bench.submit(bench.anchor_proposal(proposal_id="prop_anchor_404", artifact_id="no-such-device"))

    assert result.status == "rejected"
    assert "ARTIFACT_NOT_FOUND" in _codes(result)


# ----------------------------------------------------------------- idempotency


def test_same_proposal_is_idempotent_and_different_content_conflicts(bench: Workbench) -> None:
    first = bench.submit(bench.anchor_proposal())
    again = bench.submit(bench.anchor_proposal())

    assert again.duplicate is True
    assert again.status == first.status
    assert again.target_revision == first.target_revision

    with pytest.raises(ProposalConflict) as excinfo:
        bench.submit(bench.anchor_proposal(risk_level="R2"))
    assert excinfo.value.existing_target_revision == first.target_revision


def test_store_is_write_once(bench: Workbench) -> None:
    bench.submit(bench.anchor_proposal())
    with pytest.raises(ProposalStoreError):
        bench.store.save("prop_anchor_001", {"schema_version": 1}, {"schema_version": 1})
    stored = bench.store.list()
    assert [item.proposal_id for item in stored] == ["prop_anchor_001"]


def test_store_rejects_path_traversal(tmp_path: Path) -> None:
    store = ProposalStore(tmp_path)
    with pytest.raises(ProposalStoreError):
        store.directory("../../etc")


# -------------------------------------------------------- invariants (direct)


def test_invariants_catch_lowered_risk_removed_precheck_and_r3(bench: Workbench) -> None:
    base = bench.anchors.model_dump(mode="json", exclude_none=True)
    candidate = json.loads(json.dumps(base))
    by_id_base = {item["id"]: item for item in base["anchors"]}
    by_id_candidate = {item["id"]: item for item in candidate["anchors"]}

    # display：R2 → R3（越界）且 precheck 被删；digit_1：R2 → R1（降风险）。
    by_id_base["display"]["risk_class"] = "R2"
    by_id_base["display"]["precheck"] = {
        "mode": "text",
        "region": by_id_base["display"]["action_region"],
        "image_threshold": 0.8,
    }
    by_id_candidate["display"]["risk_class"] = "R3"
    by_id_candidate["display"].pop("precheck", None)
    by_id_base["digit_1"]["risk_class"] = "R2"
    by_id_candidate["digit_1"]["risk_class"] = "R1"

    problems = check_invariants("anchor", base, candidate)
    assert any("lowered" in problem for problem in problems)
    assert any("R3" in problem for problem in problems)
    assert any("precheck removed" in problem for problem in problems)


def test_workflow_invariants_freeze_structure_and_confirmation(bench: Workbench) -> None:
    base = bench.workflow.model_dump(mode="json", exclude_none=True)
    candidate = json.loads(json.dumps(base))
    candidate["steps"].append(dict(candidate["steps"][0], id="rogue_step"))
    assert any("added, removed or reordered" in p for p in check_invariants("workflow", base, candidate))

    candidate = json.loads(json.dumps(base))
    candidate["steps"][0]["requires_confirmation"] = True
    assert any("requires_confirmation" in p for p in check_invariants("workflow", base, candidate))


def test_parser_invariants_freeze_identity(bench: Workbench) -> None:
    spec = bench.facade.data_intelligence.registry.get("spectrum.csv", "1.0.0")
    base = spec.model_dump(mode="json")
    candidate = json.loads(json.dumps(base))
    candidate["kind"] = "something_else"
    assert check_invariants("parser", base, candidate) == [
        "parser field 'kind' is not mutable by proposal"
    ]


def test_apply_mutation_is_atomic_on_failure(bench: Workbench) -> None:
    doc = bench.anchors.model_dump(mode="json", exclude_none=True)
    ops = [
        SetObserveRegion.model_validate(
            {"op": "set_observe_region", "anchor_id": "display", "region": {"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1}}
        ),
        SetObserveRegion.model_validate(
            {"op": "set_observe_region", "anchor_id": "ghost", "region": {"x": 0.1, "y": 0.1, "width": 0.1, "height": 0.1}}
        ),
    ]
    before = json.loads(json.dumps(next(item for item in doc["anchors"] if item["id"] == "display")))
    with pytest.raises(MutationError):
        apply_mutation("anchor", doc, ops)
    # 原文档未被触碰（深拷贝），也不存在「应用了一半」的候选。
    assert next(item for item in doc["anchors"] if item["id"] == "display") == before


def test_set_observe_region_round_trips_through_roi_resolver(bench: Workbench) -> None:
    """set_observe_region 写入的形状必须能被 AnchorsContract 读回并被 roi_resolver 解析。"""

    from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi

    result = bench.submit(bench.anchor_proposal())
    assert result.status == "candidate"
    snapshot = bench.facade.get_instrument(CALC).model_dump(mode="json", exclude_none=True)
    op = SetObserveRegion.model_validate(bench.anchor_proposal()["mutation"][0])
    outcome = apply_mutation("anchor", snapshot, [op])
    mutated = AnchorsContract.model_validate(outcome.candidate)
    display = mutated.anchor_for_view("main", "display")
    roi = resolve_anchor_roi(
        display,
        mutated.window_signature,
        current_width=800,
        current_height=600,
        purpose="observe",
    )
    assert roi is not None
    assert roi.model_dump() == {"x": 80.0, "y": 480.0, "width": 480.0, "height": 60.0}


