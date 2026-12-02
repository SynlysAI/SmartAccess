"""Edge Evolution Runtime：Proposal 校验、确定性 mutation、Edge Evaluation、生命周期与安全。

不是 RSI Intelligence：这里不生成候选、不调用模型、不搜索策略；候选只来自 ScienceDiscovery 的
Improvement Proposal。v1.5.0 落地 intake（``proposals`` / ``store`` / ``mutations``）；
评测（``evaluation``）、用例（``cases``）、状态机（``lifecycle``）与灰度（``rollout``）随 M3 推进。
"""

from .mutations import (
    MutationError,
    MutationOutcome,
    RevalidatedArtifact,
    apply_mutation,
    check_invariants,
    effective_risk,
    revalidate,
)
from .cases import (
    CaseError,
    FrozenCase,
    case_directory,
    cases_root,
    dataset_revision,
    default_case_id,
    freeze_case_from_session,
    iter_case_dirs,
    load_case,
    load_cases,
)
from .proposals import (
    CHECK_NAMES,
    ArtifactResolver,
    ArtifactSnapshot,
    Check,
    EvidenceVerifier,
    IntakeResult,
    Issue,
    ProposalConflict,
    ProposalIntake,
    ProposalUnavailable,
    WorkspaceArtifactResolver,
)
from .store import ProposalStore, ProposalStoreError, StoredProposal
from .evaluation import (
    CONSTRAINTS,
    SCORECARD_ID,
    CaseEvaluator,
    CaseMeasure,
    CaseSpec,
    EvaluationEngine,
    EvaluationRun,
    ProposalNotFound,
    SignTest,
    aggregate,
    freeze_hash,
    normalize,
    paired_sign_test,
)
from .evaluation.queue import EvaluationQueue
from .lifecycle import LIFECYCLE_FILE, LifecycleError, LifecycleManager, LifecycleRecord
from .rollout import CANARY_MIN_RUNS, RolloutError, RolloutManager, RolloutState
from .service import EvolutionService, ProposalView

__all__ = [
    "CHECK_NAMES",
    "CANARY_MIN_RUNS",
    "ArtifactResolver",
    "ArtifactSnapshot",
    "CONSTRAINTS",
    "CaseError",
    "CaseEvaluator",
    "CaseMeasure",
    "CaseSpec",
    "Check",
    "EvidenceVerifier",
    "EvaluationEngine",
    "EvaluationQueue",
    "EvaluationRun",
    "EvolutionService",
    "LIFECYCLE_FILE",
    "LifecycleError",
    "LifecycleManager",
    "LifecycleRecord",
    "IntakeResult",
    "Issue",
    "FrozenCase",
    "MutationError",
    "MutationOutcome",
    "ProposalConflict",
    "ProposalIntake",
    "ProposalStore",
    "ProposalStoreError",
    "ProposalUnavailable",
    "ProposalNotFound",
    "ProposalView",
    "RevalidatedArtifact",
    "RolloutError",
    "RolloutManager",
    "RolloutState",
    "SCORECARD_ID",
    "SignTest",
    "StoredProposal",
    "WorkspaceArtifactResolver",
    "aggregate",
    "apply_mutation",
    "case_directory",
    "cases_root",
    "check_invariants",
    "dataset_revision",
    "default_case_id",
    "effective_risk",
    "freeze_hash",
    "freeze_case_from_session",
    "iter_case_dirs",
    "load_case",
    "load_cases",
    "normalize",
    "paired_sign_test",
    "revalidate",
]
