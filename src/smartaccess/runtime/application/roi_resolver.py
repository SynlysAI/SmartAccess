"""按当前窗口尺寸解析校准 ROI 坐标。"""

from __future__ import annotations

from typing import Any, Literal

from smartaccess.shared.contracts.anchors import (
    AnchorDefinition,
    AnchorRegion,
    PixelRegion,
    WindowSignature,
)

RoiPurpose = Literal["action", "observe"]


def _as_anchor_region(value: Any) -> AnchorRegion | None:
    """把 observe_region 的多种存法统一成 AnchorRegion。

    ``observe_region`` 不是 ``AnchorDefinition`` 的声明字段（v2 契约里是
    前向兼容的扩展字段），从 YAML 读出来时是普通 dict，从代码构造时可能
    已经是 ``AnchorRegion``。两种都要认。

    Args:
        value: 原始区域值。

    Returns:
        统一后的区域；无法解析时返回 None。
    """

    if value is None:
        return None
    if isinstance(value, AnchorRegion):
        return value
    if isinstance(value, dict):
        try:
            return AnchorRegion.model_validate(value)
        except Exception:  # noqa: BLE001 - 配置错误不应在解析层抛栈
            return None
    return None


def _select_region(anchor: AnchorDefinition, purpose: RoiPurpose) -> AnchorRegion | None:
    """按用途选择动作区或观测区。

    观测用途优先使用 ``observe_region``；未配置时回落到动作区，保持
    「单区域锚点」的老行为。
    """

    if purpose == "observe":
        observe = _as_anchor_region(getattr(anchor, "observe_region", None))
        if observe is not None:
            return observe
    return anchor.action_region


def resolve_anchor_roi(
    anchor: AnchorDefinition,
    signature: WindowSignature | None,
    *,
    current_width: int | None = None,
    current_height: int | None = None,
    purpose: RoiPurpose = "action",
) -> PixelRegion | None:
    """返回当前窗口尺寸下最合适的绝对 ROI。

    Args:
        anchor: 锚点定义。
        signature: 锚点配置中的窗口签名。
        current_width: 当前窗口宽度。
        current_height: 当前窗口高度。
        purpose: ``action`` 取动作区（点击/输入），``observe`` 优先取观测区（OCR/截图）。

    Returns:
        像素坐标 ROI；无法解析时返回 None。
    """

    region = _select_region(anchor, purpose)
    if region is None:
        return None
    normalized = region.normalized
    if current_width and current_height and current_width > 0 and current_height > 0:
        return PixelRegion(
            x=normalized.x * current_width,
            y=normalized.y * current_height,
            width=normalized.width * current_width,
            height=normalized.height * current_height,
        )
    if region.pixel is not None:
        return region.pixel
    if signature and signature.capture_width and signature.capture_height:
        return PixelRegion(
            x=normalized.x * signature.capture_width,
            y=normalized.y * signature.capture_height,
            width=normalized.width * signature.capture_width,
            height=normalized.height * signature.capture_height,
        )
    return None


def aspect_ratio_drift(
    signature: WindowSignature | None,
    *,
    current_width: int,
    current_height: int,
) -> float:
    """计算当前窗口相对校准截图的宽高比漂移。

    Args:
        signature: 锚点配置中的窗口签名。
        current_width: 当前窗口宽度。
        current_height: 当前窗口高度。

    Returns:
        相对漂移比例。
    """

    if (
        not signature
        or not signature.capture_width
        or not signature.capture_height
        or current_height <= 0
    ):
        return 0.0
    base = signature.capture_width / signature.capture_height
    current = current_width / current_height
    if base == 0:
        return 0.0
    return abs(current - base) / base
