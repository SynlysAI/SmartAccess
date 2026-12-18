"""模板端点测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from .test_instruments import _DEVICE, _payload
from .test_workflows import _workflow


def _seed(app, auth: TestClient) -> None:
    """准备设备与工作流，并模拟已登录（发布工作流要求先登录）。"""

    app.state.facade.settings().speclabos_username = "tester"
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    auth.put("/api/workflows/wf_demo", json=_workflow())


def _publish(auth: TestClient, mode: str = "overwrite", version: str = "1.0.0") -> dict:
    response = auth.post(
        "/api/templates/publish",
        json={"workflow_id": "wf_demo", "template_id": "tpl", "version": version, "mode": mode},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_next_version_starts_at_default(app, auth: TestClient) -> None:
    _seed(app, auth)
    data = auth.get("/api/templates/next-version", params={"workflow_id": "wf_demo"}).json()
    assert data == {"version": "1.0.0"}


def test_publish_requires_login(auth: TestClient) -> None:
    """未登录时发布工作流被拦截，提示先登录。"""

    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    auth.put("/api/workflows/wf_demo", json=_workflow())
    response = auth.post("/api/templates/publish", json={"workflow_id": "wf_demo", "template_id": "tpl"})
    assert response.status_code == 409
    assert "登录" in response.json()["detail"]


def test_publish_new_version_bumps(app, auth: TestClient) -> None:
    _seed(app, auth)
    first = _publish(auth)
    assert first["source"] == "smartaccess"
    second = _publish(auth, mode="new_version")
    assert second["template_version"] == "1.0.1"
    listed = auth.get("/api/templates", params={"source": "smartaccess"}).json()
    assert len(listed) == 2


def test_delete_local_template(app, auth: TestClient) -> None:
    _seed(app, auth)
    _publish(auth)
    response = auth.delete("/api/templates/tpl/1.0.0", params={"scope": "local"})
    assert response.json() == {"ok": True}
    assert auth.get("/api/templates").json() == []


def test_run_template_starts_session(app, auth: TestClient) -> None:
    _seed(app, auth)
    _publish(auth)
    response = auth.post(
        "/api/templates/tpl/1.0.0/run", json={"runtime_inputs": {"step_1": "B-1"}}
    )
    assert response.status_code == 201, response.text
    assert response.json()["workflow_id"] == "wf_demo"


def test_sync_cloud_reports_stats(auth: TestClient) -> None:
    data = auth.post("/api/templates/sync-cloud").json()
    assert {"local_count", "cloud_count", "failed_count", "cloud_available"} <= set(data)
