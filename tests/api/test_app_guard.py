"""API 应用守卫与基础端点测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from smartaccess.runtime.api.app import create_app

from .conftest import TOKEN, TRUSTED

_HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def test_api_requires_token(client: TestClient) -> None:
    assert client.get("/api/bootstrap").status_code == 401


def test_bootstrap_reports_host_and_runtime(auth: TestClient) -> None:
    data = auth.get("/api/bootstrap").json()
    assert data["app_name"] == "SmartAccess"
    assert data["runtime_ready"] is True
    assert data["host"] == "browser"
    assert data["tray_available"] is False
    assert data["auth_required"] is False
    assert data["device_id"] == ""


def test_foreign_host_is_rejected(auth: TestClient) -> None:
    response = auth.get("/api/bootstrap", headers={"Host": "evil.example"})
    assert response.status_code == 400


def test_status_reports_providers(auth: TestClient) -> None:
    data = auth.get("/api/status").json()
    assert data["automation_provider"] == "stub"
    assert data["ocr_mode"] == "local"
    assert data["workspace_dir"]


def test_facade_routes_return_503_before_runtime_ready(tmp_path: Path) -> None:
    application = create_app(token=TOKEN, static_dir=tmp_path, trusted_hosts=TRUSTED)
    with TestClient(application) as client:
        response = client.get("/api/status", headers=_HEADERS)
        assert response.status_code == 503
        bootstrap = client.get("/api/bootstrap", headers=_HEADERS).json()
        assert bootstrap["runtime_ready"] is False


def test_index_injects_token_meta(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(
        "<html><head></head><body>x</body></html>", encoding="utf-8"
    )
    application = create_app(token=TOKEN, static_dir=tmp_path, trusted_hosts=TRUSTED)
    with TestClient(application) as client:
        html = client.get("/").text
    assert '<meta name="smartaccess-token" content="test-token">' in html


def test_index_without_build_returns_hint(tmp_path: Path) -> None:
    application = create_app(token=TOKEN, static_dir=tmp_path, trusted_hosts=TRUSTED)
    with TestClient(application) as client:
        response = client.get("/")
    assert response.status_code == 503
    assert "npm run build" in response.text


@pytest.mark.parametrize("host", ["127.0.0.1:7001", "localhost:1", "[::1]:9"])
def test_loopback_hosts_are_allowed(auth: TestClient, host: str) -> None:
    assert auth.get("/api/bootstrap", headers={"Host": host}).status_code == 200
