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
    # 去掉 2 个 Provider 选项与 OCR stub 后的可编辑键数（平台连接开关可在设置页切换）
    assert len(data["editable_keys"]) == 34
    assert data["options"]["SMARTACCESS_OCR_MODE"] == ["local", "paddleocr-vl", "paddlex"]
    # Provider 不再由用户选择，不应出现在可编辑键与选项里
    assert "SMARTACCESS_AUTOMATION_PROVIDER" not in data["editable_keys"]
    assert "SMARTACCESS_AI_TEXT_PROVIDER" not in data["editable_keys"]
    assert "SMARTACCESS_PLATFORM_PROVIDER" in data["editable_keys"]
    assert data["fields"]["SMARTACCESS_PLATFORM_PROVIDER"]["kind"] == "switch"
    assert data["advanced_keys"] == ["SPECLABOS_API_KEY", "SPECLABOS_DATAHUB_KEY"]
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


def test_save_requires_device_id(auth: TestClient, tmp_path) -> None:
    response = auth.put(
        "/api/settings",
        json={"overrides": {"SMARTACCESS_DEVICE_ID": "  "}, "workspace_dir": str(tmp_path)},
    )
    assert response.status_code == 400
    assert "执行端设备 ID" in response.json()["detail"]


def test_suggest_device_id_is_safe_identifier(auth: TestClient) -> None:
    import re

    data = auth.get("/api/settings/suggest-device-id").json()
    assert data["device_id"].startswith("pc-")
    assert re.fullmatch(r"[a-z0-9._-]+", data["device_id"])


def test_test_ai_rejects_missing_fields(auth: TestClient) -> None:
    assert auth.post("/api/settings/test-ai", json={"base_url": "", "model": "m", "api_key": "k"}).status_code == 400
    assert auth.post("/api/settings/test-ai", json={"base_url": "http://x", "model": "", "api_key": "k"}).status_code == 400
    assert auth.post("/api/settings/test-ai", json={"base_url": "http://x", "model": "m", "api_key": ""}).status_code == 400


def test_test_ai_reports_failure_as_400(auth: TestClient, monkeypatch) -> None:
    from smartaccess.runtime.adapters import ai_generator

    def _boom(self) -> str:
        raise RuntimeError("连接失败：模拟")

    monkeypatch.setattr(ai_generator.SmartAccessAiGenerator, "ping", _boom)
    response = auth.post("/api/settings/test-ai", json={"base_url": "http://x", "model": "m", "api_key": "k"})
    assert response.status_code == 400
    assert "连接失败" in response.json()["detail"]


def test_test_ai_returns_reply(auth: TestClient, monkeypatch) -> None:
    from smartaccess.runtime.adapters import ai_generator

    monkeypatch.setattr(ai_generator.SmartAccessAiGenerator, "ping", lambda self: "pong")
    data = auth.post("/api/settings/test-ai", json={"base_url": "http://x", "model": "m", "api_key": "k"}).json()
    assert data["ok"] is True
    assert data["reply"] == "pong"
    assert data["elapsed_ms"] >= 0

