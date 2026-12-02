"""进化页视图模型：只读投影 + 后台任务，事实全部来自 ``facade.evolution``。

界面内没有任何 RSI 智能：不生成候选、不推理；只展示 intake 结论、离线评测、生命周期审计与灰度进度，
并把人的决定（批准 / 拒绝 / 灰度 / 回滚）交给 Edge Evolution Runtime。
"""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any

import yaml
from PyQt6.QtCore import pyqtSignal

from smartaccess.desktop.viewmodels.base import EventRelay, ViewModel
from smartaccess.runtime.evolution.lifecycle import LifecycleError

STATUS_LABELS: dict[str, str] = {
    "candidate": "待评测",
    "rejected": "已拒绝",
    "validated": "评测通过",
    "approved": "已批准",
    "canary": "灰度试用中",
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


def status_label(status: str | None) -> str:
    return STATUS_LABELS.get(status or "", status or "-")


def decision_label(decision: str | None) -> str:
    return DECISION_LABELS.get(decision or "", decision or "-")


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
        """提案列表（主线程调用，只读文件）。"""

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
        """一条提案的完整投影：校验、评测、diff、生命周期、灰度。"""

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

    def _diff(self, proposal_id: str) -> tuple[str, str]:
        """基线 → 候选 的 unified diff；候选无法重算时返回原因（例如基线已变化）。"""

        service = self._facade.evolution
        stored = service.store.load(proposal_id)
        if stored is None:
            return "", "提案不存在"
        snapshot, candidate, candidate_revision, fallback = self._base_and_candidate(service, stored)
        if snapshot is None:
            return "", fallback or "候选不可用"
        base_text = yaml.safe_dump(snapshot, allow_unicode=True, sort_keys=True)
        candidate_text = yaml.safe_dump(candidate, allow_unicode=True, sort_keys=True)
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
        """返回 (基线文档, 候选文档, 候选 revision, 基线短指纹或错误)。

        正常情况重算候选；灰度 / 已生效期间正式路径里就是候选，此时基线取发布备份。
        """

        try:
            _proposal, snapshot, candidate, candidate_revision = service.engine.candidate(stored)
            return snapshot.document, candidate, candidate_revision, snapshot.revision
        except Exception as exc:  # noqa: BLE001 - superseded / mutation 失败都只是展示原因
            rollout = service.rollout.status(stored.proposal_id)
            if rollout is None or rollout.get("state") not in {"canary", "active"}:
                return None, None, "", f"{type(exc).__name__}: {exc}"
            backup = (
                service.store.workspace_dir
                / "evolution"
                / "releases"
                / stored.proposal_id
                / "baseline.json"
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
        """同步评测（在后台线程调用）。"""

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
        """执行生命周期迁移（在后台线程调用）；拒绝时抛 ``LifecycleError``。"""

        return self._facade.evolution.transition(
            proposal_id,
            target,
            reason=reason,
            confirmed_high_risk=confirmed_high_risk,
        )

    def can_transition(self, proposal_id: str, target: str) -> bool:
        """只做迁移表判断，用于按钮启停；真正的前置条件由运行时校验。"""

        from smartaccess.shared.contracts.evolution import can_transition

        status = self._facade.evolution.lifecycle.status(proposal_id)
        return status is not None and can_transition(status, target)


__all__ = [
    "ARTIFACT_LABELS",
    "DECISION_LABELS",
    "EvolutionViewModel",
    "LifecycleError",
    "STATUS_LABELS",
    "decision_label",
    "status_label",
]
