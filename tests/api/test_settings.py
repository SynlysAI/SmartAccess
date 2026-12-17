"""系统设置端点测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from smartaccess.shared.config import settings as settings_module
from smartaccess.shared.config.settings import AppSettings


@pytest.fixture(autouse=True)
def _isolated_env_file(tmp_path, monkeypatch) -> None:
    """测试不读仓库里的真实 .env 与工作区覆盖。"""

    monkeypatch.setenv("SMARTACCESS_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setattr(
        settings_module.AppSettings, "_env_file_path", staticmethod(lambda: tmp_path / ".env")
    )


def test_get_settings_lists_all_keys(auth: TestClient) -> None:
    data = auth.get("/api/settings").json()
    assert len(data["editable_keys"]) == 37
    assert "SMARTACCESS_OCR_MODE" in data["options"]
    assert data["values"]["SMARTACCESS_AUTOMATION_PROVIDER"] == "stub"
    assert isinstance(data["env_file"], str)
    assert data["fields"]["SMARTACCESS_DEVICE_ID"]["section"] == "basic"


def test_put_settings_persists_overrides(auth: TestClient, settings, tmp_path) -> None:
    response = auth.put(
        "/api/settings",
        json={
            "overrides": {
                "SMARTACCESS_DEVICE_ID": "pc-01",
                "SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS": "2.5",
            },
            "workspace_dir": str(tmp_path),
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["restart_required"] is True
    assert settings.default_action_wait_seconds == 2.5
    saved = AppSettings.load_user_overrides(tmp_path)
    assert saved["SMARTACCESS_DEVICE_ID"] == "pc-01"
    assert saved["SMARTACCESS_VISION_PROVIDER"] == "api"


def test_reset_settings(auth: TestClient, tmp_path) -> None:
    auth.put(
        "/api/settings",
        json={"overrides": {"SMARTACCESS_DEVICE_ID": "pc-01"}, "workspace_dir": str(tmp_path)},
    )
    assert auth.post("/api/settings/reset").json() == {"ok": True}
    assert AppSettings.load_user_overrides(tmp_path) == {}


def test_put_requires_workspace(auth: TestClient) -> None:
    response = auth.put("/api/settings", json={"overrides": {}, "workspace_dir": ""})
    assert response.status_code == 400
