"""parser 引擎的公共类型。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel

QcStatus = Literal["pass", "warn", "fail"]


class ParseError(ValueError):
    """引擎级解析失败：文件本身不符合 parser 的预期。"""

    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})


@dataclass(frozen=True, slots=True)
class QcCheck:
    """一条 QC 检查。"""

    id: str
    status: QcStatus
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """返回 JSON 安全的投影。"""

        return {
            "id": self.id,
            "status": self.status,
            "message": self.message,
            "details": dict(self.details),
        }


class Engine(NamedTuple):
    """一种数据格式的解析引擎。"""

    kind: str
    config_model: type[BaseModel]
    output_model: type[BaseModel]
    schema_ref: str
    parse: Callable[[bytes, BaseModel], dict[str, Any]]
    # 业务规则：给定配置与已过 schema 校验的输出模型，返回若干检查项。
    qc_rules: Callable[[BaseModel, BaseModel], list[QcCheck]]
