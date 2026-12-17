"""数据采集端点测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from .test_instruments import _DEVICE, _payload


def test_default_config_and_save(app, auth: TestClient, tmp_path) -> None:
    current = app.state.facade.settings()
    current.device_id = "pc-test"
    current.speclabos_base_url = "http://127.0.0.1:9"
    current.speclabos_datahub_key = "k"
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    config = auth.get("/api/collection/config").json()
    assert config["collector"]["collector_id"]
    assert config["site_choices"] == [_DEVICE]
    assert config["watchers"] == []
    watcher_dir = tmp_path / "watch-me"
    watcher_dir.mkdir()
    config["collector"]["collector_id"] = "collector-1"
    config["watchers"] = [
        {
            "name": "w1",
            "site": _DEVICE,
            "type": "directory",
            "path": str(watcher_dir),
            "data_type": "report",
            "patterns": ["*"],
            "recursive": True,
        }
    ]
    response = auth.put("/api/collection/config", json=config)
    assert response.status_code == 200, response.text
    again = auth.get("/api/collection/config").json()
    assert again["collector"]["collector_id"] == "collector-1"
    assert again["watchers"][0]["name"] == "w1"


def test_save_requires_existing_path(app, auth: TestClient, tmp_path) -> None:
    current = app.state.facade.settings()
    current.device_id = "pc-test"
    current.speclabos_base_url = "http://127.0.0.1:9"
    current.speclabos_datahub_key = "k"
    config = auth.get("/api/collection/config").json()
    config["watchers"] = [
        {
            "name": "w1",
            "site": "",
            "type": "file",
            "path": str(tmp_path / "missing.txt"),
            "data_type": "report",
            "patterns": ["*"],
        }
    ]
    response = auth.put("/api/collection/config", json=config)
    assert response.status_code == 400


def test_start_requires_env(auth: TestClient) -> None:
    response = auth.post("/api/collection/start", json={"upload_existing": True})
    assert response.status_code == 400
    assert "SMARTACCESS_DEVICE_ID" in response.json()["detail"]


def test_status_when_stopped(auth: TestClient) -> None:
    data = auth.get("/api/collection/status").json()
    assert data["state"] == "stopped"
    assert data["running"] is False
    assert auth.get("/api/collection/terminal-failures").json() == []
