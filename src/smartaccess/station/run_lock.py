"""按仪器加的运行锁。

规则（开发 PRD 附录 D.2）：按 ``instrument_id`` 加锁；``live`` 与
``shadow_dry_run`` 互斥，``shadow_replay`` 不互斥（M3-8 起用于 anchor 评测：只读录制截图，
不碰仪器，可以在临时站点上与真实运行并行）。

锁的释放是惰性的：持有者绑定了会话后，只要会话进入终态
（completed / failed / cancelled / archived），下一次查询就会自动回收。
这样不需要后台线程，也不会因为进程内异常而留下死锁。
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

TERMINAL_STATUSES: frozenset[str] = frozenset(
    {"completed", "failed", "cancelled", "archived"}
)


@dataclass(frozen=True, slots=True)
class LockHolder:
    """锁的当前持有者。"""

    instrument_id: str
    run_id: str
    mode: str
    session_id: str | None
    acquired_at: datetime


class InstrumentRunLock:
    """进程内的仪器运行锁。"""

    def __init__(
        self,
        *,
        session_status: Callable[[str], str | None] | None = None,
    ) -> None:
        """初始化运行锁。

        Args:
            session_status: 返回某会话当前状态值的回调；用于惰性回收。
        """

        self._holders: dict[str, LockHolder] = {}
        self._status = session_status or (lambda _session_id: None)
        self._mutex = threading.Lock()

    def acquire(self, instrument_id: str, *, run_id: str, mode: str) -> LockHolder | None:
        """尝试为一次运行占用仪器。

        Args:
            instrument_id: 仪器 ID。
            run_id: 准备好的运行 ID。
            mode: 运行模式。

        Returns:
            持有者；仪器被占用时返回 None。
        """

        with self._mutex:
            current = self._holders.get(instrument_id)
            if current is not None and not self._releasable(current):
                return None
            holder = LockHolder(
                instrument_id=instrument_id,
                run_id=run_id,
                mode=mode,
                session_id=None,
                acquired_at=datetime.now(timezone.utc),
            )
            self._holders[instrument_id] = holder
            return holder

    def bind_session(self, run_id: str, session_id: str) -> None:
        """把持有者与真实会话绑定，之后按会话状态惰性回收。"""

        with self._mutex:
            for instrument_id, holder in self._holders.items():
                if holder.run_id == run_id:
                    self._holders[instrument_id] = LockHolder(
                        instrument_id=holder.instrument_id,
                        run_id=holder.run_id,
                        mode=holder.mode,
                        session_id=session_id,
                        acquired_at=holder.acquired_at,
                    )
                    return

    def release(self, run_id: str) -> bool:
        """按运行 ID 释放锁；返回是否确实释放了。"""

        with self._mutex:
            for instrument_id, holder in list(self._holders.items()):
                if holder.run_id == run_id:
                    del self._holders[instrument_id]
                    return True
            return False

    def holder(self, instrument_id: str) -> LockHolder | None:
        """返回当前持有者；会话已终态时先回收再返回。"""

        with self._mutex:
            current = self._holders.get(instrument_id)
            if current is not None and self._releasable(current):
                del self._holders[instrument_id]
                return None
            return current

    def is_busy(self, instrument_id: str) -> bool:
        """返回仪器是否被占用。"""

        return self.holder(instrument_id) is not None

    def _releasable(self, holder: LockHolder) -> bool:
        """持有者已绑定会话且会话进入终态时可以回收。"""

        if holder.session_id is None:
            return False
        status = self._status(holder.session_id)
        return status is None or str(status) in TERMINAL_STATUSES
