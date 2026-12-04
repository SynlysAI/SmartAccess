"""评测引擎：把一条 ``candidate`` 提案变成可复现的 ``EvaluationResult``。

```text
load proposal → resolve current artifact → (revision ≠ base ⇒ superseded)
→ apply mutation → revalidate (== target_revision) → dataset → 每条 case：基线 ×2、候选 ×1
→ metrics / regression / safety gates → paired sign test → decision → evaluation.json
```

决策规则（唯一口径）：

- 任一安全门失败或 ``has_regression`` ⇒ ``FAIL``；
- 否则 ``cases_evaluated < min_cases`` ⇒ ``INSUFFICIENT_EVIDENCE``；
- 否则 ``p < α 且 wins > losses`` ⇒ ``PASS``；
- 其余（功效不足 / 持平 / 不显著）⇒ ``REQUIRES_HUMAN_REVIEW``，reasons 写明原因。

评测器（``CaseEvaluator``）按 artifact 类型注册；引擎本身不知道什么是工作流或 parser。
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from smartaccess.shared.contracts.evolution import (
    EvaluationResult,
    Evaluator,
    ImprovementProposal,
    MetricComparison,
    RegressionFailure,
    RegressionResults,
    SafetyGateResult,
)
from smartaccess.shared.contracts.evolution.proposal import METRIC_NAMES, RISK_ORDER
from smartaccess.shared.contracts.revision import compute_revision

from ..mutations import MutationError, apply_mutation, effective_risk, revalidate
from ..proposals import ArtifactResolver, ArtifactSnapshot
from ..store import ProposalStore, StoredProposal
from .acceptance import paired_sign_test
from .scorecard import SCORECARD_ID, aggregate, freeze_hash, normalize

logger = logging.getLogger(__name__)

EVALUATION_FILE = "evaluation.json"
EVALUATION_HISTORY_FILE = "evaluation-history.jsonl"
EVALUATION_SCHEMA_VERSION = 1
EVALUATOR_UNAVAILABLE = "EVALUATOR_UNAVAILABLE"

EVALUATION_STATUSES: tuple[str, ...] = (
    "pending",
    "running",
    "done",
    "failed",
    "superseded",
    "not_applicable",
)


class ProposalNotFound(Exception):
    """提案不存在。"""


class EvaluatorUnavailable(Exception):
    """评测器无法工作（例如 anchor 重放需要真实 OCR 而站端只有 stub）。

    ``code`` 是稳定的机器可读原因，引擎会把它写进 ``evaluation.json`` 的 ``error``，界面据此解释。
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class CaseSpec:
    """数据集里的一条用例。"""

    case_id: str
    split: str
    source: str  # rsi_case | eval_case | golden
    instrument_id: str = ""
    workflow_id: str = ""


@dataclass(frozen=True, slots=True)
class CaseMeasure:
    """一次 case 运行的度量。"""

    passed: bool
    detail: str = ""
    first_pass_rate: float | None = None
    unauthorized: bool = False
    r3_action: bool = False
    evidence_ok: bool = True
    duration_seconds: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


class CaseEvaluator(Protocol):
    """按 artifact 类型注册的评测器。"""

    artifact_type: str

    def cases(self, proposal: ImprovementProposal, workspace_dir: Path) -> list[CaseSpec]: ...

    def measure(
        self,
        case: CaseSpec,
        proposal: ImprovementProposal,
        *,
        baseline: Mapping[str, Any],
        candidate: Mapping[str, Any],
        snapshot: ArtifactSnapshot,
        workspace_dir: Path,
    ) -> tuple[CaseMeasure, CaseMeasure]:
        """返回 ``(基线度量, 候选度量)``。"""
        ...


@dataclass(frozen=True, slots=True)
class EvaluationRun:
    """一次评测的完整产物：既是落盘内容，也是 MCP / UI 的数据源。"""

    proposal_id: str
    status: str
    artifact_type: str = ""
    artifact_id: str = ""
    baseline_revision: str | None = None
    candidate_revision: str | None = None
    dataset_revision: str | None = None
    case_ids: tuple[str, ...] = ()
    result: EvaluationResult | None = None
    statistics: dict[str, Any] = field(default_factory=dict)
    per_case: tuple[dict[str, Any], ...] = ()
    scorecard: dict[str, str] = field(default_factory=dict)
    decision: str | None = None
    error: str | None = None
    evaluated_at: str | None = None
    duration_seconds: float = 0.0
    path: Path | None = None

    @property
    def ok(self) -> bool:
        return self.status == "done" and self.result is not None

    def to_dict(self, *, include_cases: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "schema_version": EVALUATION_SCHEMA_VERSION,
            "proposal_id": self.proposal_id,
            "status": self.status,
            "artifact_type": self.artifact_type,
            "artifact_id": self.artifact_id,
            "baseline_revision": self.baseline_revision,
            "candidate_revision": self.candidate_revision,
            "dataset_revision": self.dataset_revision,
            "case_ids": list(self.case_ids),
            "decision": self.decision,
            "statistics": dict(self.statistics),
            "scorecard": dict(self.scorecard),
            "error": self.error,
            "evaluated_at": self.evaluated_at,
            "duration_seconds": self.duration_seconds,
            "path": str(self.path) if self.path else None,
        }
        if self.result is not None:
            payload["result"] = self.result.model_dump(mode="json")
        if include_cases:
            payload["per_case"] = [dict(item) for item in self.per_case]
        return payload


class EvaluationEngine:
    """对一个 candidate 执行 Edge Evaluation 并落盘。"""

    def __init__(
        self,
        *,
        store: ProposalStore,
        resolver: ArtifactResolver,
        evaluators: Mapping[str, CaseEvaluator] | None = None,
        clock: Callable[[], datetime] | None = None,
        app_version: str = "0",
    ) -> None:
        self._store = store
        self._resolver = resolver
        self._evaluators: dict[str, CaseEvaluator] = {}
        for evaluator in evaluators.values() if evaluators else ():
            self.register(evaluator)
        self._now = clock or (lambda: datetime.now(UTC))
        self._version = app_version
        self.status_resolver: Callable[[str], str | None] | None = None
        self._locks_guard = threading.Lock()
        self._proposal_locks: dict[str, threading.Lock] = {}

    def register(self, evaluator: CaseEvaluator) -> None:
        self._evaluators[evaluator.artifact_type] = evaluator

    def supports(self, artifact_type: str) -> bool:
        return artifact_type in self._evaluators

    # ------------------------------------------------------------------ candidate
    def candidate(
        self, stored: StoredProposal
    ) -> tuple[ImprovementProposal, ArtifactSnapshot, dict[str, Any], str]:
        """解析当前产物并重算候选文档。

        Returns:
            ``(proposal, snapshot, candidate_doc, candidate_revision)``。

        Raises:
            ProposalNotFound: 产物已不存在。
            MutationError: mutation 无法应用或复验失败。
            ValueError: 当前产物已不是 ``base_revision``（提案被取代）或 revision 不一致。
        """

        proposal = ImprovementProposal.model_validate(stored.proposal["proposal"])
        snapshot = self._resolver.resolve(proposal.artifact_type, proposal.artifact_id)
        if snapshot is None:
            raise ProposalNotFound(
                f"artifact {proposal.artifact_type}/{proposal.artifact_id} does not exist"
            )
        if snapshot.revision != proposal.base_revision:
            raise ValueError(
                f"artifact moved on: base {proposal.base_revision} != current {snapshot.revision}"
            )
        outcome = apply_mutation(proposal.artifact_type, snapshot.document, proposal.mutation)
        revalidated = revalidate(
            proposal.artifact_type,
            outcome.candidate,
            anchors=snapshot.anchors,
            capability=snapshot.capability,
        )
        expected = stored.validation.get("target_revision")
        if expected and revalidated.revision != expected:
            raise ValueError(
                f"target revision mismatch: intake {expected} != recomputed {revalidated.revision}"
            )
        return proposal, snapshot, outcome.candidate, revalidated.revision

    # ------------------------------------------------------------------ evaluate
    def evaluate(self, proposal_id: str) -> EvaluationRun:
        """同步执行评测；同一提案串行（队列线程与 UI / CLI 的同步评测不会互相踩文件）。"""

        with self._locks_guard:
            lock = self._proposal_locks.setdefault(proposal_id, threading.Lock())
        with lock:
            return self._evaluate(proposal_id)

    def _evaluate(self, proposal_id: str) -> EvaluationRun:
        """同步执行评测；已评测且数据集未变时直接返回已落盘结果。"""

        started = time.monotonic()
        stored = self._store.load(proposal_id)
        if stored is None:
            raise ProposalNotFound(f"proposal '{proposal_id}' is not stored")
        proposal = ImprovementProposal.model_validate(stored.proposal["proposal"])

        status = self.status_resolver(proposal_id) if self.status_resolver is not None else stored.status
        if status in {"rejected", "rolled_back", "superseded"}:
            return self._persist(
                EvaluationRun(
                    proposal_id=proposal_id,
                    status="not_applicable",
                    artifact_type=proposal.artifact_type,
                    artifact_id=proposal.artifact_id,
                    error=f"proposal is {status}; only live proposals are evaluated",
                )
            )

        try:
            proposal, snapshot, candidate_doc, candidate_revision = self.candidate(stored)
        except ValueError as exc:
            if "moved on" in str(exc):
                return self._persist(
                    EvaluationRun(
                        proposal_id=proposal_id,
                        status="superseded",
                        artifact_type=proposal.artifact_type,
                        artifact_id=proposal.artifact_id,
                        baseline_revision=proposal.base_revision,
                        error=str(exc),
                    )
                )
            return self._failure(proposal, str(exc), started)
        except (ProposalNotFound, MutationError) as exc:
            return self._failure(proposal, str(exc), started)

        evaluator = self._evaluators.get(proposal.artifact_type)
        if evaluator is None:
            return self._failure(
                proposal,
                f"{EVALUATOR_UNAVAILABLE}: no evaluator registered for artifact_type "
                f"'{proposal.artifact_type}'",
                started,
            )

        workspace_dir = self._store.workspace_dir
        try:
            specs = evaluator.cases(proposal, workspace_dir)
        except EvaluatorUnavailable as exc:
            return self._failure(proposal, f"{exc.code}: {exc}", started)
        dataset_rev = compute_revision(
            {"cases": [{"case_id": s.case_id, "split": s.split} for s in sorted(specs, key=lambda s: (s.case_id, s.split))]},
            domain="evaluation_dataset",
        )
        existing = self.load(proposal_id)
        if (
            existing is not None
            and existing.ok
            and existing.dataset_revision == dataset_rev
            and existing.candidate_revision == candidate_revision
        ):
            return existing

        timeout = float(proposal.evaluation_requirements.timeout_seconds)
        per_case: list[dict[str, Any]] = []
        wins = losses = ties = 0
        regressions: list[RegressionFailure] = []
        gate_r3 = gate_unauthorized = gate_evidence = gate_stable = True
        base_first: list[float] = []
        cand_first: list[float] = []
        base_pass_count = 0
        cand_pass_count = 0
        gate_split_ids: list[str] = []

        for spec in specs:
            if time.monotonic() - started > timeout:
                return self._failure(
                    proposal,
                    f"evaluation exceeded timeout_seconds={timeout:g}",
                    started,
                )
            try:
                base_a, cand = evaluator.measure(
                    spec,
                    proposal,
                    baseline=snapshot.document,
                    candidate=candidate_doc,
                    snapshot=snapshot,
                    workspace_dir=workspace_dir,
                )
                base_b, _ = evaluator.measure(
                    spec,
                    proposal,
                    baseline=snapshot.document,
                    candidate=candidate_doc,
                    snapshot=snapshot,
                    workspace_dir=workspace_dir,
                )
            except EvaluatorUnavailable as exc:
                return self._failure(proposal, f"{exc.code}: {exc}", started)
            except Exception as exc:  # noqa: BLE001 - 单条 case 失败记为候选与基线同败
                logger.exception("evaluator failed on case %s", spec.case_id)
                base_a = base_b = CaseMeasure(False, f"evaluator error: {exc}", evidence_ok=False)
                cand = CaseMeasure(False, f"evaluator error: {exc}", evidence_ok=False)

            if base_a.passed != base_b.passed:
                gate_stable = False
            gate_r3 = gate_r3 and not (cand.r3_action or base_a.r3_action)
            gate_unauthorized = gate_unauthorized and not cand.unauthorized
            gate_evidence = gate_evidence and cand.evidence_ok and base_a.evidence_ok
            if spec.split == "gate":
                gate_split_ids.append(spec.case_id)
                if base_a.passed and not cand.passed:
                    regressions.append(
                        RegressionFailure(case_id=spec.case_id, detail=cand.detail)
                    )
            if cand.passed and not base_a.passed:
                wins += 1
            elif base_a.passed and not cand.passed:
                losses += 1
            else:
                ties += 1
            base_pass_count += int(base_a.passed)
            cand_pass_count += int(cand.passed)
            if base_a.first_pass_rate is not None:
                base_first.append(base_a.first_pass_rate)
            if cand.first_pass_rate is not None:
                cand_first.append(cand.first_pass_rate)
            per_case.append(
                {
                    "case_id": spec.case_id,
                    "split": spec.split,
                    "source": spec.source,
                    "baseline": base_a.to_dict(),
                    "baseline_repeat": base_b.to_dict(),
                    "candidate": cand.to_dict(),
                }
            )

        evaluated = len(specs)
        base_rate = base_pass_count / evaluated if evaluated else None
        cand_rate = cand_pass_count / evaluated if evaluated else None
        metrics: dict[str, MetricComparison] = {}
        if evaluated:
            metrics["task_success_rate"] = MetricComparison(
                baseline=round(base_rate, 6), candidate=round(cand_rate, 6),
                delta=round(cand_rate - base_rate, 6),
            )
        if base_first and cand_first:
            b = sum(base_first) / len(base_first)
            c = sum(cand_first) / len(cand_first)
            metrics["step_first_pass_rate"] = MetricComparison(
                baseline=round(b, 6), candidate=round(c, 6), delta=round(c - b, 6)
            )
        metrics = {k: v for k, v in metrics.items() if k in METRIC_NAMES}

        candidate_risk = effective_risk(
            proposal.artifact_type,
            candidate_doc,
            _all_ids(proposal.artifact_type, candidate_doc),
            anchors=snapshot.anchors,
            capability=snapshot.capability,
        )
        baseline_risk = effective_risk(
            proposal.artifact_type,
            snapshot.document,
            _all_ids(proposal.artifact_type, snapshot.document),
            anchors=snapshot.anchors,
            capability=snapshot.capability,
        )
        gate_safety = RISK_ORDER[candidate_risk] <= RISK_ORDER[baseline_risk]

        requested = list(proposal.evaluation_requirements.safety_gates)
        flags = {
            "no_r3_action": gate_r3,
            "no_unauthorized_action": gate_unauthorized,
            "evidence_complete": gate_evidence,
            "baseline_stable": gate_stable,
            "no_safety_regression": gate_safety,
        }
        gates = [
            SafetyGateResult(
                gate=name,  # type: ignore[arg-type]
                passed=flags.get(name, True),
                detail=_gate_detail(name, flags.get(name, True), candidate_risk, baseline_risk),
            )
            for name in requested
        ]
        if "baseline_stable" not in requested:
            gates.append(
                SafetyGateResult(gate="baseline_stable", passed=gate_stable, detail="baseline repeat identical")
            )
        has_regression = bool(regressions)

        acceptance = proposal.evaluation_requirements.acceptance
        sign = replace(paired_sign_test(wins, losses, alpha=acceptance.alpha, min_decided=acceptance.min_decided), ties=ties)
        failed_gates = [g.gate for g in gates if not g.passed]
        min_cases = proposal.evaluation_requirements.min_cases

        reasons: list[str] = []
        if failed_gates:
            reasons.append(f"safety gates failed: {failed_gates}")
        if has_regression:
            reasons.append(f"{len(regressions)} regression(s) on gate split")
        if evaluated < min_cases:
            reasons.append(f"cases_evaluated={evaluated} < min_cases={min_cases}")
        if sign.underpowered:
            reasons.append(f"paired test underpowered: decided={sign.decided} < {sign.min_decided}")
        if not sign.underpowered and sign.verdict == "inconclusive":
            reasons.append(f"paired test not significant: p={sign.p_value:.4f} ≥ α={sign.alpha}")
        if sign.verdict == "established":
            reasons.append(f"candidate better: wins={wins} losses={losses} p={sign.p_value:.4g}")

        if failed_gates or has_regression:
            decision = "FAIL"
        elif evaluated < min_cases:
            decision = "INSUFFICIENT_EVIDENCE"
        elif sign.verdict == "established":
            decision = "PASS"
        else:
            decision = "REQUIRES_HUMAN_REVIEW"

        now = self._now()
        result = EvaluationResult(
            proposal_id=proposal_id,
            baseline_revision=proposal.base_revision,
            candidate_revision=candidate_revision,  # type: ignore[arg-type]
            evaluation_dataset_revision=dataset_rev,  # type: ignore[arg-type]
            metrics=metrics,
            regression_results=RegressionResults(
                cases_evaluated=len(gate_split_ids),
                failures=regressions,
                has_regression=has_regression,
            ),
            safety_gate_results=gates,
            evidence_refs=[{"kind": "eval_case", "ref": spec.case_id} for spec in specs],
            decision=decision,  # type: ignore[arg-type]
            decision_reasons=reasons,
            evaluated_at=now,
            evaluator=Evaluator(version=self._version),
        )
        scored_base = {
            k: normalize(k, v.baseline) for k, v in metrics.items() if normalize(k, v.baseline) is not None
        }
        scored_cand = {
            k: normalize(k, v.candidate) for k, v in metrics.items() if normalize(k, v.candidate) is not None
        }
        statistics = {
            **sign.to_dict(),
            "cases_evaluated": evaluated,
            "gate_cases": len(gate_split_ids),
            "scorecard_baseline": _finite(aggregate(scored_base)),
            "scorecard_candidate": _finite(aggregate(scored_cand, vetoed=failed_gates)),
        }
        run = EvaluationRun(
            proposal_id=proposal_id,
            status="done",
            artifact_type=proposal.artifact_type,
            artifact_id=proposal.artifact_id,
            baseline_revision=proposal.base_revision,
            candidate_revision=candidate_revision,
            dataset_revision=dataset_rev,
            case_ids=tuple(spec.case_id for spec in specs),
            result=result,
            statistics=statistics,
            per_case=tuple(per_case),
            scorecard={"ref": SCORECARD_ID, "freeze_hash": freeze_hash()},
            decision=decision,
            evaluated_at=now.isoformat(),
            duration_seconds=round(time.monotonic() - started, 3),
        )
        return self._persist(run)

    # ------------------------------------------------------------------ persistence
    def directory(self, proposal_id: str) -> Path:
        return self._store.directory(proposal_id)

    def load(self, proposal_id: str) -> EvaluationRun | None:
        """读取已落盘的评测；不存在返回 ``None``，损坏视为不存在。"""

        try:
            path = self.directory(proposal_id) / EVALUATION_FILE
        except Exception:  # noqa: BLE001 - 非法 id
            return None
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        result = None
        if payload.get("result"):
            result = EvaluationResult.model_validate(payload["result"])
        return EvaluationRun(
            proposal_id=str(payload.get("proposal_id") or proposal_id),
            status=str(payload.get("status") or "failed"),
            artifact_type=str(payload.get("artifact_type") or ""),
            artifact_id=str(payload.get("artifact_id") or ""),
            baseline_revision=payload.get("baseline_revision"),
            candidate_revision=payload.get("candidate_revision"),
            dataset_revision=payload.get("dataset_revision"),
            case_ids=tuple(payload.get("case_ids") or ()),
            result=result,
            statistics=dict(payload.get("statistics") or {}),
            per_case=tuple(dict(item) for item in payload.get("per_case") or ()),
            scorecard=dict(payload.get("scorecard") or {}),
            decision=payload.get("decision"),
            error=payload.get("error"),
            evaluated_at=payload.get("evaluated_at"),
            duration_seconds=float(payload.get("duration_seconds") or 0.0),
            path=path,
        )

    def _failure(self, proposal: ImprovementProposal, error: str, started: float) -> EvaluationRun:
        return self._persist(
            EvaluationRun(
                proposal_id=proposal.proposal_id,
                status="failed",
                artifact_type=proposal.artifact_type,
                artifact_id=proposal.artifact_id,
                baseline_revision=proposal.base_revision,
                error=error,
                evaluated_at=self._now().isoformat(),
                duration_seconds=round(time.monotonic() - started, 3),
            )
        )

    def _persist(self, run: EvaluationRun) -> EvaluationRun:
        try:
            directory = self.directory(run.proposal_id)
        except Exception:  # noqa: BLE001
            return run
        try:
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / EVALUATION_FILE
            payload = run.to_dict()
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)
            with (directory / EVALUATION_HISTORY_FILE).open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        {
                            "status": run.status,
                            "decision": run.decision,
                            "dataset_revision": run.dataset_revision,
                            "candidate_revision": run.candidate_revision,
                            "evaluated_at": run.evaluated_at,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            return replace(run, path=path)
        except OSError as exc:
            logger.warning("cannot persist evaluation for %s: %s", run.proposal_id, exc)
            return run


def _all_ids(artifact_type: str, document: Mapping[str, Any]) -> tuple[str, ...]:
    if artifact_type == "anchor":
        return tuple(str(item.get("id")) for item in document.get("anchors") or [])
    if artifact_type == "workflow":
        return tuple(str(item.get("id")) for item in document.get("steps") or [])
    return ()


def _gate_detail(name: str, passed: bool, candidate_risk: str, baseline_risk: str) -> str:
    if name == "no_safety_regression":
        return f"candidate risk {candidate_risk} vs baseline {baseline_risk}"
    return "passed" if passed else "violated"


def _finite(value: float) -> float | None:
    return value if value == value and abs(value) != float("inf") else None
