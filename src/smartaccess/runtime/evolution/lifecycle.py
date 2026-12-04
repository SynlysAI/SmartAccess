"""审批与生命周期状态机：``candidate → validated → approved → canary → active``，以及
``rejected / rolled_back / superseded`` 三个终态。

唯一真相源是契约里的 ``ALLOWED_TRANSITIONS``（``can_transition``）；这里只加前置条件与审计：

- ``→ validated``：评测 ``PASS``；或 ``REQUIRES_HUMAN_REVIEW`` 且带理由（人工越权判定，审计标明）；
  ``FAIL`` / ``INSUFFICIENT_EVIDENCE`` / 未评测一律拒绝。
- ``→ approved``：必须有人（``actor``）；有效风险 ≥ R2 另需 ``confirmed_high_risk``（界面二次确认）。
- ``→ canary`` / ``→ rolled_back``：带副作用，委托 ``rollout`` 钩子；钩子失败则不迁移。
- ``rejected`` 不可复活；所有迁移追加写 ``lifecycle.jsonl``，``validation.json`` 永不改写。
"""

from __future__ import annotations

import getpass
import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from smartaccess.shared.contracts.evolution import RISK_ORDER, can_transition

from .store import ProposalStore

logger = logging.getLogger(__name__)

LIFECYCLE_FILE = "lifecycle.jsonl"
LIFECYCLE_SCHEMA_VERSION = 1


class LifecycleError(Exception):
    """状态迁移被拒绝（机器可读 ``code``）。"""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})


@dataclass(frozen=True, slots=True)
class LifecycleRecord:
    """一次合法迁移的审计记录。"""

    proposal_id: str
    from_status: str
    to_status: str
    at: str
    actor: str
    reason: str = ""
    evaluation_sha256: str | None = None
    effective_risk_level: str = "R1"
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class LifecycleManager:
    """提案生命周期：前置条件校验 + 副作用钩子 + 追加式审计。"""

    def __init__(
        self,
        store: ProposalStore,
        *,
        evaluation_load: Callable[[str], Any],
        rollout: Any | None = None,
        clock: Callable[[], datetime] | None = None,
        actor: Callable[[], str] | None = None,
    ) -> None:
        self._store = store
        self._evaluation_load = evaluation_load
        self._rollout = rollout
        self._now = clock or (lambda: datetime.now(UTC))
        self._actor = actor or (lambda: f"local:{getpass.getuser()}")

    # ------------------------------------------------------------------ queries
    def status(self, proposal_id: str) -> str | None:
        """当前状态：最后一次迁移的目标；没有迁移则取 intake 结论。"""

        stored = self._store.load(proposal_id)
        if stored is None:
            return None
        records = self.history(proposal_id)
        return records[-1].to_status if records else stored.status

    def history(self, proposal_id: str) -> list[LifecycleRecord]:
        """按追加顺序返回审计记录；损坏行跳过。"""

        try:
            path = self._store.directory(proposal_id) / LIFECYCLE_FILE
        except Exception:  # noqa: BLE001 - 非法 id
            return []
        if not path.is_file():
            return []
        records: list[LifecycleRecord] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
                records.append(
                    LifecycleRecord(
                        proposal_id=str(payload["proposal_id"]),
                        from_status=str(payload["from_status"]),
                        to_status=str(payload["to_status"]),
                        at=str(payload.get("at") or ""),
                        actor=str(payload.get("actor") or ""),
                        reason=str(payload.get("reason") or ""),
                        evaluation_sha256=payload.get("evaluation_sha256"),
                        effective_risk_level=str(payload.get("effective_risk_level") or "R1"),
                        details=dict(payload.get("details") or {}),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
        return records

    # ------------------------------------------------------------------ transition
    def transition(
        self,
        proposal_id: str,
        target: str,
        *,
        actor: str | None = None,
        reason: str = "",
        confirmed_high_risk: bool = False,
    ) -> LifecycleRecord:
        """执行一次迁移；任何前置条件不满足都抛 ``LifecycleError``，不产生记录。"""

        stored = self._store.load(proposal_id)
        if stored is None:
            raise LifecycleError("NOT_FOUND", f"proposal '{proposal_id}' is not stored")
        current = self.status(proposal_id) or stored.status
        if not can_transition(current, target):
            raise LifecycleError(
                "INVALID_TRANSITION",
                f"cannot move {current} → {target}",
                {"from": current, "to": target},
            )
        who = actor or self._actor()
        effective_risk = str(stored.validation.get("effective_risk_level") or "R1")
        evaluation_sha: str | None = None
        details: dict[str, Any] = {}

        if target == "validated":
            run = self._evaluation_load(proposal_id)
            if run is None or run.status != "done" or run.result is None:
                raise LifecycleError(
                    "EVALUATION_REQUIRED",
                    "a finished evaluation is required before validation",
                    {"evaluation_status": getattr(run, "status", None)},
                )
            decision = run.decision
            if decision == "PASS":
                pass
            elif decision == "REQUIRES_HUMAN_REVIEW":
                if not reason.strip():
                    raise LifecycleError(
                        "HUMAN_OVERRIDE_REASON_REQUIRED",
                        "REQUIRES_HUMAN_REVIEW needs a non-empty reason to be validated by a human",
                    )
                details["human_override"] = True
            else:
                raise LifecycleError(
                    "EVALUATION_NOT_PASSED",
                    f"decision is {decision}; only PASS or human-reviewed proposals can be validated",
                    {"decision": decision},
                )
            evaluation_sha = self._evaluation_sha256(proposal_id)
        elif target == "approved":
            if not who.strip():
                raise LifecycleError("ACTOR_REQUIRED", "approval needs an actor")
            if RISK_ORDER.get(effective_risk, 1) >= RISK_ORDER["R2"] and not confirmed_high_risk:
                raise LifecycleError(
                    "HIGH_RISK_CONFIRMATION_REQUIRED",
                    f"effective risk {effective_risk} requires explicit confirmation",
                    {"effective_risk_level": effective_risk},
                )
        elif target == "rejected":
            if not reason.strip():
                raise LifecycleError("REASON_REQUIRED", "rejection needs a reason")
        elif target == "canary":
            self._call_rollout("start_canary", proposal_id, actor=who, reason=reason)
        elif target == "rolled_back":
            if not reason.strip():
                raise LifecycleError("REASON_REQUIRED", "rollback needs a reason")
            self._call_rollout("rollback", proposal_id, actor=who, reason=reason)
        elif target == "active":
            raise LifecycleError(
                "AUTOMATIC_ONLY",
                "canary → active is driven by the rollout monitor, not by manual transition",
            )

        record = self.append(
            proposal_id,
            current,
            target,
            actor=who,
            reason=reason,
            evaluation_sha256=evaluation_sha,
            effective_risk_level=effective_risk,
            details=details,
        )
        logger.info("proposal %s moved %s → %s by %s", proposal_id, current, target, who)
        if target == "canary":
            self._settle_rollout(proposal_id)
        return record

    def _settle_rollout(self, proposal_id: str) -> None:
        """parser 灰度在 ``→ canary`` 审计落盘后立即做激活校验；``settle`` 自己写 ``→ active / rolled_back`` 审计。

        anchor / workflow 的 ``settle`` 是空操作（由运行事件监控器驱动）。迁移已经落审计，校验异常只能
        暴露在灰度状态里，不能再往回滚审计。
        """

        settle = getattr(self._rollout, "settle", None)
        if not callable(settle):
            return
        try:
            settle(proposal_id)
        except Exception:  # noqa: BLE001 - 见 docstring
            logger.exception("rollout settle failed for %s", proposal_id)

    def append(
        self,
        proposal_id: str,
        from_status: str,
        to_status: str,
        *,
        actor: str,
        reason: str = "",
        evaluation_sha256: str | None = None,
        effective_risk_level: str = "R1",
        details: dict[str, Any] | None = None,
    ) -> LifecycleRecord:
        """追加一条审计记录（供 rollout 监控器写 canary → active / rolled_back）。"""

        record = LifecycleRecord(
            proposal_id=proposal_id,
            from_status=from_status,
            to_status=to_status,
            at=self._now().isoformat(),
            actor=actor,
            reason=reason,
            evaluation_sha256=evaluation_sha256,
            effective_risk_level=effective_risk_level,
            details=dict(details or {}),
        )
        directory = self._store.directory(proposal_id)
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / LIFECYCLE_FILE).open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    {"schema_version": LIFECYCLE_SCHEMA_VERSION, **record.to_dict()},
                    ensure_ascii=False,
                )
                + "\n"
            )
        return record

    # ------------------------------------------------------------------ helpers
    def _call_rollout(self, method: str, proposal_id: str, *, actor: str, reason: str) -> None:
        if self._rollout is None:
            raise LifecycleError(
                "ROLLOUT_UNAVAILABLE",
                f"{method} requires a rollout manager on this station",
            )
        getattr(self._rollout, method)(proposal_id, actor=actor, reason=reason)

    def _evaluation_sha256(self, proposal_id: str) -> str | None:
        try:
            path = self._store.directory(proposal_id) / "evaluation.json"
        except Exception:  # noqa: BLE001
            return None
        if not path.is_file():
            return None
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
