"""锚点 ROI 解析：动作区与观测区必须分开。"""

from __future__ import annotations

from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi
from smartaccess.shared.contracts.anchors import AnchorDefinition, WindowSignature


def _anchor(**extra) -> AnchorDefinition:
    payload = {
        "id": "start_run",
        "action_region": {
            "pixel": {"x": 100, "y": 700, "width": 120, "height": 40},
            "normalized": {"x": 0.1, "y": 0.875, "width": 0.12, "height": 0.05},
        },
    }
    payload.update(extra)
    return AnchorDefinition.model_validate(payload)


SIGNATURE = WindowSignature(title_contains="Demo", screenshot_size={"width": 800, "height": 800})


def test_action_purpose_uses_action_region() -> None:
    anchor = _anchor(
        observe_region={
            "pixel": {"x": 500, "y": 40, "width": 200, "height": 30},
            "normalized": {"x": 0.625, "y": 0.05, "width": 0.25, "height": 0.0375},
        }
    )

    roi = resolve_anchor_roi(anchor, SIGNATURE, current_width=1000, current_height=500)

    assert (roi.x, roi.y) == (100.0, 437.5)


def test_observe_purpose_prefers_observe_region() -> None:
    anchor = _anchor(
        observe_region={
            "pixel": {"x": 500, "y": 40, "width": 200, "height": 30},
            "normalized": {"x": 0.625, "y": 0.05, "width": 0.25, "height": 0.0375},
        }
    )

    roi = resolve_anchor_roi(
        anchor, SIGNATURE, current_width=1000, current_height=500, purpose="observe"
    )

    assert (roi.x, roi.y, roi.width, roi.height) == (625.0, 25.0, 250.0, 18.75)


def test_observe_purpose_falls_back_to_action_region() -> None:
    anchor = _anchor()

    observe = resolve_anchor_roi(
        anchor, SIGNATURE, current_width=1000, current_height=500, purpose="observe"
    )
    action = resolve_anchor_roi(
        anchor, SIGNATURE, current_width=1000, current_height=500
    )

    assert observe == action


def test_observe_region_accepts_anchor_region_model() -> None:
    from smartaccess.shared.contracts.anchors import AnchorRegion

    anchor = _anchor(
        observe_region=AnchorRegion.model_validate(
            {
                "pixel": {"x": 0, "y": 0, "width": 10, "height": 10},
                "normalized": {"x": 0.5, "y": 0.5, "width": 0.1, "height": 0.1},
            }
        )
    )

    roi = resolve_anchor_roi(
        anchor, SIGNATURE, current_width=200, current_height=200, purpose="observe"
    )

    assert (roi.x, roi.y, roi.width, roi.height) == (100.0, 100.0, 20.0, 20.0)


def test_observe_region_without_current_size_uses_reference_pixels() -> None:
    anchor = _anchor(
        observe_region={
            "pixel": {"x": 500, "y": 40, "width": 200, "height": 30},
            "normalized": {"x": 0.625, "y": 0.05, "width": 0.25, "height": 0.0375},
        }
    )

    roi = resolve_anchor_roi(anchor, SIGNATURE, purpose="observe")

    assert (roi.x, roi.y, roi.width, roi.height) == (500, 40, 200, 30)
