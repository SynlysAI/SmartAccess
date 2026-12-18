"""人工确认中枢测试。"""

from __future__ import annotations

import threading

from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.runtime.orchestration.orchestrator import ConfirmRequest


def test_handler_blocks_until_resolved() -> None:
    broker = ConfirmationBroker()
    seen: list[tuple[str, str, bool | None]] = []
    broker.subscribe(lambda pending, kind, confirmed: seen.append((kind, pending.step_id, confirmed)))
    results: list[bool] = []

    thread = threading.Thread(
        target=lambda: results.append(
            broker.handler(ConfirmRequest("run_1", "step_1", "请确认", None))
        )
    )
    thread.start()
    assert thread.is_alive()
    assert [p.step_id for p in broker.pending()] == ["step_1"]

    assert broker.resolve("run_1", "step_1", True) is True
    thread.join(timeout=5)
    assert results == [True]
    assert broker.pending() == []
    assert seen == [("pending", "step_1", None), ("resolved", "step_1", True)]


def test_resolve_without_pending_returns_false() -> None:
    broker = ConfirmationBroker()
    assert broker.resolve("run_x", "step_x", True) is False


def test_resolve_all_unblocks_every_waiter() -> None:
    broker = ConfirmationBroker()
    results: list[bool] = []
    threads = [
        threading.Thread(
            target=lambda index=index: results.append(
                broker.handler(ConfirmRequest(f"run_{index}", "step", "r", None))
            )
        )
        for index in range(3)
    ]
    for thread in threads:
        thread.start()
    assert len(broker.pending()) == 3
    assert broker.resolve_all(False) == 3
    for thread in threads:
        thread.join(timeout=5)
    assert sorted(results) == [False, False, False]
