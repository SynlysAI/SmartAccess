"""检查更新端点测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from smartaccess.desktop.shell import updater


def _release(version: str) -> updater.ReleaseAsset:
    return updater.ReleaseAsset(
        version=version, name=f"SmartAccess-Setup-v{version}.exe", download_url="u", size=1
    )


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


def test_download_returns_path(auth: TestClient, monkeypatch, tmp_path) -> None:
    target = tmp_path / "SmartAccess-Setup-v99.0.0.exe"
    target.write_bytes(b"zip")
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: _release("99.0.0"))
    monkeypatch.setattr(updater, "download_release", lambda asset, timeout=120.0: target)
    data = auth.post("/api/updates/download", json={"version": "99.0.0"}).json()
    assert data == {"ok": True, "path": str(target)}


def test_download_refuses_version_drift(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "fetch_latest_release", lambda timeout=20.0: _release("99.0.0"))
    response = auth.post("/api/updates/download", json={"version": "98.0.0"})
    assert response.status_code == 409


def test_install_refuses_in_dev_environment(auth: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(updater, "can_apply_update", lambda: False)
    response = auth.post("/api/updates/install", json={"path": "x.exe"})
    assert response.status_code == 409
