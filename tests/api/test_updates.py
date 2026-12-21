"""检查更新端点测试。"""

from __future__ import annotations

import threading
import time

from fastapi.testclient import TestClient

from smartaccess.desktop.shell import updater
from smartaccess.runtime.api import updates as updates_api


def _release(version: str) -> updater.ReleaseAsset:
    return updater.ReleaseAsset(
        version=version, name=f"SmartAccess-Setup-v{version}.exe", download_url="u", size=1
    )


def _reset_progress(monkeypatch) -> None:
    """把下载进度复位为空闲，避免上一个测试的残留影响本测试。"""

    monkeypatch.setattr(
        updates_api,
        "_progress",
        {"state": "idle", "version": "", "received": 0, "total": 0, "path": None, "error": None},
    )


def _wait_for_state(client: TestClient, state: str, timeout: float = 5.0) -> dict:
    """轮询进度直到到达指定状态。

    Args:
        client: 测试客户端。
        state: 目标状态。
        timeout: 超时秒数。

    Returns:
        到达目标状态时的进度快照。
    """

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get("/api/updates/progress").json()
        if data["state"] == state:
            return data
        time.sleep(0.01)
    raise AssertionError(f"下载进度未在 {timeout}s 内到达 {state}")


def test_check_reports_up_to_date(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: _release("0.0.1"))
    data = auth.post("/api/updates/check").json()
    assert data["up_to_date"] is True
    assert data["latest"]["version"] == "0.0.1"
    assert "最新" in data["message"]


def test_check_reports_new_version(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: _release("99.0.0"))
    data = auth.post("/api/updates/check").json()
    assert data["up_to_date"] is False
    assert data["latest"]["version"] == "99.0.0"
    assert "99.0.0" in data["message"]


def test_check_translates_errors(auth: TestClient, monkeypatch) -> None:
    def _boom(timeout: float = 20.0):
        raise updater.UpdateError("连接 GitHub 超时")

    monkeypatch.setattr(updater, "fetch_latest_release", _boom)
    response = auth.post("/api/updates/check")
    assert response.status_code == 409
    assert "超时" in response.json()["detail"]


def test_download_runs_in_background_and_reports_path(auth: TestClient, monkeypatch, tmp_path) -> None:
    target = tmp_path / "SmartAccess-Setup-v99.0.0.exe"
    target.write_bytes(b"exe")
    _reset_progress(monkeypatch)
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: _release("99.0.0"))

    def _fake_download(asset, timeout: float = 120.0, progress=None):
        if progress is not None:
            progress(1, 1)
        return target

    monkeypatch.setattr(updater, "download_release", _fake_download)

    data = auth.post("/api/updates/download", json={"version": "99.0.0"}).json()
    assert data == {"ok": True, "total": 1}

    done = _wait_for_state(auth, "done")
    assert done["path"] == str(target)


def test_download_reports_failure_in_progress(auth: TestClient, monkeypatch) -> None:
    _reset_progress(monkeypatch)
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: _release("99.0.0"))

    def _boom(asset, timeout: float = 120.0, progress=None):
        raise updater.UpdateError("下载更新失败：连接超时")

    monkeypatch.setattr(updater, "download_release", _boom)
    assert auth.post("/api/updates/download", json={"version": "99.0.0"}).status_code == 200

    failed = _wait_for_state(auth, "error")
    assert "连接超时" in failed["error"]


def test_download_refuses_second_download_while_running(auth: TestClient, monkeypatch, tmp_path) -> None:
    _reset_progress(monkeypatch)
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: _release("99.0.0"))
    gate = threading.Event()

    def _slow_download(asset, timeout: float = 120.0, progress=None):
        gate.wait(5.0)
        return tmp_path / "SmartAccess-Setup-v99.0.0.exe"

    monkeypatch.setattr(updater, "download_release", _slow_download)
    assert auth.post("/api/updates/download", json={"version": "99.0.0"}).status_code == 200

    response = auth.post("/api/updates/download", json={"version": "99.0.0"})
    assert response.status_code == 409
    assert "正在下载" in response.json()["detail"]

    gate.set()
    assert _wait_for_state(auth, "done")["path"].endswith("SmartAccess-Setup-v99.0.0.exe")


def test_download_refuses_version_drift(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: _release("99.0.0"))
    response = auth.post("/api/updates/download", json={"version": "98.0.0"})
    assert response.status_code == 409


def test_install_refuses_in_dev_environment(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "can_apply_update", lambda: False)
    response = auth.post("/api/updates/install", json={"path": "x.exe"})
    assert response.status_code == 409
