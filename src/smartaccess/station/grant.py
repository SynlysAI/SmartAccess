"""Execution Grant 的签发与验签。

签名格式 ``HS256:<jwt>``：JWT 的 claims 就是 ``ExecutionGrant.claims()``，
密钥通过环境变量 ``SMARTACCESS_GRANT_SECRET`` 与 SpecLabOS 带外共享。

验签顺序固定为：签名 → 有效期 → 设备 → revision → 参数 → 作用域。
顺序本身就是安全策略：先证明凭据没被伪造，再谈它授权了什么。
任一步失败都返回 ``GrantDecision(ok=False)``，调用方据此拒绝执行且不产生部分执行。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import jwt

from smartaccess.shared.contracts.grant import (
    GRANT_SIGNATURE_PREFIX,
    ExecutionGrant,
    ParameterRange,
)

VERIFY_STEPS: tuple[str, ...] = (
    "signature",
    "validity",
    "instrument",
    "revision",
    "parameters",
    "scope",
)


@dataclass(frozen=True, slots=True)
class GrantDecision:
    """验签结果。"""

    ok: bool
    message: str = ""
    step: str | None = None
    code: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


def issue_grant(grant: ExecutionGrant, *, secret: str) -> ExecutionGrant:
    """为一份未签名凭据签名。

    Args:
        grant: 待签名的凭据（``signature`` 可为空）。
        secret: HS256 密钥。

    Returns:
        带 ``HS256:`` 签名的凭据副本。
    """

    token = jwt.encode(grant.claims(), secret, algorithm="HS256")
    return grant.model_copy(update={"signature": GRANT_SIGNATURE_PREFIX + token})


def verify_grant(
    grant: ExecutionGrant,
    *,
    secret: str,
    now: datetime,
    instrument_id: str,
    workflow_revision: str,
    parameters: Mapping[str, Mapping[str, Any]] | None = None,
    scope: str = "execute",
) -> GrantDecision:
    """按固定顺序校验凭据是否授权本次执行。

    Args:
        grant: 待校验凭据。
        secret: HS256 密钥。
        now: 当前时间（便于测试注入）。
        instrument_id: 本次执行的目标设备。
        workflow_revision: 本次执行的工作流内容哈希。
        parameters: 以步骤 ID 为键的实际参数值，用于对照授权范围。
        scope: 本次执行需要的作用域。

    Returns:
        验签结果；失败时 ``step`` 指出卡在哪一步。
    """

    signature = grant.signature or ""
    if not signature.startswith(GRANT_SIGNATURE_PREFIX):
        return GrantDecision(
            ok=False,
            step="signature",
            code="PERMISSION_DENIED",
            message=f"grant signature must use the {GRANT_SIGNATURE_PREFIX} scheme",
        )
    try:
        claims = jwt.decode(
            signature[len(GRANT_SIGNATURE_PREFIX) :],
            secret,
            algorithms=["HS256"],
            options={
                "verify_exp": False,
                "verify_iat": False,
                "verify_nbf": False,
                "require": [],
            },
        )
    except jwt.PyJWTError as exc:
        return GrantDecision(
            ok=False,
            step="signature",
            code="PERMISSION_DENIED",
            message=f"invalid grant signature: {exc.__class__.__name__}",
        )
    if claims != grant.claims():
        return GrantDecision(
            ok=False,
            step="signature",
            code="PERMISSION_DENIED",
            message="grant fields do not match the signed claims (grant was modified)",
        )

    now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    if now < grant.issued_at:
        return GrantDecision(
            ok=False,
            step="validity",
            code="PERMISSION_DENIED",
            message="grant is not yet valid",
            details={"issued_at": grant.issued_at.isoformat(), "now": now.isoformat()},
        )
    if now > grant.expires_at:
        return GrantDecision(
            ok=False,
            step="validity",
            code="PERMISSION_DENIED",
            message="grant expired",
            details={"expires_at": grant.expires_at.isoformat(), "now": now.isoformat()},
        )

    if grant.instrument_id != instrument_id:
        return GrantDecision(
            ok=False,
            step="instrument",
            code="PERMISSION_DENIED",
            message="grant is for a different instrument",
            details={"grant_instrument_id": grant.instrument_id, "instrument_id": instrument_id},
        )

    if grant.workflow_revision != workflow_revision:
        return GrantDecision(
            ok=False,
            step="revision",
            code="PERMISSION_DENIED",
            message="grant authorizes a different workflow revision",
            details={
                "grant_workflow_revision": grant.workflow_revision,
                "workflow_revision": workflow_revision,
            },
        )

    for step_id, values in (parameters or {}).items():
        for name, value in values.items():
            # 限定键 "<step_id>.<name>" 优先，裸参数名对其同名参数一律生效。
            range_ = grant.parameters.get(f"{step_id}.{name}") or grant.parameters.get(name)
            if range_ is None:
                continue
            problem = _check_range(range_, value)
            if problem:
                return GrantDecision(
                    ok=False,
                    step="parameters",
                    code="PERMISSION_DENIED",
                    message=f"step '{step_id}': parameter '{name}' {problem}",
                    details={"step_id": step_id, "parameter": name, "value": value},
                )

    if scope not in grant.scope:
        return GrantDecision(
            ok=False,
            step="scope",
            code="PERMISSION_DENIED",
            message=f"grant does not include scope '{scope}'",
            details={"required_scope": scope, "grant_scopes": list(grant.scope)},
        )
    return GrantDecision(ok=True, message="grant verified")


def _check_range(range_: ParameterRange, value: Any) -> str | None:
    """返回值超出授权范围的描述；在范围内返回 None。

    授权只约束**取值范围**，不负责类型校验（那是 capability 的职责，且在
    ``prepare_run`` 里先于验签执行）。因此数值范围只作用于数值（含数值字符串），
    非数值不受数值范围约束；``allowed`` 对所有类型生效。
    """

    if range_.allowed is not None and str(value) not in range_.allowed:
        return f"{value!r} is not an allowed value {range_.allowed}"
    if range_.min is None and range_.max is None:
        return None
    number = _as_number(value)
    if number is None:
        return None
    if range_.min is not None and number < range_.min:
        return f"{number:g} is below the granted minimum {range_.min:g}"
    if range_.max is not None and number > range_.max:
        return f"{number:g} exceeds the granted maximum {range_.max:g}"
    return None


def _as_number(value: Any) -> float | None:
    """把数值或数值字符串转成 float；布尔与其他类型返回 None。"""

    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None
