from ctypes import wintypes

from smartaccess.runtime.adapters import window_click_recorder as recording
from smartaccess.shared.contracts.anchors import AnchorsContract


def test_recorder_discards_outside_clicks_and_drags() -> None:
    recorder = recording.WindowClickRecorder.__new__(recording.WindowClickRecorder)
    recorder.clicks = []
    recorder._pending = None
    recorder._drag_distance = (4, 4)
    recorder._capture_point = lambda point: (point.x - 20, point.y - 20) if point.x > 20 else None

    recorder._mouse_event(recording._WM_LBUTTONDOWN, wintypes.POINT(10, 30))
    recorder._mouse_event(recording._WM_LBUTTONUP, wintypes.POINT(10, 30))
    recorder._mouse_event(recording._WM_LBUTTONDOWN, wintypes.POINT(30, 30))
    recorder._mouse_event(recording._WM_MOUSEMOVE, wintypes.POINT(50, 30))
    recorder._mouse_event(recording._WM_LBUTTONUP, wintypes.POINT(30, 30))
    assert not recorder.clicks

    recorder._mouse_event(recording._WM_LBUTTONDOWN, wintypes.POINT(40, 50))
    recorder._mouse_event(recording._WM_LBUTTONUP, wintypes.POINT(41, 50))
    assert [(click.x, click.y) for click in recorder.clicks] == [(20, 30)]


def test_clicks_in_same_window_position_after_move_do_not_merge() -> None:
    profile = AnchorsContract.model_validate({
        "profile_id": "simulator",
        "window_signature": {"title_contains": "Simulator"},
        "views": [{"view_id": "main", "anchors": []}],
    })
    clicks = [
        recording.RecordedClick(20, 30, 1.0, 1.1, (300, 400)),
        recording.RecordedClick(20, 30, 1.3, 1.4, (450, 400)),
    ]
    actions, anchors = recording.make_recorded_actions(clicks, profile, (400, 300), 0.5, (2, 2))
    assert [action.action for action in actions] == ["click", "click"]
    assert [action.anchor_id for action in actions] == [anchors[0].id] * 2
