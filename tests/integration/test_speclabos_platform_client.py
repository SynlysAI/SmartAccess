"""SpecLabOS 平台客户端测试。"""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import socket
from threading import Thread
from urllib.parse import quote

import pytest

from smartaccess.runtime.adapters.speclabos_client import SpecLabOSPlatformClient
from smartaccess.runtime.application.ports import (
    PlatformOffline,
    PlatformUnauthorized,
    TemplateVersionExists,
)
from smartaccess.shared.platform_auth import platform_auth_state, unauthorized_message


@pytest.fixture(autouse=True)
def _reset_platform_auth_state():
    """每个用例前后清空平台认证状态，避免用例之间互相影响。"""

    platform_auth_state.clear()
    yield
    platform_auth_state.clear()


@contextmanager
def _serve(handler):
    """在随机端口上启动测试 HTTP 服务。

    Args:
        handler: 处理请求的 handler 类。

    Yields:
        服务的根地址，形如 http://127.0.0.1:端口。
    """

    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


class CaptureHandler(BaseHTTPRequestHandler):
    """捕获 HTTP 请求的测试 handler。"""

    payloads: list[dict] = []

    def do_POST(self):  # noqa: N802
        """处理 POST 请求。"""
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        payload = json.loads(body.decode("utf-8"))
        self.__class__.payloads.append({"path": self.path, "payload": payload})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"ok": True, **payload}).encode("utf-8"))

    def log_message(self, format, *args):  # noqa: A002
        """关闭测试 HTTP 日志。"""
        return None


class CaptureMultipartHandler(BaseHTTPRequestHandler):
    """捕获 multipart 设备图片上传请求的测试 handler。"""

    requests: list[dict] = []

    def do_POST(self):  # noqa: N802
        """处理 multipart POST 请求。"""
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.__class__.requests.append(
            {
                "path": self.path,
                "content_type": self.headers.get("Content-Type", ""),
                "authorization": self.headers.get("Authorization", ""),
                "body": body,
            }
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps(
                {
                    "ok": True,
                    "image_url": "/api/device-images/smartaccess-device-abc",
                }
            ).encode("utf-8")
        )

    def log_message(self, format, *args):  # noqa: A002
        """关闭测试 HTTP 日志。"""

        return None


class ListTemplatesHandler(BaseHTTPRequestHandler):
    """返回嵌套模板列表的测试 handler。"""

    paths: list[str] = []

    def do_GET(self):  # noqa: N802
        """处理 GET 请求。"""

        self.__class__.paths.append(self.path)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps(
                {
                    "data": {
                        "items": [
                            {
                                "template_id": "tpl_weixin",
                                "template_version": "1.0.0",
                            }
                        ]
                    }
                }
            ).encode("utf-8")
        )

    def log_message(self, format, *args):  # noqa: A002
        """关闭测试 HTTP 日志。"""

        return None


class ConflictHandler(BaseHTTPRequestHandler):
    """对模板发布返回 409 的测试 handler。"""

    def do_POST(self):  # noqa: N802
        """处理 POST 请求。"""

        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(409)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(
            json.dumps({"detail": "tpl_weixin@1.0.0 已由平台创建，不能用站端发布覆盖"}).encode(
                "utf-8"
            )
        )

    def log_message(self, format, *args):  # noqa: A002
        """关闭测试 HTTP 日志。"""

        return None


def test_publish_template_conflict_raises_version_exists() -> None:
    """平台对云端创建的模板版本返回 409 时，翻译成 TemplateVersionExists。"""
    server = HTTPServer(("127.0.0.1", 0), ConflictHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = SpecLabOSPlatformClient(base_url=f"http://127.0.0.1:{server.server_port}")

    with pytest.raises(TemplateVersionExists) as exc_info:
        client.publish_template(
            {"template_id": "tpl_weixin", "template_version": "1.0.0", "workflow": {}}
        )

    server.shutdown()
    assert exc_info.value.template_id == "tpl_weixin"
    assert exc_info.value.template_version == "1.0.0"


def test_publish_template_posts_smartaccess_endpoint() -> None:
    """验证模板发布调用 SpecLabOS SmartAccess 模板接口。"""
    CaptureHandler.payloads = []
    server = HTTPServer(("127.0.0.1", 0), CaptureHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = SpecLabOSPlatformClient(base_url=f"http://127.0.0.1:{server.server_port}")

    result = client.publish_template(
        {
            "template_id": "tpl_weixin",
            "template_version": "1.0.0",
            "anchor_profile": "weixin",
            "workflow": {
                "metadata": {"workflow_id": "wf_weixin"},
                "steps": [{"id": "open"}],
            },
        }
    )

    server.shutdown()
    sent_payload = CaptureHandler.payloads[-1]["payload"]
    assert result["ok"] is True
    assert CaptureHandler.payloads[-1]["path"] == "/api/smartaccess/templates/publish"
    assert sent_payload["workflow_id"] == "wf_weixin"
    assert sent_payload["name"] == "wf_weixin"
    assert sent_payload["anchor_profile"] == "weixin"
    assert sent_payload["source_device_id"] == "weixin"
    assert sent_payload["published_by"] == "smartaccess"


def test_upload_device_image_posts_multipart(tmp_path) -> None:
    """验证设备图片通过 multipart 上传到 SpecLabOS。"""
    CaptureMultipartHandler.requests = []
    server = HTTPServer(("127.0.0.1", 0), CaptureMultipartHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = SpecLabOSPlatformClient(
        base_url=f"http://127.0.0.1:{server.server_port}",
        api_key="test-token",
    )
    image_path = tmp_path / "device.png"
    image_path.write_bytes(b"fake-png-content")

    result = client.upload_device_image("pc-workstation", str(image_path))

    server.shutdown()
    request = CaptureMultipartHandler.requests[-1]
    assert result["ok"] is True
    assert request["path"] == "/api/smartaccess/device-images"
    assert request["content_type"].startswith("multipart/form-data; boundary=")
    assert request["authorization"] == "Bearer test-token"
    assert b'name="source_device_id"' in request["body"]
    assert b"pc-workstation" in request["body"]
    assert b'filename="device-image.png"' in request["body"]
    assert b"fake-png-content" in request["body"]


def test_upload_view_image_posts_multipart_to_device_endpoint() -> None:
    """视图截图以 multipart 上传到设备的视图截图接口，设备 ID 按路径段转义。"""
    CaptureMultipartHandler.requests = []
    server = HTTPServer(("127.0.0.1", 0), CaptureMultipartHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = SpecLabOSPlatformClient(
        base_url=f"http://127.0.0.1:{server.server_port}",
        api_key="test-token",
    )

    result = client.upload_view_image(
        "电阻仪/dev",
        "main",
        b"capture-bytes",
        anchors_revision="sha256:abc",
    )

    server.shutdown()
    request = CaptureMultipartHandler.requests[-1]
    assert result["ok"] is True
    device_segment = quote("电阻仪/dev", safe="")
    assert request["path"] == (
        f"/api/smartaccess/devices/{device_segment}/view-images"
    )
    assert request["content_type"].startswith("multipart/form-data; boundary=")
    assert request["authorization"] == "Bearer test-token"
    assert b'name="view_id"\r\n\r\nmain\r\n' in request["body"]
    assert b'name="anchors_revision"\r\n\r\nsha256:abc\r\n' in request["body"]
    assert b'filename="capture.png"' in request["body"]
    assert b"capture-bytes" in request["body"]


def test_list_templates_extracts_nested_items() -> None:
    """验证模板列表兼容 data.items 包装响应。"""

    ListTemplatesHandler.paths = []
    server = HTTPServer(("127.0.0.1", 0), ListTemplatesHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = SpecLabOSPlatformClient(base_url=f"http://127.0.0.1:{server.server_port}")

    templates = client.list_templates(source_device_id="pc-xiaoxu")

    server.shutdown()
    assert ListTemplatesHandler.paths[-1].endswith(
        "/api/smartaccess/templates?source_device_id=pc-xiaoxu"
    )
    assert templates == [{"template_id": "tpl_weixin", "template_version": "1.0.0"}]


class UnauthorizedHandler(BaseHTTPRequestHandler):
    """对所有请求返回 401 的测试 handler，并记录请求带的认证头。"""

    authorizations: list[str] = []

    def _reject(self) -> None:
        """返回 401 认证信息无效。"""

        self.__class__.authorizations.append(self.headers.get("Authorization", ""))
        self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
        self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"detail": "认证信息无效。"}).encode("utf-8"))

    def do_GET(self):  # noqa: N802
        """处理 GET 请求。"""

        self._reject()

    def do_POST(self):  # noqa: N802
        """处理 POST 请求。"""

        self._reject()

    def log_message(self, format, *args):  # noqa: A002
        """关闭测试 HTTP 日志。"""

        return None


class AuthorizationHandler(BaseHTTPRequestHandler):
    """返回空模板列表并记录认证头的测试 handler。"""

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


class ServerErrorHandler(BaseHTTPRequestHandler):
    """对所有请求返回 500 的测试 handler。"""

    def do_GET(self):  # noqa: N802
        """处理 GET 请求。"""

        self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"detail": "internal error"}).encode("utf-8"))

    def log_message(self, format, *args):  # noqa: A002
        """关闭测试 HTTP 日志。"""

        return None


def test_platform_401_raises_unauthorized_instead_of_offline() -> None:
    """平台返回 401 时抛 PlatformUnauthorized（不是离线），并把状态记入共享状态。"""
    UnauthorizedHandler.authorizations = []
    with _serve(UnauthorizedHandler) as base_url:
        client = SpecLabOSPlatformClient(base_url=base_url, api_key="expired-token")
        with pytest.raises(PlatformUnauthorized) as first:
            client.list_templates()
        with pytest.raises(PlatformUnauthorized) as second:
            client.list_templates()

    exc = first.value
    assert not isinstance(exc, PlatformOffline)
    assert exc.authenticated is True
    assert exc.newly_detected is True
    assert second.value.newly_detected is False
    assert "HTTP 401" in exc.detail
    assert UnauthorizedHandler.authorizations == ["Bearer expired-token", "Bearer expired-token"]
    snapshot = platform_auth_state.snapshot()
    assert snapshot.unauthorized is True
    assert snapshot.source == "GET /api/smartaccess/templates"
    assert unauthorized_message(exc.authenticated) == "登录已过期，请重新登录"


def test_platform_401_without_token_reports_not_authenticated() -> None:
    """没带令牌就被 401 时，异常标记为未认证，界面提示先登录。"""
    UnauthorizedHandler.authorizations = []
    with _serve(UnauthorizedHandler) as base_url:
        client = SpecLabOSPlatformClient(base_url=base_url)
        with pytest.raises(PlatformUnauthorized) as exc_info:
            client.list_templates()

    assert UnauthorizedHandler.authorizations == [""]
    assert exc_info.value.authenticated is False
    assert unauthorized_message(exc_info.value.authenticated) == "尚未登录平台，请先登录"


def test_unreachable_platform_still_raises_offline() -> None:
    """连不上平台仍是 PlatformOffline，且不会把状态记成登录过期。"""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    client = SpecLabOSPlatformClient(base_url=f"http://127.0.0.1:{port}", api_key="k")
    with pytest.raises(PlatformOffline) as exc_info:
        client.list_templates()

    assert not isinstance(exc_info.value, PlatformUnauthorized)
    assert platform_auth_state.snapshot().unauthorized is False


def test_platform_server_error_still_raises_offline() -> None:
    """平台返回 500 等非 401 错误时仍是 PlatformOffline。"""
    with _serve(ServerErrorHandler) as base_url:
        client = SpecLabOSPlatformClient(base_url=base_url, api_key="k")
        with pytest.raises(PlatformOffline) as exc_info:
            client.list_templates()

    assert not isinstance(exc_info.value, PlatformUnauthorized)
    assert platform_auth_state.snapshot().unauthorized is False


def test_provider_token_is_read_for_every_request() -> None:
    """每次请求都向 provider 取令牌：重新登录后立刻带新 token。"""
    AuthorizationHandler.authorizations = []
    tokens = iter(["login-token-1", "login-token-2"])
    with _serve(AuthorizationHandler) as base_url:
        client = SpecLabOSPlatformClient(
            base_url=base_url,
            api_key_provider=lambda: next(tokens),
        )
        client.list_templates()
        client.list_templates()

    assert AuthorizationHandler.authorizations == [
        "Bearer login-token-1",
        "Bearer login-token-2",
    ]


def test_static_api_key_takes_precedence_over_provider() -> None:
    """静态 api_key 存在时优先使用，不被登录 token 覆盖。"""
    AuthorizationHandler.authorizations = []
    with _serve(AuthorizationHandler) as base_url:
        client = SpecLabOSPlatformClient(
            base_url=base_url,
            api_key="static-key",
            api_key_provider=lambda: "login-token",
        )
        client.list_templates()

    assert AuthorizationHandler.authorizations == ["Bearer static-key"]


def test_401_from_token_replaced_during_request_does_not_flag_state() -> None:
    """请求在途时用户已重新登录：这次 401 属于旧令牌，不把状态记成过期。"""
    UnauthorizedHandler.authorizations = []
    tokens = iter(["old-token", "new-token"])
    with _serve(UnauthorizedHandler) as base_url:
        client = SpecLabOSPlatformClient(
            base_url=base_url,
            api_key_provider=lambda: next(tokens, "new-token"),
        )
        with pytest.raises(PlatformUnauthorized) as exc_info:
            client.list_templates()

    assert UnauthorizedHandler.authorizations == ["Bearer old-token"]
    assert exc_info.value.newly_detected is False
    assert platform_auth_state.snapshot().unauthorized is False
