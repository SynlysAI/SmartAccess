"""平台登录状态：记录平台最近一次是否以 401 拒绝了认证。

后台任务（心跳、模板同步、事件上传等）遇到平台 401 时把状态记在这里，
本地 API 与前端据此提示用户重新登录；重新登录成功后清除。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime

# 本地 API 的 401 响应体带这个错误码，前端据此区分「平台登录已过期」与「本地令牌无效」
PLATFORM_UNAUTHORIZED_CODE = "platform_unauthorized"

EXPIRED_MESSAGE = "登录已过期，请重新登录"
NOT_LOGGED_IN_MESSAGE = "尚未登录平台，请先登录"


def unauthorized_message(authenticated: bool) -> str:
    """返回面向用户的平台 401 提示文案。

    Args:
        authenticated: 请求是否带了认证信息。

    Returns:
        带令牌被拒绝时返回「登录已过期，请重新登录」；没带令牌时返回「尚未登录平台，请先登录」。
    """

    return EXPIRED_MESSAGE if authenticated else NOT_LOGGED_IN_MESSAGE


@dataclass(frozen=True, slots=True)
class PlatformAuthSnapshot:
    """平台认证状态快照。"""

    unauthorized: bool = False
    detail: str = ""
    source: str = ""
    detected_at: str = ""


class PlatformAuthState:
    """线程安全的平台认证状态。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._snapshot = PlatformAuthSnapshot()

    def mark_unauthorized(self, *, source: str, detail: str) -> bool:
        """记录一次平台 401。

        Args:
            source: 触发 401 的调用点描述，例如 "POST /api/smartaccess/devices/sync"。
            detail: 平台返回的原始错误信息。

        Returns:
            状态从正常变为被拒绝时返回 True（首次发现）；已处于被拒绝状态时返回 False。
        """

        with self._lock:
            first = not self._snapshot.unauthorized
            self._snapshot = PlatformAuthSnapshot(
                unauthorized=True,
                detail=detail,
                source=source,
                detected_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            )
            return first

    def clear(self) -> bool:
        """清除被拒绝状态（重新登录成功后调用）。

        Returns:
            状态确实从被拒绝恢复为正常时返回 True。
        """

        with self._lock:
            changed = self._snapshot.unauthorized
            self._snapshot = PlatformAuthSnapshot()
            return changed

    def snapshot(self) -> PlatformAuthSnapshot:
        """返回当前状态快照。

        Returns:
            不可变的状态快照。
        """

        with self._lock:
            return self._snapshot

    def to_dict(self) -> dict[str, object]:
        """返回可 JSON 序列化的状态字典。

        Returns:
            含 unauthorized、detail、source、detected_at 的字典。
        """

        snapshot = self.snapshot()
        return {
            "unauthorized": snapshot.unauthorized,
            "detail": snapshot.detail,
            "source": snapshot.source,
            "detected_at": snapshot.detected_at,
        }


platform_auth_state = PlatformAuthState()
