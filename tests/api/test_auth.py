"""登录端点测试：网页化登录的路由守卫与运行时装配。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from smartaccess.runtime.api import auth as auth_module
from smartaccess.runtime.api.app import create_app
from smartaccess.runtime.api.auth import RuntimeBuilder
from smartaccess.runtime.api.deps import attach_runtime
from smartaccess.runtime.api.shell_bridge import BrowserShellBridge
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.shared.auth import AuthError
from smartaccess.shared.config.settings import AppSettings

TOKEN = "test-token"


class _Facade:
    """最小的门面替身，只记录订阅与状态。"""

    def __init__(self) -> None:
        self.subscribed = 0

    def set_confirm_handler(self, handler) -> None:  # noqa: ARG002 - 测试不触发人工确认
        return None

    def subscribe(self, subscriber):  # noqa: ARG002 - 测试不需要真正推送事件
        self.subscribed += 1
        return lambda: None

    def status(self):
        from types import SimpleNamespace

        return SimpleNamespace(
            workspace_dir=".",
            automation_provider="stub",
            ocr_mode="local",
            platform_provider="stub",
            ai_text_provider="api",
            ai_vision_provider="api",
        )


@pytest.fixture
def settings(tmp_path) -> AppSettings:
    config = AppSettings(workspace_dir=tmp_path)
    config.speclabos_base_url = "http://speclabos.test"
    config.speclabos_username = ""
    config.speclabos_api_key = None
    return config


def _build_client(settings: AppSettings, *, with_builder: bool, prebuilt=None):
    """构造测试客户端：可选是否注册运行时装配器，以及是否预先装配运行时。"""
    built: list = []

    def builder(current: AppSettings):
        facade = _Facade()
        built.append(facade)
        return facade

    application = create_app(token=TOKEN, trusted_hosts=("testserver",), static_dir=settings.workspace_dir)
    attach_runtime(application, settings=settings, facade=prebuilt, broker=ConfirmationBroker(), shell=BrowserShellBridge())
    if with_builder:
        application.state.runtime_builder = RuntimeBuilder()
        application.state.runtime_builder.register(builder)
    return TestClient(application), built


def _headers() -> dict:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_login_guards_business_routes_until_logged_in(settings: AppSettings) -> None:
    client, _ = _build_client(settings, with_builder=True)
    bootstrap = client.get("/api/bootstrap", headers=_headers()).json()
    assert bootstrap["auth_required"] is True
    assert bootstrap["runtime_ready"] is False
    # 业务接口被拦截，壳能力与登录接口放行
    assert client.get("/api/instruments", headers=_headers()).status_code == 503
    assert client.get("/api/shell/capabilities", headers=_headers()).status_code == 200
    assert client.post("/api/auth/login", json={}, headers=_headers()).status_code == 422


def test_login_builds_runtime_once_and_exposes_user(settings: AppSettings, monkeypatch) -> None:
    def fake_login(_settings, username, password):
        assert (username, password) == ("alice", "secret")
        return {"token": "t", "username": username, "role": "admin", "organization": "lab"}

    monkeypatch.setattr(auth_module, "login", fake_login)
    client, built = _build_client(settings, with_builder=True)
    response = client.post("/api/auth/login", json={"username": " alice ", "password": "secret"}, headers=_headers())
    assert response.status_code == 200, response.text
    assert response.json()["user"] == {"username": "alice", "role": "admin", "organization": "lab"}
    assert len(built) == 1
    # 登录后业务接口可用，bootstrap 不再要求登录
    assert client.get("/api/status", headers=_headers()).status_code == 200
    assert client.get("/api/bootstrap", headers=_headers()).json()["auth_required"] is False


def test_login_errors_map_to_status_codes(settings: AppSettings, monkeypatch) -> None:
    client, built = _build_client(settings, with_builder=True)
    assert client.post("/api/auth/login", json={"username": "", "password": "x"}, headers=_headers()).status_code == 400
    assert client.post("/api/auth/login", json={"username": "a", "password": ""}, headers=_headers()).status_code == 400

    monkeypatch.setattr(auth_module, "login", lambda *_: (_ for _ in ()).throw(AuthError("用户名或密码错误", status=401)))
    assert client.post("/api/auth/login", json={"username": "a", "password": "x"}, headers=_headers()).status_code == 401

    monkeypatch.setattr(
        auth_module, "login", lambda *_: (_ for _ in ()).throw(AuthError("设备 ID 冲突", status=409))
    )
    assert client.post("/api/auth/login", json={"username": "a", "password": "x"}, headers=_headers()).status_code == 409
    assert built == []


def test_login_is_noop_when_runtime_already_built(settings: AppSettings, monkeypatch) -> None:
    prebuilt = _Facade()
    monkeypatch.setattr(auth_module, "login", lambda _s, u, _p: {"token": "t", "username": u, "role": "", "organization": ""})
    client, built = _build_client(settings, with_builder=True, prebuilt=prebuilt)
    assert client.post("/api/auth/login", json={"username": "a", "password": "x"}, headers=_headers()).status_code == 200
    assert built == []


def test_login_without_builder_reports_503(settings: AppSettings, monkeypatch) -> None:
    monkeypatch.setattr(auth_module, "login", lambda _s, u, _p: {"token": "t", "username": u, "role": "", "organization": ""})
    client, _ = _build_client(settings, with_builder=False)
    assert client.post("/api/auth/login", json={"username": "a", "password": "x"}, headers=_headers()).status_code == 503
