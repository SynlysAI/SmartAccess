"""parser 类 op：只改 ``config`` 里的已有键；引擎、版本、schema 一律不可变。"""

from __future__ import annotations

from typing import Any

from .errors import MutationError


def apply_parser_op(document: dict[str, Any], op: Any) -> str:
    """把一条 parser op 应用到文档上，返回 ``<parser_id>@<version>#<path>``。"""

    name = str(op.op)
    if name != "set_config":  # pragma: no cover - dispatch 已经过白名单
        raise MutationError("MUTATION_OP_NOT_ALLOWED", f"op '{name}' is not a parser op")
    config = document.get("config")
    if not isinstance(config, dict):
        raise MutationError(
            "MUTATION_TARGET_NOT_FOUND",
            "parser spec has no config object",
            {"parser": f"{document.get('id')}@{document.get('version')}"},
        )
    parts = str(op.path).split(".")
    node = config
    for key in parts[:-1]:
        child = node.get(key)
        if not isinstance(child, dict):
            raise MutationError(
                "MUTATION_TARGET_NOT_FOUND",
                f"config path '{op.path}' does not address an existing object",
                {"path": str(op.path)},
            )
        node = child
    leaf = parts[-1]
    if leaf not in node:
        raise MutationError(
            "MUTATION_TARGET_NOT_FOUND",
            f"config key '{op.path}' does not exist; proposals may only retune existing keys",
            {"path": str(op.path)},
        )
    node[leaf] = op.value
    return f"{document.get('id')}@{document.get('version')}#{op.path}"

