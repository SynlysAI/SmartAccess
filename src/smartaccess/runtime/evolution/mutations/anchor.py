"""anchor 类 op：只调观测区 / 动作区 / 定位方式 / 风险级，不增删锚点。

``AnchorsContract`` 把同一批锚点同时保存在顶层 ``anchors`` 和 ``views[].anchors`` 里
（加载器只在一边为空时同步），运行时按 ``views`` 取锚点。所以 op 必须**同时**应用到
两处所有同 ID 的出现，否则候选的 ``content_revision`` 变了、运行时读到的却还是旧区域。
"""

from __future__ import annotations

from typing import Any

from smartaccess.shared.contracts.evolution.proposal import RISK_ORDER

from .errors import MutationError


def apply_anchor_op(document: dict[str, Any], op: Any) -> str:
    """把一条 anchor op 应用到文档上，返回被触碰的 anchor_id。"""

    occurrences = _find_anchor_occurrences(document, str(op.anchor_id))
    name = str(op.op)
    if name == "set_observe_region":
        region = op.region.model_dump(mode="json")
        _check_inside(region, what=f"anchor '{op.anchor_id}' observe_region")
        for anchor in occurrences:
            anchor["observe_region"] = {
                "pixel": _pixel_from_normalized(document, region, anchor),
                "normalized": dict(region),
            }
    elif name == "shift_action_region":
        for anchor in occurrences:
            _shift_action_region(document, anchor, op)
    elif name == "set_grounding":
        grounding: dict[str, Any] = {"method": str(op.method)}
        if op.confidence is not None:
            grounding["confidence"] = op.confidence
        for anchor in occurrences:
            anchor["grounding"] = dict(grounding)
    elif name == "raise_risk_class":
        for anchor in occurrences:
            current = str(anchor.get("risk_class") or "R1")
            if RISK_ORDER.get(str(op.risk_class), 1) <= RISK_ORDER.get(current, 1):
                raise MutationError(
                    "MUTATION_PRECONDITION_FAILED",
                    f"anchor '{op.anchor_id}': risk_class can only be raised (current {current})",
                    {
                        "anchor_id": str(op.anchor_id),
                        "current": current,
                        "requested": str(op.risk_class),
                    },
                )
            anchor["risk_class"] = str(op.risk_class)
    else:  # pragma: no cover - dispatch 已经过白名单
        raise MutationError("MUTATION_OP_NOT_ALLOWED", f"op '{name}' is not an anchor op")
    return str(op.anchor_id)


def _find_anchor_occurrences(document: dict[str, Any], anchor_id: str) -> list[dict[str, Any]]:
    """返回该 anchor 在顶层 ``anchors`` 与所有 ``views[].anchors`` 中的全部出现。"""

    found: list[dict[str, Any]] = []
    for item in document.get("anchors") or []:
        if isinstance(item, dict) and str(item.get("id")) == anchor_id:
            found.append(item)
    for view in document.get("views") or []:
        if not isinstance(view, dict):
            continue
        for item in view.get("anchors") or []:
            if isinstance(item, dict) and str(item.get("id")) == anchor_id:
                found.append(item)
    if not found:
        raise MutationError(
            "MUTATION_TARGET_NOT_FOUND",
            f"anchor '{anchor_id}' does not exist in this anchors profile",
            {"anchor_id": anchor_id},
        )
    return found
    raise MutationError(
        "MUTATION_TARGET_NOT_FOUND",
        f"anchor '{anchor_id}' does not exist in this anchors profile",
        {"anchor_id": anchor_id},
    )


def _check_inside(region: dict[str, Any], *, what: str) -> None:
    x, y = float(region.get("x", 0.0)), float(region.get("y", 0.0))
    width, height = float(region.get("width", 0.0)), float(region.get("height", 0.0))
    inside = (
        0.0 <= x <= 1.0
        and 0.0 <= y <= 1.0
        and width > 0.0
        and height > 0.0
        and x + width <= 1.0 + 1e-9
        and y + height <= 1.0 + 1e-9
    )
    if not inside:
        raise MutationError(
            "MUTATION_PRECONDITION_FAILED",
            f"{what} must stay inside the screenshot ([0,1] with positive size)",
            {"region": region},
        )


def _screenshot_size(document: dict[str, Any]) -> tuple[int, int] | None:
    signature = document.get("window_signature") or {}
    size = signature.get("screenshot_size") or {}
    width, height = size.get("width"), size.get("height")
    if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
        return width, height
    return None


def _pixel_from_normalized(
    document: dict[str, Any],
    region: dict[str, Any],
    anchor: dict[str, Any],
) -> dict[str, int]:
    """按参考截图尺寸换算像素区；没有尺寸时沿用旧观测区的像素快照。"""

    size = _screenshot_size(document)
    if size is not None:
        width, height = size
        return {
            "x": round(float(region["x"]) * width),
            "y": round(float(region["y"]) * height),
            "width": round(float(region["width"]) * width),
            "height": round(float(region["height"]) * height),
        }
    existing = anchor.get("observe_region")
    if isinstance(existing, dict) and isinstance(existing.get("pixel"), dict):
        return dict(existing["pixel"])
    return {"x": 0, "y": 0, "width": 0, "height": 0}


def _shift_action_region(document: dict[str, Any], anchor: dict[str, Any], op: Any) -> None:
    action_region = anchor.get("action_region")
    normalized = action_region.get("normalized") if isinstance(action_region, dict) else None
    if not isinstance(normalized, dict):
        raise MutationError(
            "MUTATION_TARGET_NOT_FOUND",
            f"anchor '{op.anchor_id}' has no normalized action_region to shift",
            {"anchor_id": str(op.anchor_id)},
        )
    moved = {
        "x": float(normalized.get("x", 0.0)) + float(op.dx),
        "y": float(normalized.get("y", 0.0)) + float(op.dy),
        "width": float(normalized.get("width", 0.0)),
        "height": float(normalized.get("height", 0.0)),
    }
    _check_inside(moved, what=f"anchor '{op.anchor_id}' shifted action_region")
    action_region["normalized"] = moved
    size = _screenshot_size(document)
    if size is not None and isinstance(action_region.get("pixel"), dict):
        width, height = size
        action_region["pixel"] = {
            "x": round(moved["x"] * width),
            "y": round(moved["y"] * height),
            "width": round(moved["width"] * width),
            "height": round(moved["height"] * height),
        }

