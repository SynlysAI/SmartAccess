"""人工确认中枢：运行线程、原生弹窗与网页共同使用。"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from smartaccess.runtime.orchestration.orchestrator import ConfirmRequest
from smartaccess.shared.logging import get_logger

ConfirmationListener = Callable[["PendingConfirmation", str, "bool | None"], None]


@dataclass(frozen=True, slots=True)
class PendingConfirmation:
    """一条等待人工回应的确认请求。"""

    session_id: str
    step_id: str
    reason: str
    incident_type: str | None
    requested_at: str

    def to_dict(self) -> dict:
        """返回可序列化字典。"""

        return {
            "session_id": self.session_id,
            "step_id": self.step_id,
            "reason": self.reason,
            "incident_type": self.incident_type,
            "requested_at": self.requested_at,
        }


@dataclass(slots=True)
class _Waiter:
    """运行线程等待确认用的信号。"""

    pending: PendingConfirmation
    event: threading.Event
    result: bool = False


class ConfirmationBroker:
    """登记人工确认请求并在回应后唤醒运行线程。"""

    def __init__(self) -> None:
        """初始化确认中枢。"""

        self._lock = threading.Lock()
        self._waiters: dict[tuple[str, str], _Waiter] = {}
        self._listeners: list[ConfirmationListener] = []
        self._logger = get_logger()

    def handler(self, request: ConfirmRequest) -> bool:
        """运行线程调用的确认处理器：登记请求并阻塞到被回应。

        Args:
            request: 确认请求。

        Returns:
            用户是否确认继续。
        """

        pending = PendingConfirmation(
            session_id=request.session_id,
            step_id=request.step_id,
            reason=request.reason,
            incident_type=request.incident_type,
            requested_at=datetime.now(timezone.utc).isoformat(),
        )
        waiter = _Waiter(pending=pending, event=threading.Event())
        key = (request.session_id, request.step_id)
        with self._lock:
            self._waiters[key] = waiter
        self._notify(waiter.pending, "pending", None)
        waiter.event.wait()
        with self._lock:
            self._waiters.pop(key, None)
        return waiter.result

    def resolve(self, session_id: str, step_id: str, confirmed: bool) -> bool:
        """回应用户对指定步骤的确认。

        Args:
            session_id: 运行会话 ID。
            step_id: 步骤 ID。
            confirmed: 是否确认继续。

        Returns:
            找到待确认请求并完成回应时返回 True。
        """

        with self._lock:
            waiter = self._waiters.get((session_id, step_id))
            if waiter is None:
                return False
            waiter.result = bool(confirmed)
            waiter.event.set()
        self._notify(waiter.pending, "resolved", waiter.result)
        self._logger.info(
            "人工确认已回应: session=%s step=%s confirmed=%s",
            session_id,
            step_id,
            confirmed,
        )
        return True

    def resolve_all(self, confirmed: bool = False) -> int:
        """回应全部待确认请求，用于应用退出前解除运行线程阻塞。

        Args:
            confirmed: 统一回应值。

        Returns:
            被回应的请求数量。
        """

        with self._lock:
            waiters = list(self._waiters.values())
            for waiter in waiters:
                waiter.result = bool(confirmed)
                waiter.event.set()
        for waiter in waiters:
            self._notify(waiter.pending, "resolved", waiter.result)
        return len(waiters)

    def pending(self) -> list[PendingConfirmation]:
        """返回当前待确认请求列表。"""

        with self._lock:
            return [waiter.pending for waiter in self._waiters.values()]

    def subscribe(self, listener: ConfirmationListener) -> Callable[[], None]:
        """订阅确认请求状态变化。

        Args:
            listener: 回调，参数为请求、变化类型（pending/resolved）与回应结果。

        Returns:
            取消订阅函数。
        """

        with self._lock:
            self._listeners.append(listener)

        def _unsubscribe() -> None:
            """取消当前订阅。"""

            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return _unsubscribe

    def _notify(self, pending: PendingConfirmation, kind: str, confirmed: bool | None) -> None:
        """通知所有订阅者，单个订阅者异常不中断。"""

        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(pending, kind, confirmed)
            except Exception:  # noqa: BLE001 - 订阅者异常不能中断确认流程
                self._logger.exception("确认订阅者处理失败: kind=%s", kind)
