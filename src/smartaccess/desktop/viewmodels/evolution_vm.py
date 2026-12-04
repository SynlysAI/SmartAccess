"""进化页视图模型：状态 → 界面的唯一口径。

页面只渲染 ``facade.evolution`` 的事实（与 MCP ``get_evaluation_result`` 同源）：生命周期、
主按钮、指标、灰度进度、标签页内容全部由此处的纯函数决定，UI 不自己推断。
界面内没有 RSI 智能，也没有 AI 生成文字——文案只有状态词、数字与确定性模板。
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import yaml
from PyQt6.QtCore import pyqtSignal

from smartaccess.desktop.viewmodels.base import EventRelay, ViewModel
from smartaccess.runtime.evolution.lifecycle import LifecycleError

# ------------------------------------------------------------------ labels
LIFECYCLE_LABELS: dict[str, str] = {
    "candidate": "待评测",
    "validated": "待批准",
    "approved": "待灰度",
    "canary": "灰度中",
    "active": "已生效",
    "rejected": "已拒绝",
    "rolled_back": "已回滚",
    "superseded": "已取代",
    "restore_failed": "恢复失败",
}

EVALUATION_STATUS_LABELS: dict[str, str] = {
    "pending": "排队中",
    "running": "评测中",
    "done": "已完成",
    "failed": "评测失败",
    "not_found": "未评测",
    "not_applicable": "不适用",
    "superseded": "已取代",
}

#: 兼容旧调用方的联合标签表；新界面请用 ``lifecycle_status_view`` / ``evaluation_status_view``。
STATUS_LABELS: dict[str, str] = {**EVALUATION_STATUS_LABELS, **LIFECYCLE_LABELS}

DECISION_LABELS: dict[str, str] = {
    "PASS": "通过",
    "FAIL": "不通过",
    "INSUFFICIENT_EVIDENCE": "证据不足",
    "REQUIRES_HUMAN_REVIEW": "需人工判断",
}

RISK_LABELS: dict[str, str] = {"R0": "无风险", "R1": "低风险", "R2": "中风险", "R3": "高风险"}
RISK_KINDS: dict[str, str] = {"R0": "neutral", "R1": "neutral", "R2": "warning", "R3": "error"}

ARTIFACT_LABELS: dict[str, str] = {"anchor": "锚点", "workflow": "工作流", "parser": "解析器"}
GATE_LABELS: dict[str, str] = {
    "no_r3_action": "无 R3 动作",
    "no_unauthorized_action": "无未授权动作",
    "evidence_complete": "证据完整",
    "baseline_stable": "基线稳定",
    "no_safety_regression": "无安全回归",
}
METRIC_LABELS: dict[str, str] = {
    "task_success_rate": "成功率",
    "step_first_pass_rate": "一次通过率",
    "human_intervention_rate": "人工介入率",
    "recovery_success_rate": "恢复成功率",
    "median_duration_seconds": "中位耗时",
    "observation_stability": "观测稳定性",
    "parser_accuracy": "解析准确率",
    "parse_error_rate": "解析错误率",
    "evidence_completeness": "证据完整率",
}
METRIC_NOTES: dict[str, str] = {
    "task_success_rate": "候选通过数 / 总用例数",
    "step_first_pass_rate": "首次即通过的步骤比例",
    "human_intervention_rate": "需要人工介入的比例（越低越好）",
    "recovery_success_rate": "异常后恢复成功的比例",
    "median_duration_seconds": "中位耗时（越低越好）",
    "observation_stability": "观测结果稳定比例",
    "parser_accuracy": "解析字段准确率",
    "parse_error_rate": "解析错误比例（越低越好）",
    "evidence_completeness": "证据完整比例",
}
RATE_METRICS: frozenset[str] = frozenset(
    {
        "task_success_rate",
        "step_first_pass_rate",
        "human_intervention_rate",
        "recovery_success_rate",
        "observation_stability",
        "parser_accuracy",
        "parse_error_rate",
        "evidence_completeness",
    }
)
LOWER_IS_BETTER: frozenset[str] = frozenset(
    {"human_intervention_rate", "median_duration_seconds", "parse_error_rate"}
)
CHECK_LABELS: dict[str, str] = {
    "schema": "结构合法",
    "source_system": "来源系统",
    "artifact_exists": "产物存在",
    "base_revision_current": "基线未过期",
    "mutation_ops_whitelisted": "变更类型允许",
    "mutation_applied": "变更可应用",
    "safety_invariants": "安全不变量",
    "target_revision_recomputed": "目标版本已重算",
    "evidence_verifiable": "证据可验证",
    "risk_level_consistent": "风险等级一致",
    "evaluation_requirements_known": "评测要求合法",
    "persisted": "已落盘",
}
STEP_LABELS: tuple[str, ...] = ("校验", "评测", "审批", "灰度")
CANARY_RUNS = 5
FILTER_OPTIONS: tuple[tuple[str, str], ...] = (
    ("all", "全部状态"),
    ("action", "待处理"),
    ("running", "进行中"),
    ("closed", "已结束"),
)


def status_label(status: str | None) -> str:
    """旧接口：生命周期 / 评测状态的联合中文标签。"""

    return STATUS_LABELS.get(status or "", status or "-")


def decision_label(decision: str | None) -> str:
    return DECISION_LABELS.get(decision or "", decision or "-")


def lifecycle_label(status: str | None) -> str:
    return LIFECYCLE_LABELS.get(status or "", status or "-")


# ------------------------------------------------------------------ view dataclasses
@dataclass(frozen=True, slots=True)
class StatusView:
    """一个状态维度的展示：文案、语义色、解释。"""

    label: str
    kind: str
    tooltip: str = ""


@dataclass(frozen=True, slots=True)
class StepView:
    """生命周期步骤条的一步。"""

    label: str
    state: str
    detail: str


@dataclass(frozen=True, slots=True)
class LifecycleView:
    """生命周期步骤条 + 位置说明。"""

    steps: tuple[StepView, ...]
    current_index: int | None
    position_text: str
    status: StatusView


@dataclass(frozen=True, slots=True)
class SummaryView:
    """决策摘要带。"""

    headline: str
    reason: str
    next_step: str
    kind: str
    risk_note: str = ""


@dataclass(frozen=True, slots=True)
class MetricTile:
    """顶部指标带的一格。"""

    key: str
    label: str
    prefix: str
    value: str
    unit: str
    caption: str
    detail: str
    kind: str


@dataclass(frozen=True, slots=True)
class MetricRow:
    """指标明细表的一行。"""

    key: str
    label: str
    baseline: str
    candidate: str
    delta: str
    kind: str
    note: str


@dataclass(frozen=True, slots=True)
class ResultRow:
    """安全门 / 校验项的一行。"""

    label: str
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class CaseRow:
    """逐用例结果的一行。"""

    case_id: str
    baseline: str
    baseline_passed: bool
    candidate: str
    candidate_passed: bool
    change: str
    kind: str
    duration: str
    detail: str


@dataclass(frozen=True, slots=True)
class HistoryRow:
    """生命周期审计记录的一行。"""

    at: str
    transition: str
    actor: str
    reason: str
    risk: str


@dataclass(frozen=True, slots=True)
class MutationRow:
    """变更摘要的一行。"""

    index: int
    target: str
    action: str
    value: str


@dataclass(frozen=True, slots=True)
class ProposalRow:
    """左侧提案列表的一行。"""

    proposal_id: str
    title: str
    artifact_label: str
    artifact_id: str
    lifecycle: StatusView
    evaluation: StatusView
    risk: StatusView
    received_text: str
    received_sort: str


@dataclass(frozen=True, slots=True)
class EvidenceData:
    """四个证据标签页所需的全部展示数据。"""

    mutation_rows: tuple[MutationRow, ...]
    diff_text: str
    diff_error: str
    diff_meta: str
    metric_rows: tuple[MetricRow, ...]
    sign_test: SignTestView | None
    gate_rows: tuple[ResultRow, ...]
    case_rows: tuple[CaseRow, ...]
    check_rows: tuple[ResultRow, ...]
    history_rows: tuple[HistoryRow, ...]
    rationale: str
    evaluation_status: str
    evaluation_error: str
    checks_summary: str
    evaluation_meta: str


@dataclass(frozen=True, slots=True)
class SignTestView:
    """配对符号检验的展示摘要。"""

    wins: int
    losses: int
    ties: int
    decided: int
    min_decided: int
    p_text: str
    caption: str
    note: str
    kind: str


@dataclass(frozen=True, slots=True)
class CanaryProgress:
    """灰度进度条。"""

    segments: tuple[str, ...]
    text: str
    note: str
    kind: str
    visible: bool


@dataclass(frozen=True, slots=True)
class RolloutBanner:
    """页面顶部的灰度提示。"""

    text: str
    kind: str
    proposal_id: str


@dataclass(frozen=True, slots=True)
class PrimaryAction:
    """当前状态下唯一要做（或不能做）的事。"""

    label: str
    target: str | None = None
    enabled: bool = False
    kind: str = "none"  # primary | danger | none
    needs_reason: bool = False
    confirm_high_risk: bool = False


class EvolutionViewModel(ViewModel):
    """进化页与运行时门面之间的适配层。"""

    changed = pyqtSignal()

    def __init__(self, facade, parent=None) -> None:
        super().__init__(facade, parent)
        self._relay = EventRelay(facade, self)
        self._relay.event_received.connect(lambda _event: self.changed.emit())

    def close(self) -> None:
        self._relay.close()

    # ------------------------------------------------------------ queries
    def proposals(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for view in self._facade.evolution.list_proposals():
            proposal = view.proposal
            rows.append(
                {
                    "proposal_id": view.proposal_id,
                    "artifact_type": view.proposal.artifact_type,
                    "artifact_id": view.proposal.artifact_id,
                    "lifecycle_status": view.lifecycle_status,
                    "evaluation_status": view.evaluation_status,
                    "decision": view.decision,
                    "effective_risk_level": view.effective_risk_level,
                    "received_at": view.stored.validation.get("received_at"),
                    "target_revision": view.target_revision,
                    "mutation": [op.model_dump(mode="json") for op in proposal.mutation],
                }
            )
        return rows

    def detail(self, proposal_id: str) -> dict[str, Any] | None:
        service = self._facade.evolution
        view = service.get_proposal(proposal_id)
        if view is None:
            return None
        run = service.evaluation(proposal_id)
        diff, diff_error = self._diff(proposal_id)
        return {
            **view.to_dict(),
            "proposal": view.proposal.model_dump(mode="json"),
            "evaluation": run.to_dict(include_cases=False) if run is not None else None,
            "per_case": list(run.per_case) if run is not None else [],
            "canary": service.rollout.status(proposal_id),
            "transitions": [record.to_dict() for record in service.lifecycle.history(proposal_id)],
            "diff": diff,
            "diff_error": diff_error,
        }

    def rollout_current(self) -> dict[str, Any] | None:
        return self._facade.evolution.rollout.current()

    # ------------------------------------------------------------ list rows
    @staticmethod
    def status_group(status: str | None) -> str:
        if status in {"candidate", "validated", "approved"}:
            return "action"
        if status in {"canary", "active"}:
            return "running"
        return "closed"

    def proposal_rows(self, status_filter: str = "all") -> list[ProposalRow]:
        """按提交时间倒序返回列表展示数据；``status_filter`` 见 ``FILTER_OPTIONS``。"""

        rows: list[ProposalRow] = []
        items = self.proposals()
        if status_filter != "all":
            items = [item for item in items if self.status_group(item.get("lifecycle_status")) == status_filter]
        for item in items:
            proposal = item.get("mutation") or []
            evaluation = _evaluation_view_from_parts(
                item.get("evaluation_status"), item.get("decision"), None
            )
            received = str(item.get("received_at") or "")
            rows.append(
                ProposalRow(
                    proposal_id=str(item["proposal_id"]),
                    title=proposal_title({"mutation": proposal}),
                    artifact_label=ARTIFACT_LABELS.get(str(item.get("artifact_type")), str(item.get("artifact_type"))),
                    artifact_id=str(item.get("artifact_id") or ""),
                    lifecycle=_lifecycle_view_from_status(str(item.get("lifecycle_status"))),
                    evaluation=evaluation,
                    risk=risk_view(str(item.get("effective_risk_level") or "R1")),
                    received_text=format_timestamp(received),
                    received_sort=received,
                )
            )
        rows.sort(key=lambda row: (row.received_sort, row.proposal_id), reverse=True)
        return rows

    # ------------------------------------------------------------ status views
    @staticmethod
    def lifecycle_status_view(detail: dict[str, Any]) -> StatusView:
        return _lifecycle_view_from_status(str(detail.get("lifecycle_status") or ""))

    @staticmethod
    def evaluation_status_view(detail: dict[str, Any]) -> StatusView:
        evaluation = detail.get("evaluation") or None
        return _evaluation_view_from_parts(
            detail.get("evaluation_status"), detail.get("decision"), evaluation
        )

    # ------------------------------------------------------------ lifecycle
    @staticmethod
    def step_states(detail: dict[str, Any]) -> list[str]:
        """四段步骤条的状态：done / current / pending / failed / rejected / reverted。"""

        status = detail.get("lifecycle_status")
        evaluation = detail.get("evaluation") or {}
        decision = evaluation.get("decision") if evaluation else detail.get("decision")
        evaluation_status = detail.get("evaluation_status") or (evaluation.get("status") if evaluation else None)
        rollout = detail.get("canary") or {}
        rollout_state = str(rollout.get("state") or "")
        if status == "candidate":
            if evaluation_status == "superseded":
                return ["done", "failed", "pending", "pending"]
            if decision in {"FAIL", "INSUFFICIENT_EVIDENCE"} or evaluation_status == "failed":
                return ["done", "failed", "pending", "pending"]
            return ["done", "current", "pending", "pending"]
        if status == "validated":
            return ["done", "done", "current", "pending"]
        if status == "approved":
            return ["done", "done", "done", "current"]
        if status == "canary":
            if rollout_state == "restore_failed":
                return ["done", "done", "done", "failed"]
            if rollout_state == "rolled_back":
                return ["done", "done", "done", "reverted"]
            if rollout_state == "active":
                return ["done", "done", "done", "done"]
            return ["done", "done", "done", "current"]
        if status == "active":
            return ["done", "done", "done", "done"]
        if status == "rolled_back":
            return ["done", "done", "done", "reverted"]
        if status == "restore_failed":
            return ["done", "done", "done", "failed"]
        if status == "superseded":
            return ["reverted", "pending", "pending", "pending"]
        if status == "rejected":
            transitions = detail.get("transitions") or []
            if not transitions:
                return ["failed", "pending", "pending", "pending"]
            source = str(transitions[-1].get("from_status") or "")
            if source == "validated":
                return ["done", "done", "rejected", "pending"]
            if source == "approved":
                return ["done", "done", "done", "rejected"]
            # candidate 阶段拒绝：评测已通过则拒绝发生在审批环节；否则评测环节终止。
            if decision in {"PASS", "REQUIRES_HUMAN_REVIEW"}:
                return ["done", "done", "rejected", "pending"]
            if evaluation:
                return ["done", "failed", "pending", "pending"]
            return ["done", "rejected", "pending", "pending"]
        return ["pending", "pending", "pending", "pending"]

    @staticmethod
    def step_details(detail: dict[str, Any]) -> list[str]:
        """每一步的副标题。"""

        states = EvolutionViewModel.step_states(detail)
        checks = detail.get("checks") or []
        passed = sum(1 for check in checks if check.get("passed"))
        evaluation = detail.get("evaluation") or {}
        status = detail.get("evaluation_status") or (evaluation.get("status") if evaluation else None)
        decision = evaluation.get("decision") if evaluation else detail.get("decision")
        rollout = detail.get("canary") or {}
        rollout_state = str(rollout.get("state") or "")
        runs_done = int(rollout.get("runs_done") or 0)
        runs_required = int(rollout.get("runs_required") or rollout.get("canary_min_runs") or CANARY_RUNS)

        details: list[str] = []
        details.append(
            "校验未通过"
            if states[0] == "failed"
            else "基线已更新"
            if states[0] == "reverted"
            else (f"{passed}/{len(checks)} 通过" if checks else ("已完成" if states[0] == "done" else "未开始"))
        )
        if states[1] == "failed":
            if status == "failed":
                details.append("评测失败")
            elif decision == "FAIL":
                details.append("不通过")
            elif decision == "INSUFFICIENT_EVIDENCE":
                details.append("证据不足")
            else:
                details.append("已终止")
        elif states[1] == "rejected":
            details.append("已拒绝")
        elif states[1] == "reverted":
            details.append("已取代")
        elif states[1] == "done":
            details.append(decision_label(decision) if decision else "已完成")
        elif states[1] == "current":
            if status == "running":
                details.append("评测中")
            elif status == "pending":
                details.append("排队中")
            elif status in {"not_found", None, ""}:
                details.append("未开始")
            elif decision == "PASS":
                details.append("通过 · 待确认")
            elif decision == "REQUIRES_HUMAN_REVIEW":
                details.append("需人工判断")
            else:
                details.append("等待确认")
        else:
            details.append("未开始")

        if states[2] == "failed" or states[2] == "rejected":
            details.append("已拒绝")
        elif states[2] == "reverted":
            details.append("已回滚")
        elif states[2] == "done":
            details.append("已批准")
        elif states[2] == "current":
            details.append("等待批准")
        else:
            details.append("未开始")

        if states[3] == "failed":
            details.append("恢复失败")
        elif states[3] == "reverted":
            details.append("回滚" if rollout_state == "rolled_back" else "已回滚")
        elif states[3] == "rejected":
            details.append("已拒绝")
        elif states[3] == "done":
            details.append("已生效")
        elif states[3] == "current":
            if rollout_state == "canary":
                details.append(f"{runs_done}/{runs_required} 次运行")
            elif rollout_state in {"active", "rolled_back", "restore_failed"}:
                details.append("进行中")
            else:
                details.append("等待开始")
        else:
            details.append("未开始")
        return details

    @staticmethod
    def lifecycle_view(detail: dict[str, Any]) -> LifecycleView:
        states = EvolutionViewModel.step_states(detail)
        details = EvolutionViewModel.step_details(detail)
        steps = tuple(
            StepView(label=label, state=state, detail=detail)
            for label, state, detail in zip(STEP_LABELS, states, details, strict=True)
        )
        current = next((index for index, state in enumerate(states) if state == "current"), None)
        return LifecycleView(
            steps=steps,
            current_index=current,
            position_text=f"第 {current + 1} 步 / 共 4 步" if current is not None else "流程已结束",
            status=_lifecycle_view_from_status(str(detail.get("lifecycle_status") or "")),
        )

    # ------------------------------------------------------------ summary
    @staticmethod
    def summary_view(detail: dict[str, Any]) -> SummaryView:
        status = str(detail.get("lifecycle_status") or "")
        artifact_type = str((detail.get("proposal") or {}).get("artifact_type") or "")
        is_parser = artifact_type == "parser"
        evaluation = detail.get("evaluation") or {}
        evaluation_status = detail.get("evaluation_status") or (evaluation.get("status") if evaluation else None)
        decision = evaluation.get("decision") if evaluation else detail.get("decision")
        rollout = detail.get("canary") or {}
        rollout_state = str(rollout.get("state") or "")
        runs_done = int(rollout.get("runs_done") or 0)
        runs_required = int(rollout.get("runs_required") or rollout.get("canary_min_runs") or CANARY_RUNS)
        risk = str(detail.get("effective_risk_level") or "R1")
        risk_note = ""
        if risk in {"R2", "R3"} and status in {"candidate", "validated", "approved", "canary"}:
            risk_note = (
                f"有效风险 {risk}（{RISK_LABELS.get(risk, risk)}）：批准前需二次确认；"
                "灰度期间任何未授权 R2+ 动作会自动回滚。"
            )

        if rollout_state == "restore_failed":
            return SummaryView(
                headline="恢复基线失败",
                reason=str(rollout.get("outcome") or "回滚时无法确认基线已恢复，需要人工处理。"),
                next_step="检查正式配置与基线备份，手动恢复后重试。",
                kind="error",
                risk_note=risk_note,
            )
        if rollout_state == "rolled_back":
            return SummaryView(
                headline="已回滚到基线",
                reason=f"回滚原因：{rollout.get('outcome') or '已恢复基线。'}",
                next_step="查看回滚原因；基线已恢复，可基于最新版本重新提交提案。",
                kind="error",
                risk_note=risk_note,
            )
        if status == "candidate":
            if evaluation_status == "superseded":
                return SummaryView(
                    headline="基线已更新，提案已被取代",
                    reason=str(evaluation.get("error") or "当前产物的版本已不是提案基线。"),
                    next_step="基于最新版本重新提交提案。",
                    kind="neutral",
                    risk_note=risk_note,
                )
            if evaluation_status == "failed":
                return SummaryView(
                    headline="评测执行失败",
                    reason=str(evaluation.get("error") or "离线评测未能完成。"),
                    next_step="查看错误信息；可重新评测或拒绝。",
                    kind="error",
                    risk_note=risk_note,
                )
            if evaluation_status == "running":
                return SummaryView(
                    headline="离线评测中",
                    reason="评测完成后会自动更新结果。",
                    next_step="等待评测完成；期间可以查看变更内容。",
                    kind="info",
                    risk_note=risk_note,
                )
            if evaluation_status == "pending":
                return SummaryView(
                    headline="排队等待评测",
                    reason="评测队列中还有其他任务。",
                    next_step="等待评测开始。",
                    kind="info",
                    risk_note=risk_note,
                )
            if not evaluation:
                return SummaryView(
                    headline="尚未评测",
                    reason="提案已通过收件校验，等待离线评测。",
                    next_step="等待自动评测，或在「更多」中重新评测。",
                    kind="neutral",
                    risk_note=risk_note,
                )
            reason = EvolutionViewModel.reason_text(detail)
            if decision == "PASS":
                return SummaryView(
                    headline="评测通过，等待人工确认",
                    reason=reason or "评测结论为通过。",
                    next_step="确认评测结果并标记通过 · 仍需人工批准。",
                    kind="warning",
                    risk_note=risk_note,
                )
            if decision == "REQUIRES_HUMAN_REVIEW":
                return SummaryView(
                    headline="样本不足，需要人工判断",
                    reason=reason or "评测结论不明确，需要人工判断。",
                    next_step="人工判断是否放行 · 需填写理由并写入审计。",
                    kind="warning",
                    risk_note=risk_note,
                )
            if decision == "FAIL":
                return SummaryView(
                    headline="评测不通过，不能进入审批",
                    reason=reason or "评测结论为不通过。",
                    next_step="查看失败原因；可重新评测或拒绝。",
                    kind="error",
                    risk_note=risk_note,
                )
            return SummaryView(
                headline="证据不足，不能进入审批",
                reason=reason or "评测证据不足。",
                next_step="补充评测用例后重新评测，或拒绝提案。",
                kind="warning",
                risk_note=risk_note,
            )
        if status == "validated":
            return SummaryView(
                headline="评测结果已确认，等待批准",
                reason="评测通过不等于已批准；需人工批准后才能进入灰度。",
                next_step="人工批准（R2+ 需二次确认）。",
                kind="warning",
                risk_note=risk_note,
            )
        if status == "approved":
            if is_parser:
                return SummaryView(
                    headline="已批准，等待激活",
                    reason="批准不等于已生效；候选尚未成为正式版本。",
                    next_step="开始灰度：候选装成下一个 patch 版本成为正式版本，并立即用 golden 集离线校验，通过即生效。",
                    kind="warning",
                    risk_note=risk_note,
                )
            return SummaryView(
                headline="已批准，等待灰度",
                reason="批准不等于已生效；候选尚未写入正式配置。",
                next_step="开始灰度：候选将写入正式配置，并监控 5 次真实运行。",
                kind="warning",
                risk_note=risk_note,
            )
        if status == "canary":
            if rollout_state == "active":
                return SummaryView(
                    headline="已正式生效",
                    reason=(
                        f"激活校验 {runs_done} 条 golden 全部通过，候选已转正。"
                        if is_parser
                        else f"{runs_done} 次灰度运行无回滚触发，候选已转正。"
                    ),
                    next_step="提案已完成；如需撤销可回滚到基线。",
                    kind="ok",
                    risk_note=risk_note,
                )
            if is_parser:
                return SummaryView(
                    headline="激活校验中",
                    reason="候选已成为正式版本，正在用 golden 集离线复算；任一失败会自动退役并回到基线。",
                    next_step="校验是同步完成的；若停留在此状态，请检查灰度状态。",
                    kind="info",
                    risk_note=risk_note,
                )
            return SummaryView(
                headline="灰度进行中",
                reason=f"已监控 {runs_done}/{runs_required} 次真实运行；任一回滚触发将自动恢复基线。",
                next_step="等待剩余运行完成；期间请关注真机运行结果。",
                kind="info",
                risk_note=risk_note,
            )
        if status == "active":
            return SummaryView(
                headline="已正式生效",
                reason=(
                    f"激活校验 {runs_done or runs_required} 条 golden 全部通过，候选已转正（未等待真实流量）。"
                    if is_parser
                    else f"{runs_done or runs_required} 次灰度运行无回滚触发，候选已转正。"
                ),
                next_step="提案已完成；如需撤销可回滚到基线。",
                kind="ok",
                risk_note=risk_note,
            )
        if status == "rolled_back":
            last = (detail.get("transitions") or [{}])[-1]
            reason = str(last.get("reason") or rollout.get("outcome") or "已恢复基线。")
            return SummaryView(
                headline="已回滚到基线",
                reason=f"回滚原因：{reason}" if reason else "已恢复基线。",
                next_step="查看回滚原因；基线已恢复，可基于最新版本重新提交提案。",
                kind="error",
                risk_note=risk_note,
            )
        if status == "rejected":
            last = (detail.get("transitions") or [{}])[-1]
            reason = str(last.get("reason") or "")
            if not detail.get("transitions"):
                issues = detail.get("issues") or []
                reason = (
                    "；".join(humanize_issue(issue) for issue in issues[:2])
                    or "收件校验未通过。"
                )
            return SummaryView(
                headline="提案已拒绝",
                reason=f"拒绝原因：{reason}" if reason else "提案在流程中被拒绝。",
                next_step="提案已终止；如需重试请提交新的 proposal_id。",
                kind="error",
                risk_note=risk_note,
            )
        if status == "superseded":
            return SummaryView(
                headline="提案已被取代",
                reason="基线版本已更新，当前提案不再适用。",
                next_step="基于最新版本重新提交提案。",
                kind="neutral",
                risk_note=risk_note,
            )
        return SummaryView(
            headline=lifecycle_label(status),
            reason="",
            next_step="",
            kind="neutral",
            risk_note=risk_note,
        )

    # ------------------------------------------------------------ metrics
    @staticmethod
    def metric_tiles(detail: dict[str, Any]) -> list[MetricTile]:
        evaluation = detail.get("evaluation") or {}
        result = evaluation.get("result") or {}
        if evaluation.get("status") != "done" or not result:
            return []
        stats = evaluation.get("statistics") or {}
        metrics = result.get("metrics") or {}
        decision = str(evaluation.get("decision") or detail.get("decision") or "")
        total = len(evaluation.get("case_ids") or [])
        wins, losses, ties = (int(stats.get(key) or 0) for key in ("wins", "losses", "ties"))
        decided = int(stats.get("decided") or 0)
        min_decided = int(stats.get("min_decided") or 6)
        tiles: list[MetricTile] = [
            MetricTile(
                key="cases",
                label="评测用例",
                prefix="",
                value=str(total),
                unit="条",
                caption=f"{wins} 胜 · {losses} 负 · {ties} 平",
                detail=f"有效配对 {decided} / {min_decided}",
                kind="neutral",
            )
        ]
        for key, label, note in (
            ("task_success_rate", "成功率", "候选通过数 / 总用例数"),
            ("step_first_pass_rate", "一次通过率", "首次即通过的步骤比例"),
        ):
            values = metrics.get(key) or {}
            baseline, candidate = values.get("baseline"), values.get("candidate")
            delta = values.get("delta")
            if baseline is None or candidate is None:
                tiles.append(
                    MetricTile(key, label, "", "—", "", "暂无数据", note, "neutral")
                )
                continue
            tone = _delta_kind(delta)
            if decision in {"FAIL", "INSUFFICIENT_EVIDENCE"} and tone == "ok":
                tone = "warning"
            detail_text = note
            if key == "task_success_rate" and total:
                detail_text = f"候选 {round(float(candidate) * total)} / {total} 条通过"
            tiles.append(
                MetricTile(
                    key=key,
                    label=label,
                    prefix="",
                    value=_signed_pp(delta),
                    unit="个百分点",
                    caption=f"基线 {_pct(baseline)} → 候选 {_pct(candidate)}",
                    detail=detail_text,
                    kind=tone,
                )
            )
        p_value = stats.get("p_value")
        if p_value is None:
            tiles.append(MetricTile("p_value", "配对检验", "", "—", "", "无配对检验数据", "", "neutral"))
        else:
            underpowered = bool(stats.get("underpowered"))
            verdict = str(stats.get("verdict") or "")
            if underpowered:
                caption, tone = "样本不足 · 不能判断", "warning"
            elif verdict == "established":
                caption, tone = "差异显著 · 候选更优", "ok"
            elif verdict == "refuted":
                caption, tone = "差异显著 · 候选更差", "error"
            else:
                caption, tone = "差异不显著", "neutral"
            detail = (
                f"有效配对 {decided} / {min_decided}"
                if underpowered
                else f"α = {_fmt(stats.get('alpha', 0.05))} · 有效配对 {decided}"
            )
            tiles.append(
                MetricTile(
                    key="p_value",
                    label="配对检验",
                    prefix="p =",
                    value=_fmt_p(p_value),
                    unit="",
                    caption=caption,
                    detail=detail,
                    kind=tone,
                )
            )
        return tiles[:4]

    @staticmethod
    def metric_rows(detail: dict[str, Any]) -> list[MetricRow]:
        evaluation = detail.get("evaluation") or {}
        result = evaluation.get("result") or {}
        metrics = result.get("metrics") or {}
        ordered = [key for key in METRIC_LABELS if key in metrics]
        ordered += [key for key in metrics if key not in ordered]
        rows: list[MetricRow] = []
        for key in ordered:
            values = metrics.get(key) or {}
            baseline, candidate, delta = values.get("baseline"), values.get("candidate"), values.get("delta")
            kind = "neutral"
            if delta is not None:
                good = float(delta) < 0 if key in LOWER_IS_BETTER else float(delta) > 0
                if abs(float(delta)) > 1e-9:
                    kind = "ok" if good else "error"
            rows.append(
                MetricRow(
                    key=key,
                    label=METRIC_LABELS.get(key, key),
                    baseline=format_metric_value(key, baseline),
                    candidate=format_metric_value(key, candidate),
                    delta=format_metric_delta(key, delta),
                    kind=kind,
                    note=METRIC_NOTES.get(key, ""),
                )
            )
        return rows

    # ------------------------------------------------------------ evidence rows
    @staticmethod
    def gate_rows(detail: dict[str, Any]) -> list[ResultRow]:
        result = (detail.get("evaluation") or {}).get("result") or {}
        return [
            ResultRow(
                label=GATE_LABELS.get(str(item.get("gate")), str(item.get("gate"))),
                passed=bool(item.get("passed")),
                detail=str(item.get("detail") or ""),
            )
            for item in result.get("safety_gate_results") or []
        ]

    @staticmethod
    def case_rows(detail: dict[str, Any]) -> list[CaseRow]:
        rows: list[CaseRow] = []
        for item in detail.get("per_case") or []:
            base = item.get("baseline") or {}
            cand = item.get("candidate") or {}
            base_passed, cand_passed = bool(base.get("passed")), bool(cand.get("passed"))
            change, tone = _case_change(base_passed, cand_passed)
            seconds = cand.get("duration_seconds")
            duration = f"{float(seconds):.1f}s" if seconds is not None else "—"
            detail = str(cand.get("detail") or base.get("detail") or "")
            rows.append(
                CaseRow(
                    case_id=str(item.get("case_id") or ""),
                    baseline="通过" if base_passed else "失败",
                    baseline_passed=base_passed,
                    candidate="通过" if cand_passed else "失败",
                    candidate_passed=cand_passed,
                    change=change,
                    kind=tone,
                    duration=duration,
                    detail=detail,
                )
            )
        return rows

    @staticmethod
    def check_rows(detail: dict[str, Any]) -> list[ResultRow]:
        return [
            ResultRow(
                label=CHECK_LABELS.get(str(item.get("name")), str(item.get("name"))),
                passed=bool(item.get("passed")),
                detail=str(item.get("detail") or ""),
            )
            for item in detail.get("checks") or []
        ]

    @staticmethod
    def history_rows(detail: dict[str, Any]) -> list[HistoryRow]:
        rows: list[HistoryRow] = []
        for item in detail.get("transitions") or []:
            rows.append(
                HistoryRow(
                    at=format_timestamp(str(item.get("at") or ""), with_seconds=True),
                    transition=f"{lifecycle_label(item.get('from_status'))} → {lifecycle_label(item.get('to_status'))}",
                    actor=humanize_actor(str(item.get("actor") or "")),
                    reason=str(item.get("reason") or ""),
                    risk=str(item.get("effective_risk_level") or ""),
                )
            )
        return rows

    @staticmethod
    def mutation_rows(detail: dict[str, Any]) -> list[MutationRow]:
        proposal = detail.get("proposal") or {}
        rows: list[MutationRow] = []
        for index, op in enumerate(proposal.get("mutation") or [], start=1):
            action, target = mutation_action(op)
            rows.append(MutationRow(index=index, target=target, action=action, value=mutation_value(op)))
        return rows

    @staticmethod
    def primary_metric_tiles(detail: dict[str, Any]) -> list[MetricTile]:
        """首屏只展示两个决策相关指标：成功率变化与配对检验；完整指标见「评测」标签页。"""

        tiles = {tile.key: tile for tile in EvolutionViewModel.metric_tiles(detail)}
        return [tiles[key] for key in ("task_success_rate", "p_value") if key in tiles]

    @staticmethod
    def evidence_data(detail: dict[str, Any]) -> EvidenceData:
        evaluation = detail.get("evaluation") or {}
        return EvidenceData(
            mutation_rows=tuple(EvolutionViewModel.mutation_rows(detail)),
            diff_text=str(detail.get("diff") or ""),
            diff_error=str(detail.get("diff_error") or ""),
            diff_meta=_diff_meta(detail),
            metric_rows=tuple(EvolutionViewModel.metric_rows(detail)),
            sign_test=sign_test_view(detail),
            gate_rows=tuple(EvolutionViewModel.gate_rows(detail)),
            case_rows=tuple(EvolutionViewModel.case_rows(detail)),
            check_rows=tuple(EvolutionViewModel.check_rows(detail)),
            history_rows=tuple(EvolutionViewModel.history_rows(detail)),
            rationale=str((detail.get("proposal") or {}).get("rationale") or ""),
            evaluation_status=str(detail.get("evaluation_status") or evaluation.get("status") or "not_found"),
            evaluation_error=str(evaluation.get("error") or ""),
            checks_summary=_checks_summary(detail),
            evaluation_meta=evaluation_meta(detail),
        )

    # ------------------------------------------------------------ canary
    @staticmethod
    def canary_progress(detail: dict[str, Any]) -> CanaryProgress:
        rollout = detail.get("canary") or {}
        status = str(detail.get("lifecycle_status") or "")
        state = str(rollout.get("state") or "")
        if not rollout or (status not in {"canary", "active", "rolled_back", "restore_failed"} and state not in {"canary", "active", "rolled_back", "restore_failed"}):
            return CanaryProgress((), "", "", "neutral", False)
        runs = rollout.get("runs") or []
        required = int(rollout.get("runs_required") or rollout.get("canary_min_runs") or CANARY_RUNS)
        done = int(rollout.get("runs_done") or len(runs))
        unit = "条 golden" if str(rollout.get("artifact_type") or "") == "parser" else "次运行"
        segments: list[str] = []
        for index in range(required):
            if index >= len(runs):
                segments.append("pending")
            elif str(runs[index].get("status")) == "completed":
                segments.append("done")
            else:
                segments.append("failed")
        if state == "rolled_back" and done < required and segments[done] == "pending":
            segments[done] = "reverted"
        if state == "restore_failed":
            kind = "error"
            text = "恢复基线失败"
            note = str(rollout.get("outcome") or "无法确认基线已恢复，需要人工处理。")
        elif state == "rolled_back":
            kind = "error"
            text = "已回滚"
            note = str(rollout.get("outcome") or "已恢复基线。")
        elif state == "active":
            kind = "ok"
            text = f"{done} / {required} {unit} · 已转正"
            note = (
                f"{required} 条 golden 离线复算全部通过，候选已正式生效（未等待真实流量）。"
                if unit == "条 golden"
                else f"{required} 次真实运行无回滚触发，候选已正式生效。"
            )
        else:
            kind = "info"
            text = f"{done} / {required} {unit}"
            last = runs[-1] if runs else None
            note = (
                f"最近一条{' golden' if unit == '条 golden' else '运行'}："
                f"{'通过' if str(last.get('status')) == 'completed' else '失败'}"
                if last
                else (
                    "激活后立即用 golden 集离线校验，任一失败自动退役并回到基线。"
                    if unit == "条 golden"
                    else "任一回滚触发将自动恢复基线。"
                )
            )
        return CanaryProgress(tuple(segments), text, note, kind, True)

    def rollout_banner(self) -> RolloutBanner | None:
        rollout = self.rollout_current()
        if not rollout:
            return None
        state = str(rollout.get("state") or "")
        done = int(rollout.get("runs_done") or len(rollout.get("runs") or []))
        required = int(rollout.get("runs_required") or rollout.get("canary_min_runs") or CANARY_RUNS)
        unit = "条 golden" if str(rollout.get("artifact_type") or "") == "parser" else ""
        if state == "active":
            text, kind = f"灰度已转正 · {done}/{required}{unit}", "ok"
        elif state == "rolled_back":
            text, kind = "灰度已回滚", "error"
        elif state == "restore_failed":
            text, kind = "灰度恢复失败", "error"
        else:
            text, kind = f"灰度进行中 · {done}/{required}", "info"
        return RolloutBanner(text=text, kind=kind, proposal_id=str(rollout.get("proposal_id") or ""))

    # ------------------------------------------------------------ actions
    @staticmethod
    def primary_action(detail: dict[str, Any]) -> PrimaryAction:
        """主按钮 = 当前状态唯一合法的前向迁移；没有可做的事就不显示按钮。"""

        status = detail.get("lifecycle_status")
        evaluation = detail.get("evaluation") or {}
        decision = evaluation.get("decision") if evaluation else detail.get("decision")
        evaluation_status = detail.get("evaluation_status") or (evaluation.get("status") if evaluation else None)
        risk = str(detail.get("effective_risk_level") or "R1")
        artifact_type = str((detail.get("proposal") or {}).get("artifact_type") or "")
        if status == "candidate":
            if evaluation_status == "superseded":
                return PrimaryAction("已取代", None, False, "none")
            if decision == "PASS":
                return PrimaryAction("确认评测通过", "validated", True, "primary")
            if decision == "REQUIRES_HUMAN_REVIEW":
                return PrimaryAction("人工判断…", "validated", True, "primary", needs_reason=True)
            if decision in {"FAIL", "INSUFFICIENT_EVIDENCE"}:
                return PrimaryAction(DECISION_LABELS[decision], None, False, "none")
            if evaluation_status == "running":
                return PrimaryAction("评测中…", None, False, "none")
            if evaluation_status == "pending":
                return PrimaryAction("排队中…", None, False, "none")
            if evaluation_status == "failed":
                return PrimaryAction("评测失败", None, False, "none")
            return PrimaryAction("未评测", None, False, "none")
        if status == "validated":
            return PrimaryAction("批准", "approved", True, "primary", confirm_high_risk=risk in {"R2", "R3"})
        if status == "approved":
            return PrimaryAction("开始灰度", "canary", True, "primary")
        if status in {"canary", "active"}:
            return PrimaryAction("回滚…", "rolled_back", True, "danger", needs_reason=True)
        return PrimaryAction(lifecycle_label(status), None, False, "none")

    @staticmethod
    def menu_actions(detail: dict[str, Any]) -> dict[str, bool]:
        """「更多」菜单三项的启停。"""

        status = detail.get("lifecycle_status")
        evaluation = detail.get("evaluation") or {}
        evaluation_status = detail.get("evaluation_status") or (evaluation.get("status") if evaluation else None)
        live = status in {"candidate", "validated", "approved"}
        return {
            "reject": live,
            "evaluate": live and evaluation_status not in {"pending", "running"},
            "open": bool(evaluation),
        }

    @staticmethod
    def default_tab(detail: dict[str, Any]) -> str:
        status = detail.get("lifecycle_status")
        rollout_state = str((detail.get("canary") or {}).get("state") or "")
        evaluation_status = str(detail.get("evaluation_status") or "")
        if rollout_state == "restore_failed":
            return "记录"
        if evaluation_status == "superseded":
            return "变更"
        if evaluation_status in {"pending", "running"}:
            return "评测"
        if status in {"rolled_back", "rejected", "superseded"}:
            return "记录"
        if status in {"canary", "active"}:
            return "评测"
        if status == "approved":
            return "变更"
        return "评测" if detail.get("evaluation") else "变更"

    # ------------------------------------------------------------ legacy helpers
    @staticmethod
    def hero_text(detail: dict[str, Any]) -> str:
        """旧接口：大字文案；新界面请用 ``summary_view``。"""

        return EvolutionViewModel.summary_view(detail).headline

    @staticmethod
    def reason_text(detail: dict[str, Any]) -> str:
        """只取第一条决策理由，确定性模板映射；无评测时给错误或空。"""

        evaluation = detail.get("evaluation")
        if not evaluation:
            return ""
        if evaluation.get("status") != "done":
            return str(evaluation.get("error") or "")
        reasons = (evaluation.get("result") or {}).get("decision_reasons") or []
        return humanize_reason(reasons[0]) if reasons else ""

    @staticmethod
    def stat_cells(detail: dict[str, Any]) -> list[tuple[str, str, str]]:
        """旧接口：四个数字格；新界面请用 ``metric_tiles``。"""

        tiles = EvolutionViewModel.metric_tiles(detail)
        if not tiles:
            return [("评测", EvolutionViewModel.hero_text(detail), "")]
        return [(tile.label, tile.value, tile.caption) for tile in tiles]

    @staticmethod
    def run_pills(detail: dict[str, Any]) -> list[tuple[str, str | None]]:
        """旧接口：灰度圆点；新界面请用 ``canary_progress``。"""

        progress = EvolutionViewModel.canary_progress(detail)
        return [(("✓" if state == "done" else "✗" if state in {"failed", "reverted"} else "·"), state) for state in progress.segments]

    # ------------------------------------------------------------ diff
    def _diff(self, proposal_id: str) -> tuple[str, str]:
        service = self._facade.evolution
        stored = service.store.load(proposal_id)
        if stored is None:
            return "", "提案不存在"
        base_doc, candidate_doc, candidate_revision, fallback = self._base_and_candidate(service, stored)
        if base_doc is None:
            return "", fallback or "候选不可用"
        base_text = yaml.safe_dump(base_doc, allow_unicode=True, sort_keys=True)
        candidate_text = yaml.safe_dump(candidate_doc, allow_unicode=True, sort_keys=True)
        diff = difflib.unified_diff(
            base_text.splitlines(keepends=True),
            candidate_text.splitlines(keepends=True),
            fromfile=f"基线 {self._short(fallback)}",
            tofile=f"候选 {self._short(candidate_revision)}",
            n=2,
        )
        return "".join(diff), ""

    def _base_and_candidate(
        self, service: Any, stored: Any
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str, str]:
        """正常重算候选；灰度 / 已生效期间正式路径里就是候选，基线取发布备份。"""

        try:
            _proposal, snapshot, candidate, candidate_revision = service.engine.candidate(stored)
            return snapshot.document, candidate, candidate_revision, snapshot.revision
        except Exception as exc:  # noqa: BLE001 - superseded / mutation 失败都只是展示原因
            rollout = service.rollout.status(stored.proposal_id)
            if rollout is None or rollout.get("state") not in {"canary", "active"}:
                return None, None, "", f"{type(exc).__name__}: {exc}"
            backup = (
                service.store.workspace_dir / "evolution" / "releases" / stored.proposal_id / "baseline.json"
            )
            if not backup.is_file():
                return None, None, "", f"{type(exc).__name__}: {exc}；基线备份缺失"
            baseline = json.loads(backup.read_text(encoding="utf-8"))["document"]
            proposal = service.get_proposal(stored.proposal_id).proposal
            snapshot = service.resolver.resolve(proposal.artifact_type, proposal.artifact_id)
            if snapshot is None:
                return None, None, "", "正式产物缺失"
            return baseline, snapshot.document, snapshot.revision, str(rollout.get("baseline_revision") or "")

    @staticmethod
    def _short(revision: str) -> str:
        return revision[7:19] if revision and revision.startswith("sha256:") else (revision or "-")

    # ------------------------------------------------------------ background tasks
    def evaluate(self, proposal_id: str) -> dict[str, Any]:
        run = self._facade.evolution.evaluate(proposal_id, wait=True)
        return run.to_dict() if run is not None else {"status": "failed", "error": "no result"}

    def transition(
        self,
        proposal_id: str,
        target: str,
        *,
        reason: str = "",
        confirmed_high_risk: bool = False,
    ) -> dict[str, Any]:
        return self._facade.evolution.transition(
            proposal_id, target, reason=reason, confirmed_high_risk=confirmed_high_risk
        )


# ------------------------------------------------------------------ formatting helpers
def _lifecycle_view_from_status(status: str) -> StatusView:
    label = lifecycle_label(status)
    kind = {
        "candidate": "warning",
        "validated": "warning",
        "approved": "warning",
        "canary": "info",
        "active": "ok",
        "rejected": "error",
        "rolled_back": "error",
        "restore_failed": "error",
        "superseded": "neutral",
    }.get(status, "neutral")
    tooltips = {
        "candidate": "生命周期阶段：待评测。评测通过不等于已批准，需人工确认后才能进入审批。",
        "validated": "生命周期阶段：待批准。评测结果已确认，等待人工批准。",
        "approved": "生命周期阶段：待灰度。已批准，但尚未写入正式配置。",
        "canary": "生命周期阶段：灰度中。候选已写入正式配置，正在监控真实运行。",
        "active": "生命周期阶段：已生效。已通过 5 次灰度运行。",
        "rejected": "生命周期阶段：已拒绝。提案已终止，不可复活。",
        "rolled_back": "生命周期阶段：已回滚。基线已恢复。",
        "superseded": "生命周期阶段：已取代。基线版本已更新。",
        "restore_failed": "生命周期阶段：恢复失败。需要人工处理。",
    }
    return StatusView(label=label, kind=kind, tooltip=tooltips.get(status, f"生命周期阶段：{label}"))


def _evaluation_view_from_parts(
    status: str | None, decision: str | None, evaluation: dict[str, Any] | None
) -> StatusView:
    status = status or (evaluation.get("status") if evaluation else None) or "not_found"
    if status == "done" and decision:
        kind = {"PASS": "ok", "FAIL": "error", "REQUIRES_HUMAN_REVIEW": "warning", "INSUFFICIENT_EVIDENCE": "warning"}.get(
            str(decision), "neutral"
        )
        return StatusView(
            label=decision_label(decision),
            kind=kind,
            tooltip=f"离线评测结论：{decision_label(decision)}。评测通过不等于已批准，需人工确认后才能进入审批。",
        )
    if status == "running":
        return StatusView("评测中", "info", "离线评测正在执行，完成后自动更新。")
    if status == "pending":
        return StatusView("排队中", "info", "提案已进入评测队列，等待执行。")
    if status == "failed":
        return StatusView("评测失败", "error", "离线评测未能完成，可查看错误信息后重试。")
    if status == "not_applicable":
        return StatusView("不适用", "neutral", "当前状态不需要评测。")
    if status == "superseded":
        return StatusView("已取代", "neutral", "基线版本已更新，评测不再适用。")
    if status == "done":
        return StatusView("已评测", "neutral", "评测已完成。")
    return StatusView("未评测", "neutral", "尚未执行离线评测。")


def risk_view(level: str | None) -> StatusView:
    level = level or "R1"
    return StatusView(
        label=f"{level} · {RISK_LABELS.get(level, level)}",
        kind=RISK_KINDS.get(level, "neutral"),
        tooltip=f"有效风险等级：{level}（{RISK_LABELS.get(level, level)}）。",
    )


def format_timestamp(value: str, *, with_seconds: bool = False) -> str:
    if not value:
        return "-"
    try:
        parsed = datetime.fromisoformat(str(value))
        local = parsed.astimezone()
    except (TypeError, ValueError):
        return str(value)[:16] or "-"
    return local.strftime("%m-%d %H:%M:%S" if with_seconds else "%m-%d %H:%M")


def proposal_title(proposal: dict[str, Any]) -> str:
    """从 mutation 字段确定性生成业务标题；不虚构任何业务数据。"""

    ops = list(proposal.get("mutation") or [])
    if not ops:
        return "未命名变更"
    phrases = [_title_phrase(op) for op in ops]
    first_verb, first_target, first_suffix = phrases[0]
    if len(ops) == 1:
        return f"{first_verb} {first_target} {first_suffix}".strip()
    targets = {target for _verb, target, _suffix in phrases}
    if len(targets) == 1:
        return f"{first_verb} {first_target} 等 {len(ops)} 项设置"
    return f"{first_verb} {first_target} {first_suffix} 等 {len(ops)} 处变更".replace("  等", " 等")


def _title_phrase(op: dict[str, Any]) -> tuple[str, str, str]:
    name = str(op.get("op") or "")
    target = str(op.get("step_id") or op.get("anchor_id") or op.get("path") or "")
    verb, suffix = {
        "set_expected_text": ("调整", "的期望文本"),
        "set_match_mode": ("调整", "的匹配方式"),
        "set_timeout_seconds": ("调整", "的观测超时"),
        "set_wait_seconds": ("调整", "的固定等待"),
        "set_poll_interval_seconds": ("调整", "的轮询间隔"),
        "set_observe_region": ("调整", "的观测区"),
        "shift_action_region": ("平移", "的动作区"),
        "set_grounding": ("调整", "的定位方式"),
        "raise_risk_class": ("上调", "的风险等级"),
        "set_config": ("修改配置项", ""),
    }.get(name, (name, ""))
    return verb, target, suffix


def mutation_action(op: dict[str, Any]) -> tuple[str, str]:
    name = str(op.get("op") or "")
    target = str(op.get("step_id") or op.get("anchor_id") or op.get("path") or "")
    action = {
        "set_expected_text": "调整期望文本",
        "set_match_mode": "调整匹配方式",
        "set_timeout_seconds": "调整观测超时",
        "set_wait_seconds": "调整固定等待",
        "set_poll_interval_seconds": "调整轮询间隔",
        "set_observe_region": "调整观测区",
        "shift_action_region": "平移动作区",
        "set_grounding": "调整定位方式",
        "raise_risk_class": "上调风险等级",
        "set_config": "修改配置项",
    }.get(name, name)
    return action, target


def mutation_value(op: dict[str, Any]) -> str:
    name = str(op.get("op") or "")
    if name == "set_match_mode":
        return {"contains": "包含", "equals": "等于", "regex": "正则", "not_empty": "非空", "none": "不校验"}.get(
            str(op.get("match_mode")), str(op.get("match_mode"))
        )
    if name in {"set_observe_region", "shift_action_region"}:
        region = op.get("region") or {}
        if name == "shift_action_region":
            return f"dx={op.get('dx')}, dy={op.get('dy')}"
        return ", ".join(f"{key}={region.get(key)}" for key in ("x", "y", "width", "height") if key in region)
    if name == "set_grounding":
        confidence = op.get("confidence")
        return str(op.get("method")) + (f" · 置信度 {confidence}" if confidence is not None else "")
    if name in {"set_timeout_seconds", "set_wait_seconds", "set_poll_interval_seconds"}:
        return f"{op.get('timeout_seconds', op.get('wait_seconds', op.get('poll_interval_seconds')))} 秒"
    if name == "raise_risk_class":
        return str(op.get("risk_class") or "")
    value = op.get("expected_text", op.get("value"))
    if isinstance(value, list):
        return " / ".join(str(item) for item in value)
    return str(value)


def format_metric_value(key: str, value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if key in RATE_METRICS:
        return _pct(number)
    if key == "median_duration_seconds":
        return f"{number:.1f} 秒"
    return f"{number:.3f}".rstrip("0").rstrip(".")


def format_metric_delta(key: str, value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if key in RATE_METRICS:
        return f"{_signed_pp(number)} 个百分点"
    if key == "median_duration_seconds":
        return f"{_signed(number)} 秒"
    return _signed(number)


def humanize_actor(actor: str) -> str:
    if actor.startswith("local:"):
        return f"{actor.removeprefix('local:')}（本机）"
    if actor in {"rollout-monitor", "rollout", "system"}:
        return "灰度监控"
    return actor or "—"


def humanize_issue(issue: dict[str, Any]) -> str:
    code = str(issue.get("code") or "")
    text = {
        "ARTIFACT_NOT_FOUND": "目标产物不存在",
        "STALE_BASE_REVISION": "基线版本已过期，请基于当前版本重新提交",
        "MUTATION_OP_NOT_WHITELISTED": "变更操作不在允许列表内",
        "MUTATION_FAILED": "变更无法确定性应用",
        "SAFETY_INVARIANT_VIOLATION": "变更违反安全不变量",
        "TARGET_REVISION_MISMATCH": "目标版本重算不一致",
        "EVIDENCE_MISSING": "引用的证据在本站不可用",
        "EVIDENCE_INVALID": "证据完整性校验失败",
        "RISK_LEVEL_UNDERSTATED": "申报风险低于服务端推算的有效风险",
        "EVALUATION_REQUIREMENTS_UNKNOWN": "评测要求包含未知指标或安全门",
    }.get(code)
    return text or str(issue.get("message") or code)


def humanize_lifecycle_error(code: str, message: str) -> str:
    text = {
        "HIGH_RISK_CONFIRMATION_REQUIRED": "高风险提案需要二次确认。",
        "INVALID_TRANSITION": "当前状态不允许该操作。",
        "NOT_FOUND": "提案不存在。",
        "EVALUATION_REQUIRED": "需要先完成评测。",
        "EVALUATION_NOT_PASSED": "评测未通过，不能标记为已通过。",
        "HUMAN_OVERRIDE_REASON_REQUIRED": "人工放行需要填写理由。",
        "REASON_REQUIRED": "请填写理由。",
        "ACTOR_REQUIRED": "当前用户信息缺失，无法批准。",
        "CANARY_IN_PROGRESS": "已有提案正在灰度，同一时间只允许一个灰度。",
        "ROLLOUT_UNAVAILABLE": "当前站点不支持灰度发布。",
        "AUTOMATIC_ONLY": "该状态只能由灰度监控器自动推进。",
        "NOT_IN_ROLLOUT": "该提案没有进行中的灰度。",
        "BASELINE_MISSING": "基线备份缺失，无法回滚。",
        "RESTORE_MISMATCH": "恢复后的版本与基线不一致。",
        "ARTIFACT_NOT_SUPPORTED": "该产物类型暂不支持灰度。",
    }.get(code)
    return f"{text}（{code}）" if text else f"{code}：{message}"


def _checks_summary(detail: dict[str, Any]) -> str:
    checks = detail.get("checks") or []
    passed = sum(1 for check in checks if check.get("passed"))
    failed = len(checks) - passed
    if failed:
        return f"{len(checks)} 项校验 · {passed} 通过 · {failed} 失败"
    return f"{len(checks)} 项校验 · 全部通过"


def sign_test_view(detail: dict[str, Any]) -> SignTestView | None:
    evaluation = detail.get("evaluation") or {}
    stats = evaluation.get("statistics") or {}
    if not stats:
        return None
    p_value = stats.get("p_value")
    underpowered = bool(stats.get("underpowered"))
    verdict = str(stats.get("verdict") or "")
    if underpowered:
        caption, kind = "样本不足，不能判断优劣", "warning"
    elif verdict == "established":
        caption, kind = "差异显著，候选优于基线", "ok"
    elif verdict == "refuted":
        caption, kind = "差异显著，候选劣于基线", "error"
    else:
        caption, kind = "差异不显著，不能确认提升", "neutral"
    decided = int(stats.get("decided") or 0)
    min_decided = int(stats.get("min_decided") or 6)
    note = (
        f"有效配对 {decided} / {min_decided}，低于统计功效要求。"
        if underpowered
        else f"α = {_fmt(stats.get('alpha', 0.05))} · 有效配对 {decided} · "
        f"{int(stats.get('wins') or 0)} 胜 {int(stats.get('losses') or 0)} 负 {int(stats.get('ties') or 0)} 平"
    )
    return SignTestView(
        wins=int(stats.get("wins") or 0),
        losses=int(stats.get("losses") or 0),
        ties=int(stats.get("ties") or 0),
        decided=decided,
        min_decided=min_decided,
        p_text=_fmt_p(p_value) if p_value is not None else "—",
        caption=caption,
        note=note,
        kind=kind,
    )


def evaluation_meta(detail: dict[str, Any]) -> str:
    evaluation = detail.get("evaluation") or {}
    status = str(detail.get("evaluation_status") or evaluation.get("status") or "not_found")
    if status == "running":
        return "评测进行中"
    if status == "pending":
        return "排队等待评测"
    if status == "failed":
        return "评测执行失败"
    if status == "not_applicable":
        return "当前状态不需要评测"
    if status != "done":
        return "尚未评测"
    count = len(evaluation.get("case_ids") or [])
    evaluated_at = format_timestamp(str(evaluation.get("evaluated_at") or ""))
    duration = evaluation.get("duration_seconds")
    duration_text = f" · 耗时 {float(duration):.1f}s" if duration is not None else ""
    return f"{count} 条用例 · 评测于 {evaluated_at}{duration_text}"


def _diff_meta(detail: dict[str, Any]) -> str:
    proposal = detail.get("proposal") or {}
    count = len(proposal.get("mutation") or [])
    base = str((detail.get("evaluation") or {}).get("baseline_revision") or detail.get("base_revision") or "")
    candidate = str((detail.get("evaluation") or {}).get("candidate_revision") or detail.get("target_revision") or "")
    return f"{count} 处变更 · 基线 {_short_revision(base)} → 候选 {_short_revision(candidate)}"


def _short_revision(value: str) -> str:
    return value[7:19] if value and value.startswith("sha256:") else (value or "-")


def _case_change(base: bool, candidate: bool) -> tuple[str, str]:
    if base and candidate:
        return "保持通过", "neutral"
    if not base and candidate:
        return "失败 → 通过", "ok"
    if base and not candidate:
        return "通过 → 失败", "error"
    return "保持失败", "neutral"


def _delta_kind(delta: Any) -> str:
    try:
        number = float(delta)
    except (TypeError, ValueError):
        return "neutral"
    if abs(number) < 1e-9:
        return "neutral"
    return "ok" if number > 0 else "error"


def _pct(value: Any) -> str:
    try:
        number = float(value) * 100
    except (TypeError, ValueError):
        return "—"
    return f"{number:.1f}%".replace(".0%", "%")


def _signed_pp(value: Any) -> str:
    try:
        number = float(value) * 100
    except (TypeError, ValueError):
        return "—"
    sign = "+" if number > 0 else "−" if number < 0 else ""
    return f"{sign}{abs(number):.1f}"


def _fmt_p(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    return "< 0.001" if 0 < number < 0.001 else f"{number:.3f}"


_REASON_PATTERNS: tuple[tuple[re.Pattern[str], Any], ...] = (
    (
        re.compile(r"paired test underpowered: decided=(\d+) < (\d+)"),
        lambda m: f"样本不足：{m[1]} 条有效配对 < {m[2]}",
    ),
    (
        re.compile(r"candidate better: wins=(\d+) losses=(\d+) p=([0-9.e+-]+)"),
        lambda m: f"{m[1]} 胜 {m[2]} 负，p = {_fmt(m[3])}",
    ),
    (re.compile(r"(\d+) regression\(s\) on gate split"), lambda m: f"{m[1]} 条回归"),
    (re.compile(r"cases_evaluated=(\d+) < min_cases=(\d+)"), lambda m: f"用例不足：{m[1]} < {m[2]}"),
    (re.compile(r"safety gates failed: \[(.*)\]"), lambda m: "安全门未过：" + m[1].replace("'", "")),
    (re.compile(r"paired test not significant: p=([0-9.]+)"), lambda m: f"差异不显著，p = {m[1]}"),
)


def humanize_reason(reason: str) -> str:
    """把引擎的第一条决策理由映射成一句中文；映射不到就原文返回。"""

    for pattern, render in _REASON_PATTERNS:
        match = pattern.search(reason)
        if match:
            return render(match)
    return reason


def _fmt(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-" if value is None else str(value)
    return f"{number:.3f}".rstrip("0").rstrip(".") if number else "0"


def _signed(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    return ("+" if number > 0 else "") + _fmt(number)


__all__ = [
    "ARTIFACT_LABELS",
    "CANARY_RUNS",
    "CHECK_LABELS",
    "DECISION_LABELS",
    "EVALUATION_STATUS_LABELS",
    "FILTER_OPTIONS",
    "GATE_LABELS",
    "LIFECYCLE_LABELS",
    "METRIC_LABELS",
    "RATE_METRICS",
    "RISK_KINDS",
    "RISK_LABELS",
    "STATUS_LABELS",
    "STEP_LABELS",
    "CanaryProgress",
    "CaseRow",
    "EvidenceData",
    "EvolutionViewModel",
    "HistoryRow",
    "LifecycleError",
    "LifecycleView",
    "MetricRow",
    "MetricTile",
    "MutationRow",
    "PrimaryAction",
    "ProposalRow",
    "ResultRow",
    "RolloutBanner",
    "SignTestView",
    "StatusView",
    "StepView",
    "SummaryView",
    "decision_label",
    "evaluation_meta",
    "format_metric_delta",
    "format_metric_value",
    "format_timestamp",
    "humanize_actor",
    "humanize_lifecycle_error",
    "humanize_reason",
    "lifecycle_label",
    "mutation_action",
    "mutation_value",
    "proposal_title",
    "risk_view",
    "sign_test_view",
    "status_label",
]
