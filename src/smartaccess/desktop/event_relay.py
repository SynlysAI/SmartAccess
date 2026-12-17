"""把运行时事件转发为 Qt 信号，供主线程上的原生壳消费。"""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal

from smartaccess.shared.events.bus import RuntimeEvent, Subscriber


class EventRelay(QObject):
    """订阅事件总线并把事件转成跨线程排队投递的 Qt 信号。"""

    event_received = pyqtSignal(object)

    def __init__(self, subscribe: Subscriber, parent: QObject | None = None) -> None:
        """初始化事件转发器。

        Args:
            subscribe: 事件总线订阅函数（如 `facade.subscribe`）。
            parent: Qt 父对象。
        """

        super().__init__(parent)
        self._unsubscribe = subscribe(self._on_event)

    def close(self) -> None:
        """取消运行时事件订阅。"""

        self._unsubscribe()

    def _on_event(self, event: RuntimeEvent) -> None:
        """收到运行时事件后发出 Qt 信号。"""

        self.event_received.emit(event)
