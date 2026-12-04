"""进化页 ViewModel 的纯展示口径：标题、双维度状态、指标格式与步骤条。"""

from __future__ import annotations

from smartaccess.desktop.viewmodels.evolution_vm import (
    EvolutionViewModel,
    humanize_issue,
    humanize_lifecycle_error,
    proposal_title,
)


def _detail(
    status: str = "candidate",
    *,
    evaluation_status: str = "done",
    decision: str | None = "PASS",
    risk: str = "R1",
    artifact_type: str = "workflow",
    checks: list | None = None,
    transitions: list | None = None,
    canary: dict | None = None,
    evaluation: dict | None = None,
) -> dict:
    return {
        "lifecycle_status": status,
        "evaluation_status": evaluation_status,
        "decision": decision,
        "effective_risk_level": risk,
        "proposal": {
            "proposal_id": "p1",
            "artifact_type": artifact_type,
            "artifact_id": "wf_demo",
            "mutation": [
                {"op": "set_expected_text", "step_id": "observe_result", "expected_text": ["46", "四十六"]}
            ],
            "rationale": "rationale",
        },
        "checks": checks if checks is not None else [{"name": "schema", "passed": True, "detail": "ok"}],
        "transitions": transitions or [],
        "canary": canary,
        "evaluation": evaluation,
    }


def _pass_evaluation() -> dict:
    return {
        "status": "done",
        "decision": "PASS",
        "case_ids": ["c1", "c2", "c3", "c4", "c5", "c6"],
        "statistics": {
            "wins": 6,
            "losses": 0,
            "ties": 0,
            "decided": 6,
            "min_decided": 6,
            "p_value": 0.03125,
            "alpha": 0.05,
            "verdict": "established",
            "underpowered": False,
        },
        "result": {
            "metrics": {
                "task_success_rate": {"baseline": 0.0, "candidate": 1.0, "delta": 1.0},
                "step_first_pass_rate": {"baseline": 0.5, "candidate": 1.0, "delta": 0.5},
            },
            "safety_gate_results": [
                {"gate": "no_unauthorized_action", "passed": True, "detail": "ok"},
                {"gate": "evidence_complete", "passed": True, "detail": "ok"},
                {"gate": "baseline_stable", "passed": True, "detail": "ok"},
            ],
        },
        "per_case": [],
    }


def test_proposal_title_uses_business_language() -> None:
    one = {"mutation": [{"op": "set_expected_text", "step_id": "observe_result", "expected_text": ["46"]}]}
    assert proposal_title(one) == "调整 observe_result 的期望文本"
    many_same = {
        "mutation": [
            {"op": "set_expected_text", "step_id": "observe_result", "expected_text": ["46"]},
            {"op": "set_match_mode", "step_id": "observe_result", "match_mode": "contains"},
        ]
    }
    assert proposal_title(many_same) == "调整 observe_result 等 2 项设置"
    many_diff = {
        "mutation": [
            {"op": "set_expected_text", "step_id": "observe_result", "expected_text": ["46"]},
            {"op": "set_timeout_seconds", "step_id": "other", "timeout_seconds": 3},
        ]
    }
    assert proposal_title(many_diff).startswith("调整 observe_result 的期望文本 等 2 处变更")


def test_lifecycle_and_evaluation_labels_are_distinct() -> None:
    detail = _detail("candidate", decision="PASS")
    assert EvolutionViewModel.lifecycle_status_view(detail).label == "待评测"
    assert EvolutionViewModel.evaluation_status_view(detail).label == "通过"

    detail = _detail("validated", decision="PASS")
    assert EvolutionViewModel.lifecycle_status_view(detail).label == "待批准"
    assert EvolutionViewModel.evaluation_status_view(detail).label == "通过"

    detail = _detail("approved", decision="PASS")
    assert EvolutionViewModel.lifecycle_status_view(detail).label == "待灰度"


def test_metric_tiles_format_percent_points_and_p_value() -> None:
    detail = _detail("candidate", evaluation=_pass_evaluation())
    tiles = EvolutionViewModel.metric_tiles(detail)
    assert [tile.value for tile in tiles] == ["6", "+100.0", "+50.0", "0.031"]
    assert [tile.unit for tile in tiles] == ["条", "个百分点", "个百分点", ""]
    assert tiles[1].caption == "基线 0% → 候选 100%"
    assert tiles[3].caption == "差异显著 · 候选更优"


def test_underpowered_p_value_warns_instead_of_passing() -> None:
    evaluation = _pass_evaluation()
    evaluation["statistics"].update(underpowered=True, decided=4, min_decided=6, p_value=0.125, verdict="inconclusive")
    detail = _detail("candidate", evaluation=evaluation)
    tiles = EvolutionViewModel.metric_tiles(detail)
    assert tiles[3].caption == "样本不足 · 不能判断"
    assert tiles[3].detail == "有效配对 4 / 6"
    assert tiles[3].kind == "warning"


def test_rejection_step_marks_actual_stage() -> None:
    rejected_at_intake = _detail("rejected", evaluation_status="not_found", decision=None, transitions=[])
    assert EvolutionViewModel.step_states(rejected_at_intake) == ["failed", "pending", "pending", "pending"]

    rejected_after_pass = _detail(
        "rejected",
        transitions=[{"from_status": "candidate", "to_status": "rejected", "reason": "重复"}],
    )
    assert EvolutionViewModel.step_states(rejected_after_pass) == ["done", "done", "rejected", "pending"]

    rejected_after_approval = _detail(
        "rejected",
        transitions=[{"from_status": "approved", "to_status": "rejected", "reason": "取消"}],
    )
    assert EvolutionViewModel.step_states(rejected_after_approval) == ["done", "done", "done", "rejected"]


def test_canary_progress_segments_and_rollback() -> None:
    canary = {
        "state": "canary",
        "runs_done": 2,
        "runs_required": 5,
        "runs": [{"status": "completed"}, {"status": "completed"}],
        "outcome": None,
    }
    progress = EvolutionViewModel.canary_progress(_detail("canary", canary=canary))
    assert progress.segments == ("done", "done", "pending", "pending", "pending")
    assert progress.text == "2 / 5 次运行"
    assert progress.visible

    rolled = {
        "state": "rolled_back",
        "runs_done": 1,
        "runs_required": 5,
        "runs": [{"status": "failed"}],
        "outcome": "自动回滚：成功率下降",
    }
    progress = EvolutionViewModel.canary_progress(_detail("rolled_back", canary=rolled))
    assert progress.segments == ("failed", "reverted", "pending", "pending", "pending")
    assert progress.text == "已回滚"


def test_summary_next_steps_follow_lifecycle() -> None:
    assert "确认评测结果" in EvolutionViewModel.summary_view(_detail("candidate", evaluation=_pass_evaluation())).next_step
    assert "人工批准" in EvolutionViewModel.summary_view(_detail("validated")).next_step
    assert "开始灰度" in EvolutionViewModel.summary_view(_detail("approved")).next_step
    assert "已正式生效" in EvolutionViewModel.summary_view(_detail("active")).headline
    assert "已回滚" in EvolutionViewModel.summary_view(_detail("rolled_back")).headline
    assert EvolutionViewModel.step_states(_detail("superseded")) == ["reverted", "pending", "pending", "pending"]
    assert EvolutionViewModel.step_details(_detail("superseded"))[0] == "基线已更新"
    assert "已被取代" in EvolutionViewModel.summary_view(_detail("superseded")).headline


def test_evaluation_failure_and_restore_failure_are_explicit() -> None:
    failed = _detail("candidate", evaluation_status="failed", decision=None, evaluation={"status": "failed", "error": "boom"})
    assert EvolutionViewModel.summary_view(failed).headline == "评测执行失败"
    assert EvolutionViewModel.step_states(failed) == ["done", "failed", "pending", "pending"]
    assert EvolutionViewModel.step_details(failed)[1] == "评测失败"

    restore = _detail(
        "canary",
        canary={
            "state": "restore_failed",
            "runs_done": 1,
            "runs_required": 5,
            "runs": [{"status": "completed"}],
            "outcome": "restored revision mismatch",
        },
    )
    assert EvolutionViewModel.summary_view(restore).headline == "恢复基线失败"
    assert EvolutionViewModel.step_states(restore) == ["done", "done", "done", "failed"]


def test_status_groups_and_parser_canary_copy() -> None:
    assert EvolutionViewModel.status_group("candidate") == "action"
    assert EvolutionViewModel.status_group("canary") == "running"
    assert EvolutionViewModel.status_group("rejected") == "closed"
    parser = _detail("approved", artifact_type="parser")
    action = EvolutionViewModel.primary_action(parser)
    assert action.label == "开始灰度" and action.target == "canary"
    approved = EvolutionViewModel.summary_view(parser)
    assert approved.headline == "已批准，等待激活"
    assert "golden" in approved.next_step

    # 激活即校验：parser 的 canary 进度按 golden 条数计，不等真实运行
    parser = _detail("approved", artifact_type="parser")
    active = _detail(
        "active",
        artifact_type="parser",
        canary={
            "state": "active",
            "artifact_type": "parser",
            "runs_done": 6,
            "runs_required": 6,
            "runs": [{"status": "completed", "session_id": "golden:g1"}] * 6,
            "outcome": "6/6 goldens verified",
        },
    )
    assert "6 条 golden" in EvolutionViewModel.summary_view(active).reason
    progress = EvolutionViewModel.canary_progress(active)
    assert "6 / 6 条 golden" in progress.text
    assert progress.segments == ("done",) * 6


def test_workflow_canary_copy_still_counts_runs() -> None:
    workflow = _detail(
        "active",
        canary={"state": "active", "runs_done": 5, "runs_required": 5, "runs": [{"status": "completed"}] * 5},
    )
    assert "5 次灰度运行" in EvolutionViewModel.summary_view(workflow).reason
    assert "5 / 5 次运行" in EvolutionViewModel.canary_progress(workflow).text


def test_humanize_issue_and_lifecycle_error() -> None:
    assert "基线版本已过期" in humanize_issue({"code": "STALE_BASE_REVISION", "message": "stale"})
    assert "高风险" in humanize_lifecycle_error("HIGH_RISK_CONFIRMATION_REQUIRED", "risk")
    assert "CANARY_IN_PROGRESS" in humanize_lifecycle_error("CANARY_IN_PROGRESS", "another canary")
