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

__all__ = [
    "CHECK_NAMES",
    "ArtifactResolver",
    "ArtifactSnapshot",
    "Check",
    "EvidenceVerifier",
    "IntakeResult",
    "Issue",
    "MutationError",
    "MutationOutcome",
    "ProposalConflict",
    "ProposalIntake",
    "ProposalStore",
    "ProposalStoreError",
    "ProposalUnavailable",
    "RevalidatedArtifact",
    "StoredProposal",
    "WorkspaceArtifactResolver",
    "apply_mutation",
    "check_invariants",
    "effective_risk",
    "revalidate",
]
