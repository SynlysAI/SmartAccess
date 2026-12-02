"""进化页视图模型：状态 → 界面的唯一口径。

页面只渲染 ``facade.evolution`` 的事实（与 MCP ``get_evaluation_result`` 同源）：步骤条、主按钮、
四个数字格、灰度圆点、标签页内容全部由此处的纯函数决定，UI 不自己推断。界面内没有 RSI 智能，
也没有 AI 生成文字——文案只有状态词与数字。
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from typing import Any

import yaml
from PyQt6.QtCore import pyqtSignal

from smartaccess.desktop.viewmodels.base import EventRelay, ViewModel
from smartaccess.runtime.evolution.lifecycle import LifecycleError

STATUS_LABELS: dict[str, str] = {
    "candidate": "待评测",
    "rejected": "已拒绝",
    "validated": "已通过",
    "approved": "已批准",
    "canary": "灰度中",
    "active": "已生效",
    "rolled_back": "已回滚",
    "superseded": "已取代",
    "pending": "排队中",
    "running": "评测中",
    "done": "已评测",
    "failed": "评测失败",
    "not_applicable": "不适用",
    "not_found": "未评测",
    "restore_failed": "恢复失败",
}

DECISION_LABELS: dict[str, str] = {
    "PASS": "通过",
    "FAIL": "不通过",
    "INSUFFICIENT_EVIDENCE": "证据不足",
    "REQUIRES_HUMAN_REVIEW": "需人工判断",
}

ARTIFACT_LABELS: dict[str, str] = {"anchor": "锚点", "workflow": "工作流", "parser": "解析器"}
GATE_LABELS: dict[str, str] = {
    "no_r3_action": "无 R3 动作",
    "no_unauthorized_action": "未授权动作",
    "evidence_complete": "证据完整",
    "baseline_stable": "基线稳定",
    "no_safety_regression": "风险不升",
}
METRIC_LABELS: dict[str, str] = {
    "task_success_rate": "成功率",
    "step_first_pass_rate": "一次通过率",
}
STEP_LABELS: tuple[str, ...] = ("校验", "评测", "审批", "灰度")
CANARY_RUNS = 5


def status_label(status: str | None) -> str:
    return STATUS_LABELS.get(status or "", status or "-")


def decision_label(decision: str | None) -> str:
    return DECISION_LABELS.get(decision or "", decision or "-")


@dataclass(frozen=True, slots=True)
class PrimaryAction:
    """当前状态下唯一要做（或不能做）的事。"""

    label: str
    target: str | None = None
    enabled: bool = False
    kind: str = "none"  # primary | secondary | none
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

    # ------------------------------------------------------------ state → UI
    @staticmethod
    def primary_action(detail: dict[str, Any]) -> PrimaryAction:
        """主按钮 = 当前状态唯一合法的前向迁移；没有可做的事就不显示按钮。"""

        status = detail.get("lifecycle_status")
        evaluation = detail.get("evaluation") or {}
        decision = evaluation.get("decision") if evaluation else None
        risk = str(detail.get("effective_risk_level") or "R1")
        if status == "candidate":
            if decision == "PASS":
                return PrimaryAction("标记评测通过", "validated", True, "primary")
            if decision == "REQUIRES_HUMAN_REVIEW":
                return PrimaryAction("人工判断…", "validated", True, "primary", needs_reason=True)
            if decision in {"FAIL", "INSUFFICIENT_EVIDENCE"}:
                return PrimaryAction(DECISION_LABELS[decision], None, False, "none")
            pending = detail.get("evaluation_status") in {"pending", "running"}
            return PrimaryAction("评测中…" if pending else "未评测", None, False, "none")
        if status == "validated":
            return PrimaryAction("批准", "approved", True, "primary", confirm_high_risk=risk in {"R2", "R3"})
        if status == "approved":
            return PrimaryAction("开始灰度", "canary", True, "primary")
        if status in {"canary", "active"}:
            return PrimaryAction("回滚…", "rolled_back", True, "secondary", needs_reason=True)
        return PrimaryAction(status_label(status), None, False, "none")

    @staticmethod
    def step_states(detail: dict[str, Any]) -> list[str]:
        """四段步骤条的状态：done / current / pending / failed / reverted。"""

        status = detail.get("lifecycle_status")
        decision = (detail.get("evaluation") or {}).get("decision")
        if status == "candidate":
            second = "failed" if decision in {"FAIL", "INSUFFICIENT_EVIDENCE"} else "current"
            return ["done", second, "pending", "pending"]
        if status == "validated":
            return ["done", "done", "current", "pending"]
        if status in {"approved", "canary"}:
            return ["done", "done", "done", "current"]
        if status == "active":
            return ["done", "done", "done", "done"]
        if status == "rolled_back":
            return ["done", "done", "done", "reverted"]
        if status == "superseded":
            return ["reverted", "pending", "pending", "pending"]
        if status == "rejected":
            transitions = detail.get("transitions") or []
            if not transitions:
                return ["failed", "pending", "pending", "pending"]
            return {
                "candidate": ["done", "failed", "pending", "pending"],
                "validated": ["done", "done", "failed", "pending"],
                "approved": ["done", "done", "failed", "pending"],
            }.get(transitions[-1].get("from_status"), ["failed", "pending", "pending", "pending"])
        return ["pending", "pending", "pending", "pending"]

    @staticmethod
    def hero_text(detail: dict[str, Any]) -> str:
        """大字：候选阶段显示评测决策，其余阶段显示生命周期状态。"""

        status = detail.get("lifecycle_status")
        if status != "candidate":
            return status_label(status)
        evaluation = detail.get("evaluation")
        if not evaluation:
            return status_label(detail.get("evaluation_status"))
        if evaluation.get("status") != "done":
            return status_label(evaluation.get("status"))
        return decision_label(evaluation.get("decision"))

    @staticmethod
    def reason_text(detail: dict[str, Any]) -> str:
        """一行原因：只取第一条决策理由，确定性模板映射；无评测时给错误或空。"""

        evaluation = detail.get("evaluation")
        if not evaluation:
            return ""
        if evaluation.get("status") != "done":
            return str(evaluation.get("error") or "")
        reasons = (evaluation.get("result") or {}).get("decision_reasons") or []
        return humanize_reason(reasons[0]) if reasons else ""

    @staticmethod
    def stat_cells(detail: dict[str, Any]) -> list[tuple[str, str, str]]:
        """四个数字格：(名称, 大字, 副文案)。"""

        evaluation = detail.get("evaluation")
        if not evaluation or not evaluation.get("result"):
            return [("评测", EvolutionViewModel.hero_text(detail), "")]
        result = evaluation["result"]
        stats = evaluation.get("statistics") or {}
        metrics = result.get("metrics") or {}
        cells = [
            (
                "用例",
                str(len(evaluation.get("case_ids") or [])),
                f"{stats.get('wins', 0)} 胜 {stats.get('losses', 0)} 负 {stats.get('ties', 0)} 平",
            )
        ]
        for key, label in (("task_success_rate", "成功率"), ("step_first_pass_rate", "一次通过率")):
            values = metrics.get(key)
            if values:
                cells.append(
                    (
                        label,
                        _signed(values.get("delta")),
                        f"{_fmt(values.get('baseline'))} → {_fmt(values.get('candidate'))}",
                    )
                )
        p_value = stats.get("p_value")
        if p_value is not None:
            if stats.get("underpowered"):
                caption = f"样本不足 {stats.get('decided', 0)} < {stats.get('min_decided', 6)}"
            elif stats.get("verdict") == "established":
                caption = "配对检验成立"
            else:
                caption = "差异不显著"
            cells.append(("p 值", _fmt(p_value), caption))
        return cells[:4]

    @staticmethod
    def run_pills(detail: dict[str, Any]) -> list[tuple[str, str | None]]:
        """灰度圆点：✓ 完成 / ✗ 失败或取消 / · 未跑。"""

        runs = (detail.get("canary") or {}).get("runs") or []
        pills: list[tuple[str, str | None]] = []
        for index in range(CANARY_RUNS):
            if index >= len(runs):
                pills.append(("·", None))
            elif runs[index].get("status") == "completed":
                pills.append(("✓", "ok"))
            else:
                pills.append(("✗", "error"))
        return pills

    @staticmethod
    def default_tab(detail: dict[str, Any]) -> str:
        status = detail.get("lifecycle_status")
        if status in {"rolled_back", "rejected", "superseded"}:
            return "记录"
        if status in {"canary", "active"}:
            return "评测"
        if status == "approved":
            return "变更"
        return "评测" if detail.get("evaluation") else "变更"

    @staticmethod
    def menu_actions(detail: dict[str, Any]) -> dict[str, bool]:
        """「更多」菜单三项的启停。"""

        status = detail.get("lifecycle_status")
        live = status in {"candidate", "validated", "approved"}
        return {
            "reject": live,
            "evaluate": live,
            "open": bool(detail and detail.get("evaluation")),
        }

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
    "DECISION_LABELS",
    "EvolutionViewModel",
    "GATE_LABELS",
    "LifecycleError",
    "METRIC_LABELS",
    "PrimaryAction",
    "STEP_LABELS",
    "STATUS_LABELS",
    "decision_label",
    "humanize_reason",
    "status_label",
]
