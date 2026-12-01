"""Evolution 生命周期：一条 Improvement Proposal 在 SmartAccess 内的状态。

```text
candidate ──(评测 PASS)──► validated ──(人工批准)──► approved ──► canary ──► active ──► rolled_back
   │                                                                 └──────────► superseded
   └──(校验 / 评测 / 审批 任一拒绝)──► rejected
```

硬规则：``candidate`` / ``validated`` 不能直接 ``active``；``approved`` 不能跳过 ``canary``；
``rejected`` 不可复活（需新 ``proposal_id``）；所有迁移写审计。
v1.5.0 只实现 ``→ candidate | rejected``（提交时同步）。
"""

from __future__ import annotations

from typing import Literal

EvolutionStatus = Literal[
    "candidate",
    "rejected",
    "validated",
    "approved",
    "canary",
    "active",
    "rolled_back",
    "superseded",
]
EVOLUTION_STATUSES: tuple[str, ...] = (
    "candidate",
    "rejected",
    "validated",
    "approved",
    "canary",
    "active",
    "rolled_back",
    "superseded",
)

#: 提交时同步可达的两个状态。
INTAKE_STATUSES: tuple[str, ...] = ("candidate", "rejected")

#: 终态：不再迁移。
TERMINAL_STATUSES: frozenset[str] = frozenset({"rejected", "rolled_back", "superseded"})

#: 允许的迁移表；M3-6 状态机据此执行，测试据此断言非法迁移。
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "candidate": frozenset({"validated", "rejected", "superseded"}),
    "validated": frozenset({"approved", "rejected", "superseded"}),
    "approved": frozenset({"canary", "rejected"}),
    "canary": frozenset({"active", "rolled_back"}),
    "active": frozenset({"rolled_back", "superseded"}),
    "rejected": frozenset(),
    "rolled_back": frozenset(),
    "superseded": frozenset(),
}


def can_transition(source: str, target: str) -> bool:
    """判断一次状态迁移是否合法。"""

    return target in ALLOWED_TRANSITIONS.get(source, frozenset())

