"""mutation 层的错误类型（独立模块，避免包内循环导入）。"""

from __future__ import annotations

from typing import Any


class MutationError(Exception):
    """mutation 不能应用；``code`` 是稳定的机器可读原因。"""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})
