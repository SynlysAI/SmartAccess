"""Edge Evaluation：离线、确定性、可复现的候选评测（Scorecard + 配对符号检验 + 评测引擎）。

这里没有模型调用、网络或设备 I/O；候选只来自已通过 intake 的 Proposal，评测在 stub 站点上以
``shadow_dry_run`` 重放用例。评测结论是**工程验证**，不是科研推理——AI Agent 侧据此决定下一轮。
"""

from .acceptance import SignTest, paired_sign_test
from .engine import (
    EVALUATION_STATUSES,
    CaseEvaluator,
    CaseMeasure,
    CaseSpec,
    EvaluationEngine,
    EvaluationRun,
    ProposalNotFound,
)
from .scorecard import (
    CONSTRAINTS,
    MINIMIZE,
    SCORECARD_ID,
    WEIGHTS,
    aggregate,
    freeze_hash,
    normalize,
    scorecard_document,
)

__all__ = [
    "CONSTRAINTS",
    "EVALUATION_STATUSES",
    "MINIMIZE",
    "SCORECARD_ID",
    "WEIGHTS",
    "CaseEvaluator",
    "CaseMeasure",
    "CaseSpec",
    "EvaluationEngine",
    "EvaluationRun",
    "ProposalNotFound",
    "SignTest",
    "aggregate",
    "freeze_hash",
    "normalize",
    "paired_sign_test",
    "scorecard_document",
]
