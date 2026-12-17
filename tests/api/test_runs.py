"""运行端点测试。"""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from .test_instruments import _DEVICE, _payload
from .test_workflows import _workflow


def _seed(auth: TestClient) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    auth.put("/api/workflows/wf_demo", json=_workflow())


def _start(auth: TestClient) -> dict:
    response = auth.post(
        "/api/runs", json={"workflow_id": "wf_demo", "runtime_inputs": {"step_1": "A-1"}}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _wait_terminal(auth: TestClient, session_id: str) -> dict:
    deadline = time.time() + 5
    detail = {}
    while time.time() < deadline:
        detail = auth.get(f"/api/runs/{session_id}").json()
        if detail["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.05)
    return detail


def test_start_and_get_run(auth: TestClient) -> None:
    _seed(auth)
    session = _start(auth)
    assert session["workflow_id"] == "wf_demo"
    assert session["trigger_source"] == "local"
    detail = _wait_terminal(auth, session["session_id"])
    assert detail["status"] in {"completed", "failed"}
    assert isinstance(detail["trace"], list)


def test_start_without_required_input_is_400(auth: TestClient) -> None:
    _seed(auth)
    response = auth.post("/api/runs", json={"workflow_id": "wf_demo", "runtime_inputs": {}})
    assert response.status_code == 400


def test_start_unknown_workflow_is_404(auth: TestClient) -> None:
    assert auth.post("/api/runs", json={"workflow_id": "nope"}).status_code == 404


def test_stop_unknown_session(auth: TestClient) -> None:
    assert auth.post("/api/runs/run_x/stop", json={"reason": "x"}).json() == {"ok": False}


def test_confirm_without_pending(auth: TestClient) -> None:
    assert auth.post("/api/runs/run_x/confirm", json={"confirmed": True}).json() == {"ok": False}


def test_screenshot_path_outside_runs_is_403(auth: TestClient, tmp_path) -> None:
    outside = tmp_path / "secret.png"
    outside.write_bytes(b"x")
    response = auth.get("/api/runs/run_x/screenshot", params={"path": str(outside)})
    assert response.status_code == 403


def test_list_sessions(auth: TestClient) -> None:
    _seed(auth)
    _start(auth)
    assert len(auth.get("/api/runs").json()) == 1


def test_dashboard(auth: TestClient) -> None:
    _seed(auth)
    data = auth.get("/api/dashboard").json()
    assert data["workflow_count"] == 1
    assert data["devices"][0]["device_id"] == _DEVICE
    assert "status" in data["devices"][0]
