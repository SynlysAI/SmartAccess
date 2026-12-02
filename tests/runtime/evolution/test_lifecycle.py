"""M3-6：审批与生命周期——迁移表、前置条件、人工越权、R2 二次确认、副作用钩子、追加式审计。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from smartaccess.runtime.evolution import LifecycleError
from test_evaluation_engine import Bench, _ScriptedEvaluator


class _FakeRollout:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.fail = False

    def start_canary(self, proposal_id: str, *, actor: str, reason: str) -> None:
        if self.fail:
            raise RuntimeError("cannot deploy")
        self.calls.append(("start_canary", proposal_id, actor))

    def rollback(self, proposal_id: str, *, actor: str, reason: str) -> None:
        self.calls.append(("rollback", proposal_id, actor))


def _passing(bench: Bench, proposal_id: str = "prop_lc_001") -> str:
    bench.service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    intake = bench.service.submit(bench.proposal(proposal_id=proposal_id))
    assert intake.ok
    assert bench.service.engine.evaluate(proposal_id).decision == "PASS"
    return proposal_id


def test_happy_path_to_approved_and_audit_trail(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    pid = _passing(bench)
    service = bench.service

    assert service.lifecycle.status(pid) == "candidate"
    service.transition(pid, "validated")
    service.transition(pid, "approved", actor="local:zhangsan")
    assert service.lifecycle.status(pid) == "approved"

    history = service.lifecycle.history(pid)
    assert [(h.from_status, h.to_status, h.actor) for h in history] == [
        ("candidate", "validated", service.lifecycle._actor()),
        ("validated", "approved", "local:zhangsan"),
    ]
    assert history[0].evaluation_sha256 and history[0].evaluation_sha256.startswith("sha256:")
    # validation.json 永不改写：intake 结论仍是 candidate
    assert service.store.load(pid).status == "candidate"
    lines = (service.store.directory(pid) / "lifecycle.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["to_status"] for line in lines] == ["validated", "approved"]

    summary = service.evaluation_summary(pid)
    assert summary["lifecycle_status"] == "approved"
    assert [t["to_status"] for t in summary["transitions"]] == ["validated", "approved"]


def test_validation_requires_pass_or_human_override(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    service = bench.service
    bench.service.engine.register(_ScriptedEvaluator({"case_a": (True, True), "case_b": (True, True)}))
    intake = service.submit(bench.proposal(proposal_id="prop_lc_insufficient"))
    assert service.engine.evaluate(intake.proposal_id).decision == "INSUFFICIENT_EVIDENCE"
    with pytest.raises(LifecycleError) as exc:
        service.transition(intake.proposal_id, "validated")
    assert exc.value.code == "EVALUATION_NOT_PASSED"

    bench.service.engine.register(_ScriptedEvaluator({"case_a": (False, True), "case_b": (True, True)}))
    intake = service.submit(
        bench.proposal(proposal_id="prop_lc_review", evaluation_requirements={"min_cases": 2})
    )
    assert service.engine.evaluate(intake.proposal_id).decision == "REQUIRES_HUMAN_REVIEW"
    with pytest.raises(LifecycleError) as exc:
        service.transition(intake.proposal_id, "validated")
    assert exc.value.code == "HUMAN_OVERRIDE_REASON_REQUIRED"
    service.transition(intake.proposal_id, "validated", reason="样本不足，但 6 条真机运行已人工复核")
    record = service.lifecycle.history(intake.proposal_id)[0]
    assert record.details.get("human_override") is True and record.reason

    # 直接走 intake（不入队），确保"尚未评测"这一前置条件可被稳定测试
    fresh = service.intake.submit(bench.proposal(proposal_id="prop_lc_none"))
    with pytest.raises(LifecycleError) as exc:
        service.transition(fresh.proposal_id, "validated")
    assert exc.value.code == "EVALUATION_REQUIRED"


def test_high_risk_needs_confirmation_and_rejection_is_terminal(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    service = bench.service
    proposal = bench.proposal(
        proposal_id="prop_lc_r2",
        artifact_type="anchor",
        artifact_id=bench.anchors.profile_id,
        base_revision=bench.anchors.content_revision,
        mutation=[
            {"op": "raise_risk_class", "anchor_id": "display", "risk_class": "R2"}
        ],
        risk_level="R2",
    )
    intake = service.submit(proposal)
    assert intake.ok and intake.effective_risk_level == "R2"
    service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}, artifact_type="anchor"))
    assert service.engine.evaluate(intake.proposal_id).decision == "PASS"
    service.transition(intake.proposal_id, "validated")
    with pytest.raises(LifecycleError) as exc:
        service.transition(intake.proposal_id, "approved", actor="local:lisi")
    assert exc.value.code == "HIGH_RISK_CONFIRMATION_REQUIRED"
    service.transition(intake.proposal_id, "approved", actor="local:lisi", confirmed_high_risk=True)
    assert service.lifecycle.status(intake.proposal_id) == "approved"

    with pytest.raises(LifecycleError) as exc:
        service.transition(intake.proposal_id, "rejected")
    assert exc.value.code == "REASON_REQUIRED"
    service.transition(intake.proposal_id, "rejected", reason="仪器端拒绝高风险动作")
    with pytest.raises(LifecycleError) as exc:
        service.transition(intake.proposal_id, "validated", reason="retry")
    assert exc.value.code == "INVALID_TRANSITION"
    # rejected 之后评测不再适用
    assert service.engine.evaluate(intake.proposal_id).status == "not_applicable"


def test_canary_and_rollback_delegate_to_rollout_hooks(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    pid = _passing(bench, "prop_lc_canary")
    service = bench.service
    service.transition(pid, "validated")
    service.transition(pid, "approved")

    real_rollout = service.rollout
    service.lifecycle._rollout = None
    with pytest.raises(LifecycleError) as exc:
        service.transition(pid, "canary")
    assert exc.value.code == "ROLLOUT_UNAVAILABLE"
    assert service.lifecycle.status(pid) == "approved"

    rollout = _FakeRollout()
    service.lifecycle._rollout = rollout
    rollout.fail = True
    with pytest.raises(RuntimeError):
        service.transition(pid, "canary")
    assert service.lifecycle.status(pid) == "approved"  # 钩子失败不迁移

    rollout.fail = False
    service.transition(pid, "canary")
    assert service.lifecycle.status(pid) == "canary"
    assert rollout.calls == [("start_canary", pid, service.lifecycle._actor())]
    service.transition(pid, "rolled_back", reason="成功率跌破阈值")
    assert service.lifecycle.status(pid) == "rolled_back"
    assert rollout.calls[-1][0] == "rollback"
    service.lifecycle._rollout = real_rollout
    with pytest.raises(LifecycleError) as exc:
        service.transition(pid, "active", reason="manual")
    assert exc.value.code == "INVALID_TRANSITION"


def test_superseded_from_candidate(tmp_path: Path) -> None:
    bench = Bench(tmp_path)
    intake = bench.service.submit(bench.proposal(proposal_id="prop_lc_sup"))
    assert intake.ok
    bench.service.transition(intake.proposal_id, "superseded", reason="基线已变化")
    assert bench.service.lifecycle.status(intake.proposal_id) == "superseded"
    with pytest.raises(LifecycleError):
        bench.service.transition(intake.proposal_id, "validated")
