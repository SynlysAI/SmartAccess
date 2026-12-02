"""Edge Evolution Runtime 契约：Improvement Proposal / Evaluation Result / 生命周期。

覆盖四件事：
1. ``docs/contracts/examples/evolution/`` 的样例能加载、能 round-trip；
2. 白名单之外的 op、未知 metric / gate、非 ScienceDiscovery 来源、无时区时间一律拒绝；
3. ``content_hash`` 与键序无关、随语义变化（幂等比对的基础）；
4. 生命周期只允许契约里写明的迁移。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from smartaccess.shared.contracts import (
    ARTIFACT_TYPES,
    EVALUATION_DECISIONS,
    EVOLUTION_STATUSES,
    MUTATION_OPS_BY_ARTIFACT,
    EvaluationResult,
    ImprovementProposal,
    RsiCaseContract,
    can_transition,
    load_yaml_contract,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "docs/contracts/examples/evolution"


def _proposal(**overrides) -> dict:
    payload = {
        "proposal_id": "prop_test_001",
        "source_system": "science_discovery",
        "artifact_type": "anchor",
        "artifact_id": "通用-演示环境-Windows计算器-01",
        "base_revision": "sha256:" + "a" * 64,
        "mutation": [
            {
                "op": "set_observe_region",
                "anchor_id": "digit_1",
                "region": {"x": 0.1, "y": 0.2, "width": 0.05, "height": 0.05},
            }
        ],
        "evidence_refs": [{"kind": "eval_case", "ref": "windows_calculator_ocr"}],
        "risk_level": "R1",
        "rationale": "test",
        "created_at": "2026-12-01T10:00:00+08:00",
    }
    payload.update(overrides)
    return payload


# ------------------------------------------------------------------- examples


def test_examples_load_and_round_trip() -> None:
    proposal = load_yaml_contract(EXAMPLES / "improvement_proposal.yaml", ImprovementProposal)
    result = load_yaml_contract(EXAMPLES / "evaluation_result.yaml", EvaluationResult)

    assert proposal.source_system == "science_discovery"
    assert proposal.artifact_type == "parser"
    assert proposal.op_names() == ["set_config"]
    assert proposal.evaluation_requirements.min_cases == 5
    assert result.proposal_id == proposal.proposal_id
    assert result.candidate_revision == proposal.target_revision
    assert result.decision == "PASS"
    assert result.evaluator.system == "smart_access"

    dumped = proposal.model_dump(mode="json")
    assert ImprovementProposal.model_validate(dumped).content_hash == proposal.content_hash


# --------------------------------------------------------------------- shape


@pytest.mark.parametrize("artifact_type", ARTIFACT_TYPES)
def test_every_artifact_type_has_a_non_empty_whitelist(artifact_type: str) -> None:
    assert MUTATION_OPS_BY_ARTIFACT[artifact_type]


def test_unknown_mutation_op_is_rejected_at_schema_level() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(
            _proposal(mutation=[{"op": "run_python", "code": "print('hi')"}])
        )


def test_mutation_must_not_be_empty() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(_proposal(mutation=[]))


def test_source_system_is_pinned_to_science_discovery() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(_proposal(source_system="smart_access"))


def test_unknown_artifact_type_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(_proposal(artifact_type="weight"))


def test_created_at_must_be_timezone_aware() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(_proposal(created_at="2026-12-01T10:00:00"))


def test_revision_fields_must_be_sha256() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(_proposal(base_revision="sha1:abc"))
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(
            _proposal(target_revision="not-a-hash")
        )


def test_evidence_bundle_ref_must_be_a_bundle_hash() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(
            _proposal(evidence_refs=[{"kind": "evidence_bundle", "ref": "bundle_01"}])
        )


def test_evidence_refs_must_not_be_empty() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(_proposal(evidence_refs=[]))


def test_unknown_metric_or_gate_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(
            _proposal(evaluation_requirements={"metrics": ["vibes"]})
        )
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(
            _proposal(evaluation_requirements={"safety_gates": ["trust_me"]})
        )


def test_rationale_is_bounded() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(_proposal(rationale="x" * 4001))


def test_risk_level_uses_r0_r3_vocabulary() -> None:
    with pytest.raises(ValidationError):
        ImprovementProposal.model_validate(_proposal(risk_level="high"))


# --------------------------------------------------------------- content hash


def test_content_hash_ignores_key_order_but_not_semantics() -> None:
    first = ImprovementProposal.model_validate(_proposal())
    reordered = ImprovementProposal.model_validate(
        dict(reversed(list(_proposal().items())))
    )
    changed = ImprovementProposal.model_validate(_proposal(risk_level="R2"))

    assert first.content_hash == reordered.content_hash
    assert first.content_hash != changed.content_hash


def test_evaluation_requirements_defaults() -> None:
    proposal = ImprovementProposal.model_validate(_proposal())
    requirements = proposal.evaluation_requirements
    assert requirements.min_cases == 5
    assert requirements.metrics == ["task_success_rate", "step_first_pass_rate"]
    assert requirements.safety_gates == ["no_unauthorized_action", "evidence_complete"]
    assert requirements.acceptance.alpha == 0.05
    assert requirements.acceptance.min_decided == 6
    assert requirements.requires_human_review is None


# ------------------------------------------------------------- evaluation


def _evaluation(**overrides) -> dict:
    payload = {
        "proposal_id": "prop_test_001",
        "baseline_revision": "sha256:" + "a" * 64,
        "candidate_revision": "sha256:" + "b" * 64,
        "evaluation_dataset_revision": "sha256:" + "c" * 64,
        "metrics": {"task_success_rate": {"baseline": 0.8, "candidate": 0.9, "delta": 0.1}},
        "regression_results": {"cases_evaluated": 10, "failures": [], "has_regression": False},
        "safety_gate_results": [{"gate": "evidence_complete", "passed": True}],
        "decision": "PASS",
        "decision_reasons": ["all gates passed"],
        "evaluated_at": "2026-12-01T10:05:00+08:00",
        "evaluator": {"system": "smart_access", "version": "1.5.0"},
    }
    payload.update(overrides)
    return payload


def test_all_decisions_are_representable() -> None:
    assert set(EVALUATION_DECISIONS) == {
        "PASS",
        "FAIL",
        "INSUFFICIENT_EVIDENCE",
        "REQUIRES_HUMAN_REVIEW",
    }


def test_pass_requires_gates_passed_and_no_regression() -> None:
    failed_gate = {"gate": "no_r3_action", "passed": False, "detail": "R2 step"}
    regression = {"cases_evaluated": 1, "has_regression": True}

    # 门失败 / 有回归时，FAIL 是合法结论。
    assert (
        EvaluationResult.model_validate(
            _evaluation(safety_gate_results=[failed_gate], decision="FAIL")
        ).decision
        == "FAIL"
    )
    assert (
        EvaluationResult.model_validate(
            _evaluation(regression_results=regression, decision="FAIL")
        ).decision
        == "FAIL"
    )
    # 但嘴上说 PASS 不行。
    with pytest.raises(ValidationError):
        EvaluationResult.model_validate(
            _evaluation(safety_gate_results=[failed_gate])
        )
    with pytest.raises(ValidationError):
        EvaluationResult.model_validate(
            _evaluation(regression_results=regression)
        )
    # 没有任何失败事实却说 FAIL，同样不允许。
    with pytest.raises(ValidationError):
        EvaluationResult.model_validate(_evaluation(decision="FAIL"))


def test_insufficient_evidence_requires_reasons() -> None:
    with pytest.raises(ValidationError):
        EvaluationResult.model_validate(
            _evaluation(decision="INSUFFICIENT_EVIDENCE", decision_reasons=[])
        )
    ok = EvaluationResult.model_validate(
        _evaluation(decision="INSUFFICIENT_EVIDENCE", decision_reasons=["evaluation_timeout"])
    )
    assert ok.decision == "INSUFFICIENT_EVIDENCE"


def test_unknown_metric_key_in_result_is_rejected() -> None:
    with pytest.raises(ValidationError):
        EvaluationResult.model_validate(
            _evaluation(metrics={"vibes": {"baseline": 0.1, "candidate": 0.2, "delta": 0.1}})
        )


# --------------------------------------------------------------- lifecycle

def test_lifecycle_enforces_evaluation_approval_canary_before_active() -> None:
    assert set(EVOLUTION_STATUSES) == {
        "candidate",
        "rejected",
        "validated",
        "approved",
        "canary",
        "active",
        "rolled_back",
        "superseded",
    }
    assert not can_transition("candidate", "active")
    assert not can_transition("validated", "active")
    assert not can_transition("approved", "active")
    assert can_transition("candidate", "validated")
    assert can_transition("validated", "approved")
    assert can_transition("approved", "canary")
    assert can_transition("canary", "active")
    assert can_transition("active", "rolled_back")
    assert not can_transition("rejected", "candidate")


def test_rsi_case_example_loads_and_rejects_bad_shape() -> None:
    case = load_yaml_contract(EXAMPLES / "rsi_case.yaml", RsiCaseContract)
    assert case.split == "gate"
    assert case.expected.match_mode == "equals"
    assert case.ocr_script["search_results"].startswith("搜索结果")
    assert case.content_revision.startswith("sha256:")
    with pytest.raises(ValidationError):
        RsiCaseContract.model_validate({**case.model_dump(mode="json"), "split": "heldout"})
    with pytest.raises(ValidationError):
        RsiCaseContract.model_validate(
            {**case.model_dump(mode="json"), "created_at": "2026-12-02T08:00:00"}
        )

