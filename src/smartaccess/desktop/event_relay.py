"""把运行时事件转发为 Qt 信号，供主线程上的原生壳消费。"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QObject, pyqtSignal

from smartaccess.shared.events.bus import RuntimeEvent, Subscriber


class EventRelay(QObject):
    """订阅事件总线并把事件转成跨线程排队投递的 Qt 信号。

    网页化登录时窗口先于运行时创建，此时无事件源可订阅；
    登录成功后调用 attach 补订阅。
    """

    event_received = pyqtSignal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        """初始化事件转发器，暂不订阅。

        Args:
            parent: Qt 父对象。
        """

        super().__init__(parent)
        self._unsubscribe: Callable[[], None] | None = None

    def attach(self, subscribe: Subscriber) -> None:
        """订阅事件总线；重复调用时先取消旧订阅。

        Args:
            subscribe: 事件总线订阅函数（如 `facade.subscribe`）。
        """

        self.close()
        self._unsubscribe = subscribe(self._on_event)

    def close(self) -> None:
        """取消运行时事件订阅。"""

        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def _on_event(self, event: RuntimeEvent) -> None:
        """收到运行时事件后发出 Qt 信号。"""

        self.event_received.emit(event)
