"""SpecLabOS 平台客户端测试。"""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
from urllib.parse import quote

import pytest

from smartaccess.runtime.adapters.speclabos_client import SpecLabOSPlatformClient
from smartaccess.runtime.application.ports import TemplateVersionExists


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
