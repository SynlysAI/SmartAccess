"""WebSocket 事件中枢。"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from smartaccess.runtime.api.schemas import (
    event_to_dict,
    session_to_dict,
    status_to_dict,
)
from smartaccess.shared.events.bus import RuntimeEvent, Subscriber
from smartaccess.shared.logging import get_logger

WS_UNAUTHORIZED_CODE = 4401


class EventHub:
    """把任意线程产生的事件安全地广播到所有 WebSocket 客户端。"""

    def __init__(self) -> None:
        """初始化事件中枢。"""

        self._clients: set[WebSocket] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[dict] | None = None
        self._pump: asyncio.Task | None = None
        self._unsubscribe: Callable[[], None] | None = None
        self._logger = get_logger()

    @property
    def client_count(self) -> int:
        """当前连接数。"""

        with self._lock:
            return len(self._clients)

    def start(
        self, subscribe: Callable[[Subscriber], Callable[[], None]] | None
    ) -> Callable[[], None]:
        """在事件循环线程中启动泵任务并订阅事件总线。

        Args:
            subscribe: 事件总线订阅函数（如 `facade.subscribe`）；为空时只支持 publish。

        Returns:
            停止函数。
        """

        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        self._pump = self._loop.create_task(self._drain())
        if subscribe is not None:
            self._unsubscribe = subscribe(self._on_event)
        return self.stop

    def resubscribe(self, subscribe: Callable[[Subscriber], Callable[[], None]]) -> None:
        """登录后补订阅事件总线。

        网页化登录时应用先于运行时启动，`start` 阶段没有可订阅的 facade；
        登录成功后由登录端点调用本方法补上订阅。可从任意线程调用。

        Args:
            subscribe: 事件总线订阅函数（如 `facade.subscribe`）。
        """
        loop = self._loop
        if loop is None:
            return
        done = asyncio.run_coroutine_threadsafe(self._resubscribe(subscribe), loop)
        done.result(timeout=5)

    async def _resubscribe(self, subscribe: Callable[[Subscriber], Callable[[], None]]) -> None:
        """在事件循环线程中替换订阅。"""
        if self._unsubscribe is not None:
            self._unsubscribe()
        self._unsubscribe = subscribe(self._on_event)

    def stop(self) -> None:
        """停止泵任务并取消订阅。"""

        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._pump is not None:
            self._pump.cancel()
            self._pump = None

    def publish(self, message: dict) -> None:
        """从任意线程投递一条消息给所有客户端。

        Args:
            message: 可 JSON 序列化的消息。
        """

        if self._loop is None or self._queue is None:
            return
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, message)
        except RuntimeError:  # 事件循环已关闭
            self._logger.debug("事件循环已关闭，丢弃消息: %s", message.get("type"))

    def _on_event(self, event: RuntimeEvent) -> None:
        """事件总线回调（发布线程）。"""

        self.publish({"type": "event", "event": event_to_dict(event)})

    async def _drain(self) -> None:
        """串行地把队列消息广播给所有客户端。"""

        assert self._queue is not None
        while True:
            message = await self._queue.get()
            with self._lock:
                clients = list(self._clients)
            for websocket in clients:
                try:
                    await websocket.send_json(message)
                except Exception:  # noqa: BLE001 - 单个客户端断开不影响其他客户端
                    self.unregister(websocket)

    def register(self, websocket: WebSocket) -> None:
        """登记客户端连接。"""

        with self._lock:
            self._clients.add(websocket)

    def unregister(self, websocket: WebSocket) -> None:
        """移除客户端连接。"""

        with self._lock:
            self._clients.discard(websocket)


def register_ws_routes(app: FastAPI) -> None:
    """给应用挂载 WebSocket 端点。

    Args:
        app: FastAPI 应用。
    """

    @app.websocket("/api/ws")
    async def events_socket(websocket: WebSocket, token: str = "") -> None:
        """推送快照后持续广播运行时事件。"""

        if not websocket.app.state.dev and token != websocket.app.state.token:
            await websocket.close(code=WS_UNAUTHORIZED_CODE)
            return
        await websocket.accept()
        hub: EventHub = websocket.app.state.hub
        await websocket.send_json(_snapshot(websocket.app))
        hub.register(websocket)
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            hub.unregister(websocket)


def _snapshot(app: FastAPI) -> dict:
    facade = app.state.facade
    sessions = (
        [session_to_dict(session) for session in facade.recent_sessions(50)]
        if facade is not None
        else []
    )
    broker = app.state.broker
    confirmations = (
        [pending.to_dict() for pending in broker.pending()]
        if broker is not None
        else []
    )
    status = status_to_dict(facade.status()) if facade is not None else None
    return {
        "type": "snapshot",
        "sessions": sessions,
        "confirmations": confirmations,
        "runtime_status": status,
    }
