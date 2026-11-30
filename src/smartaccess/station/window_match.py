"""按锚点配置里的窗口签名匹配桌面窗口。"""

from __future__ import annotations

from smartaccess.runtime.application.ports import WindowInfo
from smartaccess.shared.contracts.anchors import AnchorsContract


def match_window(profile: AnchorsContract, windows: list[WindowInfo]) -> WindowInfo | None:
    """在给定窗口列表里按 ``window_signature`` 匹配目标窗口。

    Args:
        profile: 锚点配置。
        windows: 当前发现的窗口列表。

    Returns:
        匹配到的窗口；没有签名时取第一个窗口，列表为空返回 None。
    """

    signature = profile.window_signature
    title = (signature.title_contains or "").strip()
    if not title:
        return windows[0] if windows else None
    for window in windows:
        if signature.match_mode == "equals":
            if window.title.strip().lower() == title.lower():
                return window
        elif title.lower() in window.title.lower():
            return window
    return None
