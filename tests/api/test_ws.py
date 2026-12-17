"""WebSocket 事件中枢测试。"""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from smartaccess.runtime.orchestration.orchestrator import ConfirmRequest
from smartaccess.shared.events.runtime import RuntimeEventName

from .conftest import TOKEN


def _ws_url() -> str:
    return f"/api/ws?token={TOKEN}"


def test_ws_rejects_wrong_token(app) -> None:
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as excinfo:
            with client.websocket_connect("/api/ws?token=wrong") as ws:
                ws.receive_json()
        assert excinfo.value.code == 4401
        assert app.state.hub.client_count == 0


def test_ws_sends_snapshot_then_events(client: TestClient, facade) -> None:
    with client.websocket_connect(_ws_url()) as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["sessions"] == []
        assert snapshot["confirmations"] == []
        assert snapshot["runtime_status"]["automation_provider"] == "stub"
        facade._event_bus.emit(RuntimeEventName.RUN_STARTED, session_id="run_x")  # noqa: SLF001 - 测试直接发布事件
        message = ws.receive_json()
        assert message["type"] == "event"
        assert message["event"]["name"] == "run.started"
        assert message["event"]["session_id"] == "run_x"


def test_ws_broadcasts_confirmation_lifecycle(client: TestClient, broker) -> None:
    with client.websocket_connect(_ws_url()) as ws:
        ws.receive_json()
        thread = threading.Thread(
            target=broker.handler,
            args=(ConfirmRequest("run_1", "step_1", "请确认", None),),
        )
        thread.start()
        message = ws.receive_json()
        assert message["type"] == "confirmation.pending"
        assert message["request"]["step_id"] == "step_1"
        assert broker.resolve("run_1", "step_1", True) is True
        resolved = ws.receive_json()
        assert resolved["type"] == "confirmation.resolved"
        assert resolved["confirmed"] is True
        thread.join(timeout=5)
