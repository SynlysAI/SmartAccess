"""Proposal intake：ScienceDiscovery 提交的 Improvement Proposal 在 SmartAccess 的唯一入口。

12 项 check，顺序固定；语义拒绝是 ``ok: true`` 的业务结果（``status: rejected``），只有形状错误才是
``INVALID_ARGUMENT``（由调用方在 pydantic 解析时映射）。

```text
schema → source_system → artifact_exists → base_revision_current → mutation_ops_whitelisted
→ mutation_applied（含契约复验）→ safety_invariants → target_revision_recomputed
→ evidence_verifiable → risk_level_consistent → evaluation_requirements_known → persisted
```

这里没有模型调用、网络或设备 I/O：intake 只读工作区里的产物与证据。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from smartaccess.shared.contracts.anchors import AnchorsContract
from smartaccess.shared.contracts.capability import InstrumentCapability
from smartaccess.shared.contracts.evolution.proposal import (
    GATE_NAMES,
    METRIC_NAMES,
    MUTATION_OPS_BY_ARTIFACT,
    RISK_ORDER,
    EvidenceRef,
    ImprovementProposal,
)

from .mutations import (
    MutationError,
    RevalidatedArtifact,
    apply_mutation,
    check_invariants,
    effective_risk,
    revalidate,
)
from .store import ProposalStore, ProposalStoreError, StoredProposal

logger = logging.getLogger(__name__)

INTAKE_SCHEMA_VERSION = 1

CHECK_NAMES: tuple[str, ...] = (
    "schema",
    "source_system",
    "artifact_exists",
    "base_revision_current",
    "mutation_ops_whitelisted",
    "mutation_applied",
    "safety_invariants",
    "target_revision_recomputed",
    "evidence_verifiable",
    "risk_level_consistent",
    "evaluation_requirements_known",
    "persisted",
)


class ProposalConflict(Exception):
    """同 proposal_id 不同内容。"""

    def __init__(self, proposal_id: str, existing_target_revision: str | None) -> None:
        super().__init__(f"proposal '{proposal_id}' already exists with different content")
        self.proposal_id = proposal_id
        self.existing_target_revision = existing_target_revision


class ProposalUnavailable(Exception):
    """存储不可写。"""


@dataclass(frozen=True, slots=True)
class ArtifactSnapshot:
    """当前产物的快照：文档投影、revision 与复验所需的上下文。"""

    artifact_type: str
    artifact_id: str
    revision: str
    document: dict[str, Any]
    anchors: AnchorsContract | None = None
    capability: InstrumentCapability | None = None


class ArtifactResolver(Protocol):
    """按 (artifact_type, artifact_id) 解析当前产物。"""

    def resolve(self, artifact_type: str, artifact_id: str) -> ArtifactSnapshot | None: ...


class WorkspaceArtifactResolver:
    """从 ``RuntimeFacade`` 读取 anchors / workflow / parser 的当前版本。"""

    def __init__(
        self,
        facade: Any,
        *,
        capability_lookup: Callable[[str], InstrumentCapability | None] | None = None,
    ) -> None:
        self._facade = facade
        self._capability_lookup = capability_lookup

    def resolve(self, artifact_type: str, artifact_id: str) -> ArtifactSnapshot | None:
        if artifact_type == "anchor":
            profile = self._facade.get_instrument(artifact_id)
            if profile is None:
                return None
            return ArtifactSnapshot(
                "anchor",
                artifact_id,
                profile.content_revision,
                profile.model_dump(mode="json", exclude_none=True),
            )
        if artifact_type == "workflow":
            workflow = self._facade.get_workflow(artifact_id)
            if workflow is None:
                return None
            profile_id = workflow.metadata.anchor_profile or None
            anchors = self._facade.get_instrument(profile_id) if profile_id else None
            capability = (
                self._capability_lookup(profile_id)
                if profile_id and self._capability_lookup is not None
                else None
            )
            return ArtifactSnapshot(
                "workflow",
                artifact_id,
                workflow.content_revision,
                workflow.model_dump(mode="json", exclude_none=True),
                anchors=anchors,
                capability=capability,
            )
        if artifact_type == "parser":
            service = getattr(self._facade, "data_intelligence", None)
            registry = getattr(service, "registry", None) if service is not None else None
            if registry is None:
                return None
            from smartaccess.data_intelligence.parser_registry import (
                ParserError,
                parse_hint,
            )

            try:
                parser_id, version = parse_hint(artifact_id)
            except ParserError:
                return None
            spec = registry.get(parser_id, version)
            if spec is None:
                return None
            return ArtifactSnapshot(
                "parser",
                artifact_id,
                spec.config_hash,
                spec.model_dump(mode="json"),
            )
        return None


class EvidenceVerifier:
    """逐条验证证据引用：bundle 必须可校验，case 必须存在。"""

    def __init__(
        self,
        workspace_dir: str | Path,
        *,
        case_ids: Callable[[], frozenset[str]] | None = None,
    ) -> None:
        self._bundles = Path(workspace_dir) / "bundles"
        self._case_ids = case_ids or _harness_case_ids

    def verify(self, refs: Sequence[EvidenceRef]) -> list[tuple[str, str, dict[str, Any]]]:
        """返回 ``[(code, message, details)]``；为空表示全部可验证。"""

        from smartaccess.station.evidence import verify_evidence_bundle

        problems: list[tuple[str, str, dict[str, Any]]] = []
        known_cases = self._case_ids()
        for ref in refs:
            if ref.kind == "evidence_bundle":
                bundle_dir = self._bundles / ref.ref.removeprefix("sha256:")
                if not bundle_dir.is_dir():
                    problems.append(
                        (
                            "EVIDENCE_MISSING",
                            f"evidence bundle {ref.ref} is not available on this station",
                            {"kind": ref.kind, "ref": ref.ref},
                        )
                    )
                    continue
                verification = verify_evidence_bundle(bundle_dir)
                if not verification.ok:
                    problems.append(
                        (
                            "EVIDENCE_INVALID",
                            f"evidence bundle {ref.ref} failed integrity verification",
                            {"kind": ref.kind, "ref": ref.ref, "errors": list(verification.errors)},
                        )
                    )
            else:
                if ref.ref not in known_cases:
                    problems.append(
                        (
                            "EVIDENCE_MISSING",
                            f"eval case '{ref.ref}' does not exist on this station",
                            {"kind": ref.kind, "ref": ref.ref},
                        )
                    )
        return problems


def _harness_case_ids() -> frozenset[str]:
    from smartaccess.eval.runner import iter_case_paths
    from smartaccess.shared.contracts.eval_case import EvalCaseContract
    from smartaccess.shared.contracts.io import load_yaml_contract

    ids: set[str] = set()
    for path in iter_case_paths():
        try:
            ids.add(load_yaml_contract(path, EvalCaseContract).scenario.id)
        except Exception as exc:  # noqa: BLE001 - 坏 case 文件不应让 intake 崩溃
            logger.debug("skip unreadable eval case %s: %s", path, exc)
            continue
    return frozenset(ids)


@dataclass(frozen=True, slots=True)
class Check:
    """一项校验的结论。"""

    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class Issue:
    """一条机器可读的拒绝原因。"""

    code: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


@dataclass(frozen=True, slots=True)
class IntakeResult:
    """intake 结论：既是 MCP 响应，也是 ``validation.json`` 的内容。"""

    proposal_id: str
    status: str
    received_at: str
    artifact_type: str
    artifact_id: str
    base_revision: str
    target_revision: str | None
    effective_risk_level: str
    checks: tuple[Check, ...]
    issues: tuple[Issue, ...]
    duplicate: bool = False
    directory: Path | None = None

    @property
    def ok(self) -> bool:
        return self.status == "candidate"

    def to_response(self) -> dict[str, Any]:
        return {
            "schema_version": INTAKE_SCHEMA_VERSION,
            "proposal_id": self.proposal_id,
            "status": self.status,
            "received_at": self.received_at,
            "artifact_type": self.artifact_type,
            "artifact_id": self.artifact_id,
            "base_revision": self.base_revision,
            "target_revision": self.target_revision,
            "effective_risk_level": self.effective_risk_level,
            "checks": [check.to_dict() for check in self.checks],
            "issues": [issue.to_dict() for issue in self.issues],
            "duplicate": self.duplicate,
        }


class ProposalIntake:
    """Proposal 提交入口：幂等检查 → 12 项校验 → 落盘。"""

    def __init__(
        self,
        store: ProposalStore,
        resolver: ArtifactResolver,
        evidence: EvidenceVerifier,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._resolver = resolver
        self._evidence = evidence
        self._now = clock or (lambda: datetime.now(UTC))

    def submit(self, proposal: ImprovementProposal) -> IntakeResult:
        """校验并落盘一条提案。"""

        existing = self._store.load(proposal.proposal_id)
        if existing is not None:
            if existing.content_hash == proposal.content_hash:
                return _from_stored(existing, duplicate=True)
            raise ProposalConflict(
                proposal.proposal_id,
                existing.validation.get("target_revision"),
            )

        received_at = self._now().isoformat()
        checks: list[Check] = []
        issues: list[Issue] = []

        def record(name: str, passed: bool, detail: str, issue: Issue | None = None) -> None:
            checks.append(Check(name, passed, detail))
            if issue is not None:
                issues.append(issue)

        record("schema", True, "ImprovementProposal contract accepted")
        record(
            "source_system",
            proposal.source_system == "science_discovery",
            f"source_system={proposal.source_system}",
        )

        snapshot = self._resolver.resolve(proposal.artifact_type, proposal.artifact_id)
        if snapshot is None:
            record(
                "artifact_exists",
                False,
                f"{proposal.artifact_type} '{proposal.artifact_id}' is not available on this station",
                Issue(
                    "ARTIFACT_NOT_FOUND",
                    f"{proposal.artifact_type} '{proposal.artifact_id}' does not exist",
                    {"artifact_type": proposal.artifact_type, "artifact_id": proposal.artifact_id},
                ),
            )
        else:
            record("artifact_exists", True, f"current revision {snapshot.revision}")

        if snapshot is not None and snapshot.revision != proposal.base_revision:
            record(
                "base_revision_current",
                False,
                f"base {proposal.base_revision} != current {snapshot.revision}",
                Issue(
                    "STALE_BASE_REVISION",
                    "base_revision does not match the current artifact; rebase and resubmit with a new proposal_id",
                    {"base_revision": proposal.base_revision, "current_revision": snapshot.revision},
                ),
            )
        elif snapshot is not None:
            record("base_revision_current", True, proposal.base_revision)
        else:
            record("base_revision_current", False, "skipped: artifact not found")

        allowed_ops = MUTATION_OPS_BY_ARTIFACT.get(proposal.artifact_type, ())
        unknown_ops = [name for name in proposal.op_names() if name not in allowed_ops]
        record(
            "mutation_ops_whitelisted",
            not unknown_ops,
            (
                f"ops {proposal.op_names()} allowed on {proposal.artifact_type}"
                if not unknown_ops
                else f"ops not allowed on {proposal.artifact_type}: {unknown_ops}"
            ),
            Issue(
                "MUTATION_OP_NOT_ALLOWED",
                f"mutation ops {unknown_ops} are not allowed on artifact_type '{proposal.artifact_type}'",
                {"ops": unknown_ops, "allowed": list(allowed_ops)},
            )
            if unknown_ops
            else None,
        )

        outcome = None
        revalidated: RevalidatedArtifact | None = None
        if snapshot is not None and not unknown_ops and snapshot.revision == proposal.base_revision:
            try:
                outcome = apply_mutation(proposal.artifact_type, snapshot.document, proposal.mutation)
                revalidated = revalidate(
                    proposal.artifact_type,
                    outcome.candidate,
                    anchors=snapshot.anchors,
                    capability=snapshot.capability,
                )
                record("mutation_applied", True, f"{len(outcome.applied)} op(s) applied and revalidated")
            except MutationError as exc:
                raw_issues = exc.details.get("issues")
                detail = (
                    "; ".join(map(str, raw_issues))
                    if isinstance(raw_issues, list) and raw_issues
                    else str(exc)
                )
                record("mutation_applied", False, detail, Issue(exc.code, str(exc), exc.details))
        else:
            record("mutation_applied", False, "skipped: no fresh artifact or disallowed ops")

        if outcome is not None and snapshot is not None:
            violations = check_invariants(proposal.artifact_type, snapshot.document, outcome.candidate)
            record(
                "safety_invariants",
                not violations,
                "no invariant violated" if not violations else "; ".join(violations),
                Issue(
                    "SAFETY_INVARIANT_VIOLATED",
                    "mutation violates safety invariants",
                    {"violations": violations},
                )
                if violations
                else None,
            )
        else:
            record("safety_invariants", False, "skipped: mutation not applied")

        target_revision = revalidated.revision if revalidated is not None else None
        if revalidated is not None:
            mismatch = proposal.target_revision is not None and proposal.target_revision != target_revision
            record(
                "target_revision_recomputed",
                not mismatch,
                (
                    f"server target_revision {target_revision}"
                    if not mismatch
                    else f"hint {proposal.target_revision} != server {target_revision}"
                ),
                Issue(
                    "TARGET_REVISION_MISMATCH",
                    "target_revision hint does not match the server-side computation",
                    {"expected": target_revision, "provided": proposal.target_revision},
                )
                if mismatch
                else None,
            )
        else:
            record("target_revision_recomputed", False, "skipped: mutation not applied")

        evidence_problems = self._evidence.verify(proposal.evidence_refs)
        record(
            "evidence_verifiable",
            not evidence_problems,
            (
                f"{len(proposal.evidence_refs)} ref(s) verified"
                if not evidence_problems
                else "; ".join(problem[1] for problem in evidence_problems)
            ),
            *[Issue(code, message, details) for code, message, details in evidence_problems],
        )

        touched = outcome.touched_ids if outcome is not None else ()
        candidate_doc = outcome.candidate if outcome is not None else (snapshot.document if snapshot else {})
        effective = (
            effective_risk(
                proposal.artifact_type,
                candidate_doc,
                touched,
                anchors=snapshot.anchors if snapshot else None,
                capability=snapshot.capability if snapshot else None,
            )
            if snapshot is not None
            else "R1"
        )
        understated = RISK_ORDER.get(proposal.risk_level, 1) < RISK_ORDER.get(effective, 1)
        record(
            "risk_level_consistent",
            not understated,
            f"declared {proposal.risk_level}, effective {effective}",
            Issue(
                "RISK_LEVEL_UNDERSTATED",
                f"declared risk_level {proposal.risk_level} is below the effective {effective}",
                {"declared": proposal.risk_level, "effective": effective},
            )
            if understated
            else None,
        )

        requirements = proposal.evaluation_requirements
        unknown_metrics = [name for name in requirements.metrics if name not in METRIC_NAMES]
        unknown_gates = [name for name in requirements.safety_gates if name not in GATE_NAMES]
        record(
            "evaluation_requirements_known",
            not unknown_metrics and not unknown_gates,
            (
                f"metrics {list(requirements.metrics)}, gates {list(requirements.safety_gates)}"
                if not unknown_metrics and not unknown_gates
                else f"unknown metrics {unknown_metrics}, gates {unknown_gates}"
            ),
            Issue(
                "EVALUATION_REQUIREMENTS_UNKNOWN",
                "unknown metric or gate names",
                {"metrics": unknown_metrics, "gates": unknown_gates},
            )
            if unknown_metrics or unknown_gates
            else None,
        )

        status = "candidate" if not issues else "rejected"
        result = IntakeResult(
            proposal_id=proposal.proposal_id,
            status=status,
            received_at=received_at,
            artifact_type=proposal.artifact_type,
            artifact_id=proposal.artifact_id,
            base_revision=proposal.base_revision,
            target_revision=target_revision,
            effective_risk_level=effective,
            checks=tuple(checks),
            issues=tuple(issues),
        )
        proposal_record = {
            "schema_version": INTAKE_SCHEMA_VERSION,
            "content_hash": proposal.content_hash,
            "proposal": proposal.model_dump(mode="json"),
        }
        validation_record = result.to_response()
        try:
            directory = self._store.save(proposal.proposal_id, proposal_record, validation_record)
        except ProposalStoreError as exc:
            raise ProposalUnavailable(str(exc)) from exc
        checks.append(Check("persisted", True, str(directory)))
        return replace(result, checks=tuple(checks), directory=directory)


def _from_stored(stored: StoredProposal, *, duplicate: bool) -> IntakeResult:
    """把已落盘结论还原为响应（幂等重试路径）。"""

    validation = stored.validation
    checks = tuple(
        Check(str(item.get("name")), bool(item.get("passed")), str(item.get("detail") or ""))
        for item in validation.get("checks") or []
    )
    issues = tuple(
        Issue(str(item.get("code")), str(item.get("message")), dict(item.get("details") or {}))
        for item in validation.get("issues") or []
    )
    return IntakeResult(
        proposal_id=stored.proposal_id,
        status=str(validation.get("status") or ""),
        received_at=str(validation.get("received_at") or ""),
        artifact_type=str(validation.get("artifact_type") or ""),
        artifact_id=str(validation.get("artifact_id") or ""),
        base_revision=str(validation.get("base_revision") or ""),
        target_revision=validation.get("target_revision"),
        effective_risk_level=str(validation.get("effective_risk_level") or "R1"),
        checks=checks,
        issues=issues,
        duplicate=duplicate,
        directory=stored.directory,
    )

