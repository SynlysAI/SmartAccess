"""`execution_grant` 的契约模型。

Execution Grant 是 SpecLabOS 签发的短时执行凭据，回答四个问题：
谁批准、对哪台设备、用哪个 workflow revision、参数允许什么范围。

签发与验签逻辑不在契约层（见 ``smartaccess.station.grant``）；这里只定义
被签名的字段投影 ``claims()``，保证两侧对「签了什么」的理解一致。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import Field, model_validator

from .base import ContractModel, FlexibleContractModel, NonEmptyStr
from .revision import is_revision

GRANT_SIGNATURE_PREFIX = "HS256:"


class ParameterRange(FlexibleContractModel):
    """授权允许的参数取值范围。"""

    min: float | None = Field(default=None)
    max: float | None = Field(default=None)
    allowed: list[str] | None = None

    @model_validator(mode="after")
    def _check_bounds(self) -> "ParameterRange":
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"parameter range min {self.min} > max {self.max}")
        return self


class ExecutionGrant(ContractModel):
    """一次真实执行的授权凭据。"""

    grant_id: NonEmptyStr
    subject: NonEmptyStr
    instrument_id: NonEmptyStr
    workflow_revision: str
    # 键既可以是裸参数名（对同名参数一律生效），也可以是 "<step_id>.<name>"（只约束该步骤）。
    parameters: dict[str, ParameterRange] = Field(default_factory=dict)
    scope: list[str] = Field(default_factory=lambda: ["execute"])
    issued_at: datetime
    expires_at: datetime
    approver: NonEmptyStr
    signature: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "ExecutionGrant":
        if not is_revision(self.workflow_revision):
            raise ValueError(
                "workflow_revision must be a sha256:<64 hex> content revision"
            )
        if not self.scope:
            raise ValueError("scope must not be empty")
        if self.issued_at.tzinfo is None:
            self.issued_at = self.issued_at.replace(tzinfo=timezone.utc)
        if self.expires_at.tzinfo is None:
            self.expires_at = self.expires_at.replace(tzinfo=timezone.utc)
        if self.expires_at <= self.issued_at:
            raise ValueError("expires_at must be later than issued_at")
        return self

    def claims(self) -> dict[str, Any]:
        """返回被签名的字段投影（JWT claims）。

        时间字段按 JWT 规范取整到秒；``signature`` 本身不参与。
        """

        return {
            "grant_id": self.grant_id,
            "subject": self.subject,
            "instrument_id": self.instrument_id,
            "workflow_revision": self.workflow_revision,
            "parameters": {
                name: range_.model_dump(mode="json", exclude_none=True)
                for name, range_ in self.parameters.items()
            },
            "scope": list(self.scope),
            "approver": self.approver,
            "iat": int(self.issued_at.timestamp()),
            "exp": int(self.expires_at.timestamp()),
        }
