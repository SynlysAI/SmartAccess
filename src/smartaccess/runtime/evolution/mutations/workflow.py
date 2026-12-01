"""workflow 类 op：只调已有步骤的观测 / 等待参数，不增删重排步骤、不改动作。"""

from __future__ import annotations

from typing import Any

from .errors import MutationError


def apply_workflow_op(document: dict[str, Any], op: Any) -> str:
    """把一条 workflow op 应用到文档上，返回被触碰的 step_id。"""

    step = _find_step(document, str(op.step_id))
    name = str(op.op)
    if name == "set_expected_text":
        step["expected_text"] = op.expected_text
    elif name == "set_match_mode":
        step["match_mode"] = str(op.match_mode)
    elif name == "set_timeout_seconds":
        step["timeout_seconds"] = float(op.timeout_seconds)
    elif name == "set_wait_seconds":
        step["wait_seconds"] = float(op.wait_seconds)
    elif name == "set_poll_interval_seconds":
        step["poll_interval_seconds"] = float(op.poll_interval_seconds)
    else:  # pragma: no cover - dispatch 已经过白名单
        raise MutationError("MUTATION_OP_NOT_ALLOWED", f"op '{name}' is not a workflow op")
    return str(op.step_id)


def _find_step(document: dict[str, Any], step_id: str) -> dict[str, Any]:
    for item in document.get("steps") or []:
        if isinstance(item, dict) and str(item.get("id")) == step_id:
            return item
    raise MutationError(
        "MUTATION_TARGET_NOT_FOUND",
        f"step '{step_id}' does not exist in this workflow",
        {"step_id": step_id},
    )

