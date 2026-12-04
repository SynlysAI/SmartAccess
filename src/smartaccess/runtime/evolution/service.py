"""EvolutionService：Facade 持有的 Edge Evolution Runtime 组合根。

桌面「进化」页、CLI 与 MCP 工具面共用同一个实例：同一份 ProposalStore、同一个 intake、
同一个评测引擎与队列。生命周期（M3-6）与灰度（M3-7）随后挂在这里。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from smartaccess.shared.contracts.evolution import ImprovementProposal

from .evaluation.engine import (
    CaseEvaluator,
    EvaluationEngine,
    EvaluationRun,
    ProposalNotFound,
)
from .evaluation.queue import EvaluationQueue
from .lifecycle import LifecycleManager
from .proposals import (
    EvidenceVerifier,
    IntakeResult,
    ProposalIntake,
    WorkspaceArtifactResolver,
)
from .rollout import RolloutManager
from .store import ProposalStore, StoredProposal

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProposalView:
    """提案列表 / 详情的只读投影：intake 结论 + 评测状态。"""

    stored: StoredProposal
    lifecycle_status: str
    evaluation_status: str
    decision: str | None
    target_revision: str | None
    effective_risk_level: str

    @property
    def proposal_id(self) -> str:
        return self.stored.proposal_id

    @property
    def proposal(self) -> ImprovementProposal:
        return ImprovementProposal.model_validate(self.stored.proposal["proposal"])

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.stored.validation,
            "lifecycle_status": self.lifecycle_status,
            "evaluation_status": self.evaluation_status,
            "decision": self.decision,
        }


def default_evaluators(facade: Any) -> dict[str, CaseEvaluator]:
    """按 artifact 类型装配评测器：工作流（M3-5）、锚点与 parser（M3-8）。"""

    evaluators: dict[str, CaseEvaluator] = {}
    try:
        from .evaluation.workflow_case import WorkflowCaseEvaluator

        evaluators["workflow"] = WorkflowCaseEvaluator()
    except Exception:  # noqa: BLE001 - 评测器缺失不应拖垮服务
        logger.debug("workflow evaluator unavailable", exc_info=True)
    try:
        from .evaluation.anchor_case import AnchorCaseEvaluator

        providers = getattr(facade, "providers", None)
        vision = providers().get("vision") if callable(providers) else None
        evaluators["anchor"] = AnchorCaseEvaluator(vision=vision)
    except Exception:  # noqa: BLE001 - 评测器缺失不应拖垮服务
        logger.debug("anchor evaluator unavailable", exc_info=True)
    try:
        from .evaluation.parser_case import ParserCaseEvaluator

        data_service = getattr(facade, "data_intelligence", None)
        registry = getattr(data_service, "registry", None)
        if registry is not None:
            evaluators["parser"] = ParserCaseEvaluator(
                registry=registry, workspace_dir=facade.workspace_dir()
            )
    except Exception:  # noqa: BLE001 - 评测器缺失不应拖垮服务
        logger.debug("parser evaluator unavailable", exc_info=True)
    return evaluators


class EvolutionService:
    """Edge Evolution Runtime 的统一入口（Facade 懒加载）。"""

    def __init__(self, facade: Any, *, clock: Callable[[], datetime] | None = None) -> None:
        from smartaccess import __version__

        self._facade = facade
        workspace = facade.workspace_dir()
        capabilities = getattr(facade, "capabilities", None)
        self.store = ProposalStore(workspace)
        self.resolver = WorkspaceArtifactResolver(
            facade,
            capability_lookup=capabilities.get if capabilities is not None else None,
        )
        self.intake: ProposalIntake = ProposalIntake(
            store=self.store,
            resolver=self.resolver,
            evidence=EvidenceVerifier(workspace),
            clock=clock,
        )
        self.engine = EvaluationEngine(
            store=self.store,
            resolver=self.resolver,
            evaluators=default_evaluators(facade),
            clock=clock,
            app_version=__version__,
        )
        self.queue = EvaluationQueue(self.engine)
        self.lifecycle = LifecycleManager(store=self.store, evaluation_load=self.engine.load, clock=clock)
        self.engine.status_resolver = self.lifecycle.status
        self.rollout = RolloutManager(
            facade,
            store=self.store,
            engine=self.engine,
            lifecycle=self.lifecycle,
            clock=clock,
        )
        self.lifecycle._rollout = self.rollout

    # ------------------------------------------------------------------ intake
    def submit(self, proposal: ImprovementProposal) -> IntakeResult:
        """intake + 自动入队评测（只有 ``candidate`` 才评）。"""

        result = self.intake.submit(proposal)
        if result.ok:
            self.queue.enqueue(proposal.proposal_id)
        return result

    # ------------------------------------------------------------------ queries
    def list_proposals(self) -> list[ProposalView]:
        items: list[ProposalView] = []
        for stored in self.store.list():
            run = self.engine.load(stored.proposal_id)
            items.append(
                ProposalView(
                    stored=stored,
                    lifecycle_status=self.lifecycle.status(stored.proposal_id) or stored.status,
                    evaluation_status=self.queue.status(stored.proposal_id) if run is None else run.status,
                    decision=run.decision if run is not None else None,
                    target_revision=stored.validation.get("target_revision"),
                    effective_risk_level=str(stored.validation.get("effective_risk_level") or "R1"),
                )
            )
        return items

    def get_proposal(self, proposal_id: str) -> ProposalView | None:
        stored = self.store.load(proposal_id)
        if stored is None:
            return None
        run = self.engine.load(proposal_id)
        lifecycle_status = self.lifecycle.status(proposal_id) or stored.status
        return ProposalView(
            stored=stored,
            lifecycle_status=lifecycle_status,
            evaluation_status=self.queue.status(proposal_id) if run is None else run.status,
            decision=run.decision if run is not None else None,
            target_revision=stored.validation.get("target_revision"),
            effective_risk_level=str(stored.validation.get("effective_risk_level") or "R1"),
        )

    def evaluation(self, proposal_id: str) -> EvaluationRun | None:
        return self.engine.load(proposal_id)

    def evaluate(self, proposal_id: str, *, wait: bool = False) -> EvaluationRun | None:
        """入队评测；``wait=True`` 时在当前线程同步评测（CLI / 测试用）。"""

        if wait:
            return self.engine.evaluate(proposal_id)
        self.queue.enqueue(proposal_id)
        return self.engine.load(proposal_id)

    def evaluation_summary(self, proposal_id: str) -> dict[str, Any]:
        """MCP ``get_evaluation_result`` 的响应体。"""

        view = self.get_proposal(proposal_id)
        if view is None:
            raise ProposalNotFound(f"proposal '{proposal_id}' is not stored")
        run = self.engine.load(proposal_id)
        return {
            "proposal_id": proposal_id,
            "lifecycle_status": view.lifecycle_status,
            "evaluation_status": view.evaluation_status,
            "evaluation": run.to_dict() if run is not None else None,
            "transitions": [record.to_dict() for record in self.lifecycle.history(proposal_id)],
            "canary": self.rollout.status(proposal_id) if self.rollout is not None else None,
        }

    # ------------------------------------------------------------------ lifecycle
    def transition(
        self,
        proposal_id: str,
        target: str,
        *,
        reason: str = "",
        confirmed_high_risk: bool = False,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """执行一次生命周期迁移（审批 / 拒绝 / 开始灰度 / 回滚）；返回最新视图。"""

        self.lifecycle.transition(
            proposal_id,
            target,
            actor=actor,
            reason=reason,
            confirmed_high_risk=confirmed_high_risk,
        )
        view = self.get_proposal(proposal_id)
        assert view is not None
        return view.to_dict()
