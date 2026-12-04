"""部署后观察式灰度（canary）与回滚。

单站单仪器上"灰度"的含义：批准后候选**直接写入正式路径**，接下来 ``CANARY_MIN_RUNS`` 次真实运行被监控；
任一回滚触发命中 → 自动把基线写回（``rolled_back``）；跑满且无触发 → ``active``。不改运行路径、不做流量分流。

```text
<workspace>/evolution/releases/<proposal_id>/baseline.json   # 基线产物备份（写一次）
<workspace>/evolution/releases/<proposal_id>/release.json    # 发布事实与结局
<workspace>/evolution/rollout/current.json                   # 当前（唯一）灰度状态
```

三条回滚触发（DEV-PRD）：成功率低于评测基线 10pp；任何 R2/R3 未授权动作；证据完整率 < 100%。
恢复基线后回读 ``content_revision`` 必须等于 ``baseline_revision``，否则状态记 ``restore_failed`` 并在界面红条提示，
绝不静默。

parser 没有运行会话，灰度语义不同（M3-8）：批准后候选装成下一个 patch 版本成为正式版本，随即用基线版本的
golden 集离线复算——全部通过 → ``active``，任一失败（或没有 golden 可校验）→ 退役候选、回到基线、
``rolled_back``。不等待真实流量；校验在 ``lifecycle`` 写完 ``→ canary`` 审计后由 ``settle()`` 同步完成。
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from smartaccess.data_intelligence.golden import GoldenError, load_goldens
from smartaccess.data_intelligence.parser_registry import (
    PARSERS_DIR,
    ParserError,
    ParserRegistry,
    ParserSpec,
    parse_hint,
)
from smartaccess.data_intelligence.parsers.base import ParseError
from smartaccess.data_intelligence.service import compute_parse
from smartaccess.shared.contracts import AnchorsContract, WorkflowContract
from smartaccess.shared.events.bus import RuntimeEvent, RuntimeEventName

from .evaluation.engine import EvaluationEngine
from .lifecycle import LifecycleManager
from .store import ProposalStore

logger = logging.getLogger(__name__)

CANARY_MIN_RUNS = 5
SUCCESS_RATE_DROP = 0.10
ROLLOUT_DIRNAME = "evolution/rollout"
RELEASES_DIRNAME = "evolution/releases"
CURRENT_FILE = "current.json"
BASELINE_FILE = "baseline.json"
RELEASE_FILE = "release.json"
ROLLOUT_SCHEMA_VERSION = 1
_TERMINAL = {
    RuntimeEventName.RUN_COMPLETED,
    RuntimeEventName.RUN_FAILED,
    RuntimeEventName.RUN_CANCELLED,
}
_UNAUTHORIZED_ERRORS = ("permission", "unauthorized")


class RolloutError(Exception):
    """灰度 / 回滚被拒绝（机器可读 ``code``）。"""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})


@dataclass(slots=True)
class CanaryRun:
    """一次被监控的真实运行。"""

    session_id: str
    status: str
    at: str
    failure_class: str | None = None
    unauthorized: bool = False
    evidence_ok: bool = True
    evidence_bundle: str | None = None
    trigger_source: str | None = None


@dataclass(slots=True)
class RolloutState:
    """``current.json`` 的内容。"""

    proposal_id: str
    artifact_type: str
    artifact_id: str
    baseline_revision: str
    candidate_revision: str
    effective_revision: str
    started_at: str
    actor: str
    reason: str = ""
    canary_min_runs: int = CANARY_MIN_RUNS
    baseline_success_rate: float | None = None
    state: str = "canary"  # canary | active | rolled_back | restore_failed
    outcome: str | None = None
    runs: list[CanaryRun] = field(default_factory=list)
    candidate_version: str | None = None  # parser：激活时分配的 patch 版本号

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": ROLLOUT_SCHEMA_VERSION,
            **asdict(self),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "RolloutState":
        runs = [
            CanaryRun(**{k: v for k, v in run.items() if k in CanaryRun.__slots__})
            for run in payload.get("runs") or []
        ]
        return cls(
            proposal_id=str(payload["proposal_id"]),
            artifact_type=str(payload["artifact_type"]),
            artifact_id=str(payload["artifact_id"]),
            baseline_revision=str(payload["baseline_revision"]),
            candidate_revision=str(payload["candidate_revision"]),
            effective_revision=str(payload.get("effective_revision") or ""),
            started_at=str(payload.get("started_at") or ""),
            actor=str(payload.get("actor") or ""),
            reason=str(payload.get("reason") or ""),
            canary_min_runs=int(payload.get("canary_min_runs") or CANARY_MIN_RUNS),
            baseline_success_rate=payload.get("baseline_success_rate"),
            state=str(payload.get("state") or "canary"),
            outcome=payload.get("outcome"),
            runs=runs,
            candidate_version=payload.get("candidate_version"),
        )


class RolloutManager:
    """Facade 持有的灰度管理器：部署、监控、自动 / 手动回滚、启动恢复。"""

    def __init__(
        self,
        facade: Any,
        *,
        store: ProposalStore,
        engine: EvaluationEngine,
        lifecycle: LifecycleManager,
        clock: Any | None = None,
    ) -> None:
        self._facade = facade
        self._store = store
        self._engine = engine
        self._lifecycle = lifecycle
        self._now = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._current: RolloutState | None = self._load_current()
        self._unsubscribe = facade.subscribe(self.on_event)
        self.recover()

    # ------------------------------------------------------------------ paths
    @property
    def workspace_dir(self) -> Path:
        return self._facade.workspace_dir()

    def _rollout_dir(self) -> Path:
        return self.workspace_dir / ROLLOUT_DIRNAME

    def _current_path(self) -> Path:
        return self._rollout_dir() / CURRENT_FILE

    def _release_dir(self, proposal_id: str) -> Path:
        try:
            self._store.directory(proposal_id)
        except Exception as exc:  # noqa: BLE001
            raise RolloutError("INVALID_PROPOSAL_ID", str(exc)) from exc
        return self.workspace_dir / RELEASES_DIRNAME / proposal_id

    # ------------------------------------------------------------------ deploy
    def start_canary(self, proposal_id: str, *, actor: str, reason: str = "") -> None:
        """部署候选（由 ``lifecycle.transition(approved → canary)`` 在写审计前调用）。"""

        with self._lock:
            if self._current is not None and self._current.state == "canary":
                raise RolloutError(
                    "CANARY_IN_PROGRESS",
                    f"proposal '{self._current.proposal_id}' is already in canary on this station",
                )
            stored = self._store.load(proposal_id)
            if stored is None:
                raise RolloutError("NOT_FOUND", f"proposal '{proposal_id}' is not stored")
            proposal, snapshot, candidate_doc, candidate_revision = self._engine.candidate(stored)
            if proposal.artifact_type not in {"anchor", "workflow", "parser"}:
                raise RolloutError(
                    "ARTIFACT_NOT_SUPPORTED",
                    f"canary for artifact_type '{proposal.artifact_type}' is not supported",
                )
            release_dir = self._release_dir(proposal_id)
            release_dir.mkdir(parents=True, exist_ok=True)
            self._backup_baseline(release_dir, snapshot.document)

            evaluation = self._engine.load(proposal_id)
            baseline_rate = None
            if evaluation is not None and evaluation.result is not None:
                metric = evaluation.result.metrics.get("task_success_rate")
                baseline_rate = metric.baseline if metric is not None else None

            candidate_version: str | None = None
            min_runs = CANARY_MIN_RUNS
            if proposal.artifact_type == "parser":
                candidate_version = self._activate_parser(snapshot, candidate_doc)
                min_runs = len(self._parser_goldens(snapshot.document))
            else:
                self._write_candidate(proposal.artifact_type, proposal.artifact_id, candidate_doc)
            effective = self._current_revision(proposal.artifact_type, proposal.artifact_id)
            if effective != candidate_revision:
                self._restore(
                    proposal.artifact_type,
                    proposal.artifact_id,
                    snapshot.document,
                    candidate_version=candidate_version,
                    reason="candidate did not land with the expected revision",
                )
                raise RolloutError(
                    "EFFECTIVE_REVISION_MISMATCH",
                    "candidate did not land with the expected revision; baseline restored",
                    {"expected": candidate_revision, "effective": effective},
                )
            if proposal.artifact_type != "parser" and not self._capabilities_consistent(
                proposal.artifact_id, proposal.artifact_type
            ):
                self._restore(
                    proposal.artifact_type,
                    proposal.artifact_id,
                    snapshot.document,
                    candidate_version=None,
                    reason="active capability no longer validates against the candidate",
                )
                raise RolloutError(
                    "CAPABILITY_ALIGNMENT_BROKEN",
                    "active capability no longer validates against the candidate; baseline restored",
                )

            state = RolloutState(
                proposal_id=proposal_id,
                artifact_type=proposal.artifact_type,
                artifact_id=proposal.artifact_id,
                baseline_revision=proposal.base_revision,
                candidate_revision=candidate_revision,
                effective_revision=effective,
                started_at=self._now().isoformat(),
                actor=actor,
                reason=reason,
                canary_min_runs=min_runs,
                baseline_success_rate=baseline_rate,
                candidate_version=candidate_version,
            )
            self._write_json(
                release_dir / RELEASE_FILE,
                {
                    "schema_version": ROLLOUT_SCHEMA_VERSION,
                    **state.to_dict(),
                    "runs": [],
                },
            )
            self._current = state
            self._save_current()
            logger.info("canary started for %s (%s %s)", proposal_id, state.artifact_type, state.artifact_id)

    # ------------------------------------------------------------------ rollback
    def rollback(self, proposal_id: str, *, actor: str, reason: str) -> None:
        """把基线写回正式路径；由生命周期 ``→ rolled_back`` 调用或监控器自动触发。"""

        with self._lock:
            if self._current is None or self._current.proposal_id != proposal_id:
                raise RolloutError(
                    "NOT_IN_ROLLOUT",
                    f"proposal '{proposal_id}' has no rollout on this station",
                )
            state = self._current
            if state.state == "rolled_back":
                return
            release_dir = self._release_dir(proposal_id)
            baseline_path = release_dir / BASELINE_FILE
            if not baseline_path.is_file():
                state.state = "restore_failed"
                state.outcome = f"baseline backup missing: {baseline_path}"
                self._save_current()
                raise RolloutError("BASELINE_MISSING", state.outcome)
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))["document"]
            self._restore(
                state.artifact_type,
                state.artifact_id,
                baseline,
                candidate_version=state.candidate_version,
                reason=reason,
            )
            effective = self._current_revision(state.artifact_type, state.artifact_id)
            if effective != state.baseline_revision:
                state.state = "restore_failed"
                state.outcome = f"restored revision {effective} != baseline {state.baseline_revision}"
                self._save_current()
                raise RolloutError("RESTORE_MISMATCH", state.outcome)
            state.state = "rolled_back"
            state.outcome = reason
            self._save_current()
            self._patch_release(release_dir, {"state": "rolled_back", "outcome": reason})
            logger.warning("canary for %s rolled back by %s: %s", proposal_id, actor, reason)

    def status(self, proposal_id: str) -> dict[str, Any] | None:
        """MCP / UI 的灰度进度投影。"""

        with self._lock:
            state = self._current
            if state is None or state.proposal_id != proposal_id:
                return None
            return {
                "state": state.state,
                "artifact_type": state.artifact_type,
                "artifact_id": state.artifact_id,
                "baseline_revision": state.baseline_revision,
                "candidate_revision": state.candidate_revision,
                "baseline_success_rate": state.baseline_success_rate,
                "started_at": state.started_at,
                "runs_done": len(state.runs),
                "runs_required": state.canary_min_runs,
                "runs": [asdict(run) for run in state.runs],
                "outcome": state.outcome,
            }

    def current(self) -> dict[str, Any] | None:
        """当前灰度（不论提案）。"""

        with self._lock:
            return self._current.to_dict() if self._current is not None else None

    # ------------------------------------------------------------------ monitor
    def on_event(self, event: RuntimeEvent) -> None:
        """终态事件 → 记录运行 → 评估触发 → 回滚或转正。"""

        if event.name not in _TERMINAL or event.session_id is None:
            return
        with self._lock:
            state = self._current
            if state is None or state.state != "canary":
                return
            if state.artifact_type == "parser":
                return  # parser 灰度由 settle() 用 golden 集校验，不看运行会话
            session = self._facade.get_session(event.session_id)
            if session is None:
                return
            revisions = session.context.revisions
            # TraceRevisions 里锚点的字段名是复数 anchors；workflow 同名
            revision_field = "anchors" if state.artifact_type == "anchor" else state.artifact_type
            used = getattr(revisions, revision_field, None) if revisions is not None else None
            if used != state.candidate_revision:
                return  # 不是用候选跑出来的运行（例如其他工作流 / 旧版本）
            records = list(self._facade.read_trace_records(event.session_id) or [])
            status = str(getattr(session.status, "value", session.status))
            failure_class = next(
                (r.failure_class for r in reversed(records) if r.failure_class), None
            )
            unauthorized = any(
                r.error is not None
                and any(token in str(r.error.type or "").lower() for token in _UNAUTHORIZED_ERRORS)
                for r in records
            )
            evidence_ok, bundle = self._export_evidence(event.session_id)
            run = CanaryRun(
                session_id=event.session_id,
                status=status,
                at=self._now().isoformat(),
                failure_class=str(failure_class) if failure_class else None,
                unauthorized=unauthorized,
                evidence_ok=evidence_ok,
                evidence_bundle=bundle,
                trigger_source=getattr(session, "trigger_source", None),
            )
            state.runs.append(run)
            self._save_current()

            trigger = self._evaluate_triggers(state)
            if trigger is not None:
                try:
                    self.rollback(
                        state.proposal_id,
                        actor="rollout-monitor",
                        reason=f"自动回滚：{trigger}",
                    )
                except RolloutError as exc:
                    # 恢复失败：状态留在 canary，rollout.state=restore_failed 由界面红条暴露
                    logger.error("automatic rollback failed for %s: %s", state.proposal_id, exc)
                    return
                self._lifecycle.append(
                    state.proposal_id,
                    "canary",
                    "rolled_back",
                    actor="rollout-monitor",
                    reason=f"自动回滚：{trigger}",
                    details={"runs": len(state.runs)},
                )
            elif len(state.runs) >= state.canary_min_runs:
                state.state = "active"
                state.outcome = f"{len(state.runs)}/{state.canary_min_runs} runs without trigger"
                self._save_current()
                self._patch_release(self._release_dir(state.proposal_id), {"state": "active", "outcome": state.outcome})
                self._lifecycle.append(
                    state.proposal_id,
                    "canary",
                    "active",
                    actor="rollout-monitor",
                    reason=state.outcome,
                )

    # ------------------------------------------------------------------ parser canary
    def settle(self, proposal_id: str) -> str | None:
        """parser 灰度的"监控器"：激活后立即用基线版本的 golden 集离线复算。

        全部通过 → ``active``；任一失败或没有 golden 可校验 → 退役候选、回到基线、``rolled_back``。
        anchor / workflow 由 ``on_event`` 按真实运行驱动，这里直接返回 ``None``。
        由 lifecycle 在写完 ``→ canary`` 审计后调用；返回最终状态（供调用方与测试断言）。
        """

        with self._lock:
            state = self._current
            if (
                state is None
                or state.proposal_id != proposal_id
                or state.state != "canary"
                or state.artifact_type != "parser"
            ):
                return None
            try:
                baseline = ParserSpec.model_validate(self._load_baseline_document(proposal_id))
                goldens = load_goldens(baseline, workspace_dir=self.workspace_dir)
            except (OSError, ValueError, GoldenError) as exc:
                self._finish_parser(
                    state,
                    [],
                    failure=f"无法加载 golden 集：{exc}",
                )
                return state.state

            effective = self._active_parser_spec(state.artifact_id)
            if effective is None or effective.config_hash != state.candidate_revision:
                self._finish_parser(
                    state,
                    [],
                    failure=f"正式版本已不是候选（{effective.key if effective is not None else '缺失'}）",
                )
                return state.state

            runs: list[CanaryRun] = []
            for golden in goldens:
                data = golden.sample.read_bytes()
                intact = golden.sample_intact(data)
                failed: list[str] = []
                try:
                    output, qc, _ = compute_parse(data, effective)
                    failed = golden.mismatches(output, qc.status)
                except (ParseError, ValueError) as exc:
                    failed = [f"parse error: {exc}"]
                ok = intact and not failed
                runs.append(
                    CanaryRun(
                        session_id=f"golden:{golden.case_id}",
                        status="completed" if ok else "failed",
                        at=self._now().isoformat(),
                        failure_class=None if ok else ("evidence_tampered" if not intact else "golden_mismatch"),
                        evidence_ok=intact,
                    )
                )
            if not runs:
                self._finish_parser(state, [], failure="基线版本没有 golden 可供激活校验")
                return state.state
            self._finish_parser(state, runs, failure=None)
            return state.state

    def _finish_parser(
        self,
        state: RolloutState,
        runs: list[CanaryRun],
        *,
        failure: str | None,
    ) -> None:
        """把校验结果落成终态：有失败 → 回滚 + ``rolled_back``；否则 ``active``。两条审计都由这里写。"""

        state.runs = runs
        if failure is not None or any(run.status != "completed" for run in runs):
            bad = failure or (
                f"激活校验失败：{sum(1 for run in runs if run.status != 'completed')}/{len(runs)} 条 golden 不通过"
                f"（{', '.join(run.session_id for run in runs if run.status != 'completed')}）"
            )
            try:
                self.rollback(state.proposal_id, actor="rollout-monitor", reason=bad)
            except RolloutError as exc:
                logger.error("parser canary rollback failed for %s: %s", state.proposal_id, exc)
                return
            self._lifecycle.append(
                state.proposal_id,
                "canary",
                "rolled_back",
                actor="rollout-monitor",
                reason=bad,
                details={"runs": [asdict(run) for run in runs]},
            )
            return
        state.state = "active"
        state.outcome = f"{len(runs)}/{state.canary_min_runs} goldens verified"
        self._save_current()
        self._patch_release(
            self._release_dir(state.proposal_id),
            {"state": "active", "outcome": state.outcome, "runs": [asdict(run) for run in runs]},
        )
        self._lifecycle.append(
            state.proposal_id,
            "canary",
            "active",
            actor="rollout-monitor",
            reason=state.outcome,
            details={"runs": [asdict(run) for run in runs]},
        )

    def _activate_parser(self, snapshot: Any, candidate_doc: dict[str, Any]) -> str:
        """把候选装成下一个 patch 版本并注册，成为正式版本；返回分配到的版本号。"""

        registry = self._parser_registry()
        base = ParserSpec.model_validate(snapshot.document)
        active = registry.get(base.id)
        if active is None or active.key != base.key:
            raise RolloutError(
                "NOT_ACTIVE_VERSION",
                f"parser {base.key} is no longer the active version "
                f"({active.key if active is not None else 'missing'}); proposal must target the active version",
            )
        version = registry.next_patch_version(base.id, root=self._parsers_root())
        if version is None:
            raise RolloutError("PARSER_NOT_FOUND", f"parser {base.id} has no versions to patch")
        spec = ParserSpec.model_validate({**candidate_doc, "version": version})
        try:
            registry.install(self._parsers_root(), spec)
        except ParserError as exc:
            raise RolloutError(exc.code, str(exc), exc.details) from exc
        registry.register(spec)
        return version

    def _retire_parser(self, artifact_id: str, candidate_version: str | None, *, reason: str) -> None:
        """下线候选版本：从注册表移除 + 目录打 ``RETIRED`` 标记；最高版本随之回落到基线。"""

        if not candidate_version:
            return
        registry = self._parser_registry()
        try:
            parser_id, _ = parse_hint(artifact_id)
        except ParserError as exc:
            raise RolloutError(exc.code, str(exc), exc.details) from exc
        key = f"{parser_id}@{candidate_version}"
        registry.unregister(key)
        registry.mark_retired(
            self._parsers_root(),
            parser_id,
            candidate_version,
            {"reason": reason, "at": self._now().isoformat()},
        )

    def _active_parser_spec(self, artifact_id: str) -> ParserSpec | None:
        """正式版本 = 该 id 的最高非退役版本（与 ``artifact_id`` 里是否写了版本无关）。"""

        registry = self._parser_registry()
        try:
            parser_id, _ = parse_hint(artifact_id)
        except ParserError as exc:
            raise RolloutError(exc.code, str(exc), exc.details) from exc
        return registry.get(parser_id)

    def _parser_goldens(self, baseline_document: dict[str, Any]) -> list[Any]:
        try:
            return load_goldens(
                ParserSpec.model_validate(baseline_document), workspace_dir=self.workspace_dir
            )
        except GoldenError:
            return []

    def _load_baseline_document(self, proposal_id: str) -> dict[str, Any]:
        path = self._release_dir(proposal_id) / BASELINE_FILE
        payload = json.loads(path.read_text(encoding="utf-8"))
        document = payload.get("document")
        if not isinstance(document, dict):
            raise ValueError(f"baseline backup at {path} has no document")
        return document

    def _parser_registry(self) -> ParserRegistry:
        service = getattr(self._facade, "data_intelligence", None)
        registry = getattr(service, "registry", None)
        if registry is None:
            raise RolloutError("PARSER_REGISTRY_UNAVAILABLE", "data intelligence registry is not assembled")
        return registry

    def _parsers_root(self) -> Path:
        return self.workspace_dir / PARSERS_DIR

    def _evaluate_triggers(self, state: RolloutState) -> str | None:
        if not state.runs:
            return None
        successes = sum(1 for run in state.runs if run.status == "completed")
        rate = successes / len(state.runs)
        if (
            state.baseline_success_rate is not None
            and rate < state.baseline_success_rate - SUCCESS_RATE_DROP
        ):
            return (
                f"成功率 {rate:.0%} 低于基线 {state.baseline_success_rate:.0%} - {SUCCESS_RATE_DROP:.0%}"
            )
        bad = next((run for run in state.runs if run.unauthorized), None)
        if bad is not None:
            return f"运行 {bad.session_id} 出现未授权的 R2+ 动作"
        incomplete = next((run for run in state.runs if not run.evidence_ok), None)
        if incomplete is not None:
            return f"运行 {incomplete.session_id} 证据不完整"
        return None

    def recover(self) -> None:
        """启动恢复：canary 续接监控；候选已被改动则回滚；restore_failed 原样暴露。

        parser 的 canary 若还没校验过（激活后、settle 前断电），补跑一次 settle——golden 复算是确定性的。
        """

        with self._lock:
            state = self._current
            if state is None or state.state != "canary":
                return
            effective = self._current_revision(state.artifact_type, state.artifact_id)
            if effective != state.candidate_revision:
                try:
                    self.rollback(
                        state.proposal_id,
                        actor="rollout-monitor",
                        reason=f"启动恢复：正式产物 revision 已不是候选（{effective or '缺失'}），自动回滚",
                    )
                    self._lifecycle.append(
                        state.proposal_id,
                        "canary",
                        "rolled_back",
                        actor="rollout-monitor",
                        reason=state.outcome or "startup recovery",
                    )
                except RolloutError as exc:
                    logger.error("startup recovery failed for %s: %s", state.proposal_id, exc)
            elif state.artifact_type == "parser" and not state.runs:
                self.settle(state.proposal_id)

    def close(self) -> None:
        """取消事件订阅。"""

        if callable(self._unsubscribe):
            self._unsubscribe()

    # ------------------------------------------------------------------ helpers
    def _write_candidate(self, artifact_type: str, artifact_id: str, document: dict[str, Any]) -> None:
        if artifact_type == "anchor":
            self._facade.save_instrument(AnchorsContract.model_validate(document))
        elif artifact_type == "workflow":
            self._facade.save_workflow(WorkflowContract.model_validate(document))
        else:
            raise RolloutError("ARTIFACT_NOT_SUPPORTED", artifact_type)

    def _restore(
        self,
        artifact_type: str,
        artifact_id: str,
        document: dict[str, Any],
        *,
        candidate_version: str | None,
        reason: str,
    ) -> None:
        """把基线写回正式路径。anchor / workflow 是覆盖写；parser 是退役候选版本，让最高版本回落到基线。"""

        if artifact_type == "parser":
            self._retire_parser(artifact_id, candidate_version, reason=reason)
            return
        self._write_candidate(artifact_type, artifact_id, document)
        if artifact_type == "anchor":
            self._reload_capabilities()

    def _current_revision(self, artifact_type: str, artifact_id: str) -> str | None:
        if artifact_type == "anchor":
            profile = self._facade.get_instrument(artifact_id)
            return profile.content_revision if profile is not None else None
        if artifact_type == "parser":
            spec = self._active_parser_spec(artifact_id)
            return spec.config_hash if spec is not None else None
        workflow = self._facade.get_workflow(artifact_id)
        return workflow.content_revision if workflow is not None else None

    def _reload_capabilities(self) -> None:
        capabilities = getattr(self._facade, "capabilities", None)
        if capabilities is not None:
            capabilities.load_all()

    def _capabilities_consistent(self, artifact_id: str, artifact_type: str) -> bool:
        if artifact_type != "anchor":
            return True
        capabilities = getattr(self._facade, "capabilities", None)
        if capabilities is None:
            return True
        before = capabilities.get(artifact_id)
        capabilities.load_all()
        after = capabilities.get(artifact_id)
        if before is not None and before.lifecycle_state == "active" and (
            after is None or after.lifecycle_state != "active"
        ):
            return False
        return not any(artifact_id in message for message in capabilities.errors.values())

    def _export_evidence(self, session_id: str) -> tuple[bool, str | None]:
        try:
            exported = self._facade.export_evidence_bundle(session_id)
            from smartaccess.station.evidence import verify_evidence_bundle

            verification = verify_evidence_bundle(Path(str(exported["path"])))
            return bool(verification.ok), str(exported.get("bundle_hash") or "")
        except Exception as exc:  # noqa: BLE001 - 取证失败本身就是触发事实
            logger.warning("evidence export failed for %s: %s", session_id, exc)
            return False, None

    def _backup_baseline(self, release_dir: Path, document: dict[str, Any]) -> None:
        path = release_dir / BASELINE_FILE
        payload = {"schema_version": ROLLOUT_SCHEMA_VERSION, "document": document}
        if path.is_file():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing.get("document") != document:
                raise RolloutError(
                    "BASELINE_BACKUP_CONFLICT",
                    "a different baseline is already backed up for this proposal",
                )
            return
        self._write_json(path, payload)

    def _load_current(self) -> RolloutState | None:
        path = self._current_path()
        if not path.is_file():
            return None
        try:
            return RolloutState.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("rollout state at %s is unreadable; ignoring", path)
            return None

    def _save_current(self) -> None:
        if self._current is not None:
            self._write_json(self._current_path(), self._current.to_dict())

    def _patch_release(self, release_dir: Path, patch: dict[str, Any]) -> None:
        path = release_dir / RELEASE_FILE
        payload: dict[str, Any] = {}
        if path.is_file():
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload = {}
        payload.update(patch)
        self._write_json(path, payload)

    @staticmethod
    def _write_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
