"""QC 闸门（M2-4）。

两层检查：

1. **结构**：输出必须过引擎输出模型（pydantic，等价于发布的 JSON Schema）；
   结构不过，后面的业务规则没有意义，直接 ``fail``。
2. **业务**：由引擎自己声明（有限值、点数、强度范围、x 单调、峰存在性……），
   每条规则有自己的严重级（``pass`` / ``warn`` / ``fail``）。

QC 结论只是数据质量的事实，**不阻塞入库**：原始文件一旦入库就只读，
解析失败或 QC 不过的资产照样留在账本里，状态写在 manifest 的 ``derived[].qc``。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from smartaccess.data_intelligence.parser_registry import ParserSpec
from smartaccess.data_intelligence.parsers import engine_for
from smartaccess.data_intelligence.parsers.base import QcCheck, QcStatus

_ORDER: dict[str, int] = {"pass": 0, "warn": 1, "fail": 2}


@dataclass(frozen=True, slots=True)
class QcReport:
    """一次解析的 QC 报告。"""

    status: QcStatus
    checks: tuple[QcCheck, ...]

    @property
    def warnings(self) -> list[str]:
        return [check.message for check in self.checks if check.status == "warn"]

    @property
    def failures(self) -> list[str]:
        return [check.message for check in self.checks if check.status == "fail"]

    def to_dict(self) -> dict[str, Any]:
        """返回 JSON 安全的投影。"""

        return {
            "status": self.status,
            "checks": [check.to_dict() for check in self.checks],
            "warnings": self.warnings,
            "failures": self.failures,
        }


def worst_status(statuses: list[str]) -> QcStatus:
    """取最严重的状态。"""

    return max(statuses, key=lambda status: _ORDER[status]) if statuses else "pass"


def run_qc(output: Mapping[str, Any], *, spec: ParserSpec) -> QcReport:
    """对一份解析输出跑结构校验与业务规则。

    Args:
        output: 引擎产出的输出字典（已补 ``parser`` / ``config_hash``）。
        spec: 产生它的 parser 版本。

    Returns:
        QC 报告；结构失败时只含 ``schema`` 一条检查。
    """

    engine = engine_for(spec.kind)
    checks: list[QcCheck] = []
    try:
        model = engine.output_model.model_validate(dict(output))
    except ValidationError as exc:
        errors = [
            f"{'.'.join(str(part) for part in item['loc']) or '<root>'}: {item['msg']}"
            for item in exc.errors(include_url=False)
        ]
        checks.append(
            QcCheck("schema", "fail", f"output does not match {spec.schema_ref}", {"errors": errors})
        )
        return QcReport("fail", tuple(checks))

    checks.append(QcCheck("schema", "pass", f"output matches {spec.schema_ref}"))
    config = engine.config_model.model_validate(spec.config)
    checks.extend(engine.qc_rules(config, model))
    return QcReport(worst_status([check.status for check in checks]), tuple(checks))
