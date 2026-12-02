"""评测队列：单守护线程、按 proposal_id 去重、幂等入队。

intake 返回 ``candidate`` 后自动入队；桌面与 CLI 都能查询状态。线程只在第一次入队时启动。
"""

from __future__ import annotations

import logging
import queue
import threading
import time

from .engine import EvaluationEngine, EvaluationRun, ProposalNotFound

logger = logging.getLogger(__name__)

TERMINAL: frozenset[str] = frozenset({"done", "failed", "superseded", "not_applicable"})


class EvaluationQueue:
    """串行评测队列（一次只评一条，避免多条提案同时抢 stub 站点与磁盘）。"""

    def __init__(self, engine: EvaluationEngine, *, worker_name: str = "smartaccess-evaluation") -> None:
        self._engine = engine
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._pending: set[str] = set()
        self._running: str | None = None
        self._thread: threading.Thread | None = None
        self._worker_name = worker_name

    def enqueue(self, proposal_id: str) -> bool:
        """入队；已在排队或正在评测返回 ``False``。"""

        with self._lock:
            if proposal_id in self._pending or proposal_id == self._running:
                return False
            self._pending.add(proposal_id)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._worker, name=self._worker_name, daemon=True)
                self._thread.start()
        self._queue.put(proposal_id)
        return True

    def status(self, proposal_id: str) -> str:
        """``pending`` / ``running`` / 已落盘状态 / ``not_found``。"""

        with self._lock:
            if proposal_id == self._running:
                return "running"
            if proposal_id in self._pending:
                return "pending"
        run = self._engine.load(proposal_id)
        return run.status if run is not None else "not_found"

    def wait(self, proposal_id: str, *, timeout: float = 120.0, poll: float = 0.05) -> EvaluationRun | None:
        """阻塞直到评测进入终态；超时返回 ``None``。"""

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.status(proposal_id) in TERMINAL:
                return self._engine.load(proposal_id)
            time.sleep(poll)
        return None

    def _worker(self) -> None:
        while True:
            proposal_id = self._queue.get()
            try:
                with self._lock:
                    self._pending.discard(proposal_id)
                    self._running = proposal_id
                self._engine.evaluate(proposal_id)
            except ProposalNotFound:
                logger.warning("evaluation skipped: proposal %s not stored", proposal_id)
            except Exception:  # noqa: BLE001 - 工作线程不能死
                logger.exception("evaluation crashed for %s", proposal_id)
            finally:
                with self._lock:
                    self._running = None
                self._queue.task_done()
