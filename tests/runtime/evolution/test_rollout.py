"""M3-7：部署后观察式灰度——候选写入正式路径、监控真实运行、三条触发自动回滚、人工回滚、启动恢复。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from test_evaluation_engine import _ScriptedEvaluator
from test_workflow_evaluator import _station

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.domain.run_session import RunContext
from smartaccess.runtime.evolution import RolloutError
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import WorkflowContract
from smartaccess.shared.contracts.evolution import ImprovementProposal

NOW = datetime(2026, 12, 2, 11, 0, tzinfo=UTC)


def _approved(workspace: Path, proposal_id: str = "prop_canary_001"):
    """脚本化评测 6 胜 → PASS → validated → approved；返回 (facade, strict, pid, target)。"""

    facade, _anchors, strict = _station(workspace)
    service = facade.evolution
    service.engine.register(_ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    proposal = ImprovementProposal.model_validate(
        {
            "proposal_id": proposal_id,
            "source_system": "science_discovery",
            "artifact_type": "workflow",
            "artifact_id": strict.metadata.workflow_id,
            "base_revision": strict.content_revision,
            "mutation": [
                {"op": "set_match_mode", "step_id": "observe_results", "match_mode": "contains"}
            ],
            "evidence_refs": [{"kind": "eval_case", "ref": "feishu_lark_search"}],
            "risk_level": "R1",
            "rationale": "equals misreads multi-line results",
            "created_at": NOW.isoformat(),
        }
    )
    intake = service.submit(proposal)
    assert intake.ok, intake.issues
    assert service.engine.evaluate(proposal_id).decision == "PASS"
    service.transition(proposal_id, "validated")
    service.transition(proposal_id, "approved", actor="local:zhangsan")
    return facade, strict, proposal_id, intake.target_revision


def _run_once(facade) -> str:
    workflow = facade.get_workflow("wf_feishu_tiny")
    session = facade.start_run(
        workflow=workflow, background=False, context=RunContext(mode="shadow_dry_run")
    )
    return session.session_id


def test_canary_deploys_candidate_and_promotes_after_min_runs(tmp_path: Path) -> None:
    facade, strict, pid, target = _approved(tmp_path)
    service = facade.evolution
    assert facade.get_workflow("wf_feishu_tiny").content_revision == strict.content_revision

    service.transition(pid, "canary")
    assert service.lifecycle.status(pid) == "canary"
    assert facade.get_workflow("wf_feishu_tiny").content_revision == target
    status = service.rollout.status(pid)
    assert status["state"] == "canary" and status["runs_done"] == 0 and status["runs_required"] == 5
    assert status["baseline_revision"] == strict.content_revision
    release_dir = tmp_path / "evolution" / "releases" / pid
    assert (release_dir / "baseline.json").is_file() and (release_dir / "release.json").is_file()
    backup = json.loads((release_dir / "baseline.json").read_text(encoding="utf-8"))["document"]
    assert backup["steps"][-1]["match_mode"] == "equals"

    for _ in range(5):
        _run_once(facade)
    status = service.rollout.status(pid)
    assert status["state"] == "active" and status["runs_done"] == 5
    assert all(run["status"] == "completed" and run["evidence_ok"] for run in status["runs"])
    assert service.lifecycle.status(pid) == "active"
    assert service.lifecycle.history(pid)[-1].actor == "rollout-monitor"
    assert facade.get_workflow("wf_feishu_tiny").content_revision == target
    summary = service.evaluation_summary(pid)
    assert summary["lifecycle_status"] == "active"
    assert summary["canary"]["state"] == "active"


def test_evidence_failure_triggers_automatic_rollback(tmp_path: Path) -> None:
    facade, strict, pid, target = _approved(tmp_path)
    service = facade.evolution
    service.transition(pid, "canary")
    assert facade.get_workflow("wf_feishu_tiny").content_revision == target

    def broken_export(session_id: str):
        raise OSError("disk full")

    facade.export_evidence_bundle = broken_export  # type: ignore[method-assign]
    _run_once(facade)

    status = service.rollout.status(pid)
    assert status["state"] == "rolled_back"
    assert "证据不完整" in (status["outcome"] or "")
    assert service.lifecycle.status(pid) == "rolled_back"
    last = service.lifecycle.history(pid)[-1]
    assert last.from_status == "canary" and last.to_status == "rolled_back"
    assert last.actor == "rollout-monitor" and "自动回滚" in last.reason
    assert facade.get_workflow("wf_feishu_tiny").content_revision == strict.content_revision
    assert service.rollout.current()["state"] == "rolled_back"


def test_manual_rollback_restores_baseline(tmp_path: Path) -> None:
    facade, strict, pid, target = _approved(tmp_path)
    service = facade.evolution
    service.transition(pid, "canary")
    _run_once(facade)
    assert service.rollout.status(pid)["runs_done"] == 1

    service.transition(pid, "rolled_back", reason="人工决定回退", actor="local:lisi")
    assert service.lifecycle.status(pid) == "rolled_back"
    assert facade.get_workflow("wf_feishu_tiny").content_revision == strict.content_revision
    assert service.rollout.status(pid)["outcome"] == "人工决定回退"
    release = json.loads(
        (tmp_path / "evolution" / "releases" / pid / "release.json").read_text(encoding="utf-8")
    )
    assert release["state"] == "rolled_back"


def test_startup_recovery_rolls_back_when_candidate_replaced(tmp_path: Path) -> None:
    facade, strict, pid, _target = _approved(tmp_path)
    facade.evolution.transition(pid, "canary")
    doc = facade.get_workflow("wf_feishu_tiny").model_dump(mode="json", exclude_none=True)
    doc["steps"][-1]["expected_text"] = "别的"
    facade.save_workflow(WorkflowContract.model_validate(doc))
    tampered = facade.get_workflow("wf_feishu_tiny").content_revision

    fresh = build_runtime_facade(
        AppSettings(workspace_dir=tmp_path, ocr_mode="stub", automation_provider="stub")
    )
    assert fresh.get_workflow("wf_feishu_tiny").content_revision == tampered
    fresh.evolution  # 启动恢复在服务构造时执行
    assert fresh.get_workflow("wf_feishu_tiny").content_revision == strict.content_revision
    assert fresh.evolution.lifecycle.status(pid) == "rolled_back"
    assert "启动恢复" in (fresh.evolution.rollout.status(pid)["outcome"] or "")


def test_restore_failure_is_surfaced_not_hidden(tmp_path: Path) -> None:
    facade, _strict, pid, _target = _approved(tmp_path)
    service = facade.evolution
    service.transition(pid, "canary")
    (tmp_path / "evolution" / "releases" / pid / "baseline.json").unlink()
    with pytest.raises(RolloutError) as exc:
        service.transition(pid, "rolled_back", reason="人工回退")
    assert exc.value.code == "BASELINE_MISSING"
    assert service.rollout.status(pid)["state"] == "restore_failed"
    assert service.lifecycle.status(pid) == "canary"


def test_second_canary_is_refused_and_parser_canary_is_supported(tmp_path: Path) -> None:
    facade, strict, pid, _target = _approved(tmp_path, "prop_canary_a")
    service = facade.evolution
    service.transition(pid, "canary")

    proposal = ImprovementProposal.model_validate(
        {
            "proposal_id": "prop_parser_001",
            "source_system": "science_discovery",
            "artifact_type": "parser",
            "artifact_id": "spectrum.csv@1.0.0",
            "base_revision": facade.data_intelligence.registry.get(
                "spectrum.csv", "1.0.0"
            ).config_hash,
            "mutation": [{"op": "set_config", "path": "peaks.min_prominence", "value": 0.07}],
            "evidence_refs": [{"kind": "eval_case", "ref": "feishu_lark_search"}],
            "risk_level": "R0",
            "rationale": "parser tweak",
            "created_at": NOW.isoformat(),
        }
    )
    intake = service.submit(proposal)
    assert intake.ok, intake.issues
    # 同一站端同时只能有一个灰度
    with pytest.raises(Exception) as exc:
        service.rollout.start_canary("prop_parser_001", actor="local:x", reason="")
    assert getattr(exc.value, "code", "") == "CANARY_IN_PROGRESS"

    service.transition(pid, "rolled_back", reason="reset")
    # parser 灰度（M3-8）：直接部署后由 settle 用仓库 golden 校验，结局只可能是 active / rolled_back
    service.rollout.start_canary("prop_parser_001", actor="local:x", reason="")
    service.rollout.settle("prop_parser_001")
    assert service.rollout.status("prop_parser_001")["state"] in {"active", "rolled_back"}
    # 没走 lifecycle.transition，审计里没有 approved → canary 这一条；settle 自己补了 canary → 终态
    assert service.lifecycle.status("prop_parser_001") == service.rollout.status("prop_parser_001")["state"]


def test_anchor_canary_deploys_candidate_and_promotes(tmp_path: Path) -> None:
    """M3-8：锚点灰度走 save_instrument + capabilities 复核（CapabilityStore.errors 是 property）。"""

    facade, anchors, _strict = _station(tmp_path)
    service = facade.evolution
    service.engine.register(
        _ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}, artifact_type="anchor")
    )
    proposal = ImprovementProposal.model_validate(
        {
            "proposal_id": "prop_anchor_canary_001",
            "source_system": "science_discovery",
            "artifact_type": "anchor",
            "artifact_id": anchors.profile_id,
            "base_revision": anchors.content_revision,
            "mutation": [
                {
                    "op": "set_observe_region",
                    "anchor_id": "search_results",
                    "region": {"x": 0.3, "y": 0.1, "width": 0.4, "height": 0.4},
                }
            ],
            "evidence_refs": [{"kind": "eval_case", "ref": "feishu_lark_search"}],
            "risk_level": "R1",
            "rationale": "observe region was calibrated over the navigation bar",
            "created_at": NOW.isoformat(),
        }
    )
    intake = service.submit(proposal)
    assert intake.ok, intake.issues
    assert service.engine.evaluate("prop_anchor_canary_001").decision == "PASS"
    service.transition("prop_anchor_canary_001", "validated")
    service.transition("prop_anchor_canary_001", "approved", actor="local:zhangsan")
    before = facade.get_instrument(anchors.profile_id).content_revision

    service.transition("prop_anchor_canary_001", "canary")

    deployed = facade.get_instrument(anchors.profile_id)
    assert deployed.content_revision == intake.target_revision != before
    for _ in range(5):
        _run_once(facade)
    assert service.rollout.status("prop_anchor_canary_001")["state"] == "active"
    assert service.lifecycle.status("prop_anchor_canary_001") == "active"
    release = json.loads(
        (tmp_path / "evolution" / "releases" / "prop_anchor_canary_001" / "baseline.json").read_text(
            encoding="utf-8"
        )
    )["document"]
    assert release["profile_id"] == anchors.profile_id


def test_cli_transition_and_status(tmp_path: Path, capsys) -> None:
    from smartaccess.cli import evolution as cli

    _facade, _strict, pid, _target = _approved(tmp_path)
    base = ["--workspace", str(tmp_path)]

    assert cli.entrypoint([*base, "transition", pid, "canary"]) == 0
    assert cli.entrypoint([*base, "status"]) == 0
    out = capsys.readouterr().out
    assert pid in out and "canary" in out
    assert cli.entrypoint([*base, "transition", pid, "rolled_back", "--reason", "cli 回退"]) == 0
    capsys.readouterr()
    assert cli.entrypoint([*base, "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "rolled_back"
    assert cli.entrypoint([*base, "transition", pid, "validated"]) == 1
