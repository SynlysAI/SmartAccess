"""登录端点测试：网页化登录的路由守卫与运行时装配。"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from smartaccess.bootstrap.runtime import _build_platform
from smartaccess.runtime.api import auth as auth_module
from smartaccess.runtime.api.app import create_app
from smartaccess.runtime.api.auth import RuntimeBuilder
from smartaccess.runtime.api.deps import attach_runtime
from smartaccess.runtime.api.shell_bridge import BrowserShellBridge
from smartaccess.runtime.application.ports import (
    PlatformOffline,
    PlatformUnauthorized,
)
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.shared.auth import AuthError, apply_login
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.platform_auth import platform_auth_state

TOKEN = "test-token"


class _AuthorizationHandler(BaseHTTPRequestHandler):
    """返回空模板列表并记录认证头的测试平台 handler。"""

    authorizations: list[str] = []

    def do_GET(self):  # noqa: N802
        """处理 GET 请求。"""

        self.__class__.authorizations.append(self.headers.get("Authorization", ""))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"items": []}).encode("utf-8"))

    def log_message(self, format, *args):  # noqa: A002
        """关闭测试 HTTP 日志。"""

        return None


@pytest.fixture(autouse=True)
def _reset_platform_auth_state():
    """每个用例前后清空平台认证状态，避免用例之间互相影响。"""

    platform_auth_state.clear()
    yield
    platform_auth_state.clear()


@pytest.fixture
def platform_server():
    """启动一个只记录认证头的本地平台服务。

    Yields:
        (根地址, handler 类)；handler.authorizations 是按顺序收到的认证头。
    """

    _AuthorizationHandler.authorizations = []
    server = HTTPServer(("127.0.0.1", 0), _AuthorizationHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", _AuthorizationHandler
    finally:
        server.shutdown()
        server.server_close()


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


class _PublishingFacade(_Facade):
    """发布设备时抛出指定平台异常的测试门面。"""

    def __init__(self, error: Exception) -> None:
        super().__init__()
        self._error = error

    def sync_instrument_to_platform(self, device_id, window_title, image_path=""):  # noqa: ARG002 - 固定抛错
        raise self._error


def _login_result(token: str) -> dict:
    """构造 login() 的返回值。

    Args:
        token: 登录得到的访问令牌。

    Returns:
        含 token、username、role、organization 的字典。
    """

    return {"token": token, "username": "alice", "role": "user", "organization": "lab"}


def _publish(settings: AppSettings, error: Exception):
    """用会抛出指定异常的假门面调用「发布设备」接口。

    Args:
        settings: 应用配置。
        error: 假门面在发布时抛出的异常。

    Returns:
        发布接口的响应。
    """

    client, _ = _build_client(settings, with_builder=False, prebuilt=_PublishingFacade(error))
    return client.post(
        "/api/instruments/dev-1/publish",
        json={"window_title": "测试窗口"},
        headers=_headers(),
    )


def test_relogin_replaces_login_token_for_platform_requests(settings: AppSettings, platform_server) -> None:
    """重新登录后平台请求带新 token，旧 token 不再使用。"""
    base_url, handler = platform_server
    settings.platform_provider = "real"
    settings.speclabos_base_url = base_url

    apply_login(settings, _login_result("login-token-1"))
    client = _build_platform(settings)
    client.list_templates()
    apply_login(settings, _login_result("login-token-2"))
    client.list_templates()

    assert handler.authorizations == ["Bearer login-token-1", "Bearer login-token-2"]
    assert settings.speclabos_api_key is None
    assert settings.speclabos_login_token == "login-token-2"
    assert settings.platform_api_key() == "login-token-2"


def test_static_api_key_survives_login_and_stays_first(settings: AppSettings, platform_server) -> None:
    """配置了静态 Key 时登录不覆盖它，平台请求仍用静态 Key。"""
    base_url, handler = platform_server
    settings.platform_provider = "real"
    settings.speclabos_base_url = base_url
    settings.speclabos_api_key = "static-key"

    apply_login(settings, _login_result("login-token-1"))
    client = _build_platform(settings)
    client.list_templates()
    apply_login(settings, _login_result("login-token-2"))
    client.list_templates()

    assert handler.authorizations == ["Bearer static-key", "Bearer static-key"]
    assert settings.speclabos_api_key == "static-key"
    assert settings.speclabos_login_token == "login-token-2"
    assert settings.platform_api_key() == "static-key"


def test_platform_unauthorized_maps_to_401_with_relogin_message(settings: AppSettings) -> None:
    """平台 401 映射成本地 401 + 明确文案 + 错误码，不再当成离线返回 502。"""
    response = _publish(
        settings,
        PlatformUnauthorized("POST http://127.0.0.1:8010/api/smartaccess/devices/sync failed: HTTP 401", authenticated=True),
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "登录已过期，请重新登录", "code": "platform_unauthorized"}


def test_platform_unauthorized_without_token_prompts_login(settings: AppSettings) -> None:
    """没带令牌就被平台 401 时，提示先登录。"""
    response = _publish(
        settings,
        PlatformUnauthorized("POST http://127.0.0.1:8010/api/smartaccess/devices/sync failed: HTTP 401", authenticated=False),
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "尚未登录平台，请先登录", "code": "platform_unauthorized"}


def test_platform_offline_still_maps_to_502(settings: AppSettings) -> None:
    """平台连不上仍是 502，且不带平台认证错误码。"""
    response = _publish(settings, PlatformOffline("POST http://127.0.0.1:8010/api/smartaccess/devices/sync failed: 拒绝连接"))

    assert response.status_code == 502
    assert "code" not in response.json()


def test_auth_status_reports_platform_401_until_relogin(settings: AppSettings, monkeypatch) -> None:
    """后台任务记下的平台 401 能从状态接口读到，重新登录后清除。"""
    platform_auth_state.mark_unauthorized(
        source="POST /api/smartaccess/nodes/heartbeat",
        detail='{"detail":"认证信息无效。"}',
    )
    client, _ = _build_client(settings, with_builder=True)
    status = client.get("/api/auth/status", headers=_headers()).json()
    assert status["platform_unauthorized"] is True
    assert status["logged_in"] is False
    assert client.get("/api/bootstrap", headers=_headers()).json()["platform_unauthorized"] is True

    monkeypatch.setattr(auth_module, "login", lambda _s, u, _p: {"token": "t", "username": u, "role": "", "organization": ""})
    assert client.post("/api/auth/login", json={"username": "a", "password": "x"}, headers=_headers()).status_code == 200

    assert client.get("/api/auth/status", headers=_headers()).json()["platform_unauthorized"] is False
    assert client.get("/api/bootstrap", headers=_headers()).json()["platform_unauthorized"] is False
