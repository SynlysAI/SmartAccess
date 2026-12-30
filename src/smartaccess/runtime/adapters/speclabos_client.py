"""SpecLabOS HTTP platform client.

The client intentionally uses urllib from the standard library so SmartAccess can
call a FastAPI-compatible SpecLabOS service without adding a hard dependency.
"""

from __future__ import annotations

import json
import mimetypes
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urljoin
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from smartaccess.runtime.application.ports import (
    PlatformOffline,
    PlatformUnauthorized,
    TemplateVersionExists,
    TemplateVersionMissing,
)
from smartaccess.shared.platform_auth import platform_auth_state


class _HttpStatusError(Exception):
    """平台返回了非 2xx 状态码（内部使用，交给 _send 区分 401 与其他错误）。"""

    def __init__(self, code: int, detail: str) -> None:
        super().__init__(f"HTTP {code}")
        self.code = code
        self.detail = detail


class SpecLabOSPlatformClient:
    """HTTP implementation of the PlatformClient port."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        api_key_provider: Callable[[], str | None] | None = None,
        reauthenticate: Callable[[str | None], str | None] | None = None,
        timeout_seconds: float = 20.0,
        endpoints: dict[str, str] | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/") + "/"
        self._api_key = api_key
        # 登录 token 在客户端建好之后才写进 settings，provider 让每次请求都取最新值
        self._api_key_provider = api_key_provider
        # 收到 401 时换取新令牌的回调：传入被拒绝的令牌，返回新令牌或 None
        self._reauthenticate = reauthenticate
        self._timeout = timeout_seconds
        # SpecLabOS 是内网服务，强制直连，避免 Windows 系统代理把
        # 内网请求绕到代理软件（如 Clash）导致每个请求多出数秒延迟
        self._opener = build_opener(ProxyHandler({}))
        self._endpoints = {
            "health": "/health",
            "fetch_task": "/smartaccess/tasks/next",
            "fetch_template": "/api/smartaccess/templates/{template_id}/versions/{template_version}",
            "list_templates": "/api/smartaccess/templates",
            "publish_template": "/api/smartaccess/templates/publish",
            "delete_template": "/api/smartaccess/templates/{template_id}/versions/{template_version}",
            "upload_status": "/api/smartaccess/runs/{run_id}/events",
            "upload_logs": "/smartaccess/logs",
            "upload_results": "/smartaccess/results",
            "report_heartbeat": "/api/smartaccess/nodes/heartbeat",
            "register_node": "/api/smartaccess/nodes/register",
            "upload_device_image": "/api/smartaccess/device-images",
            "upload_view_image": "/api/smartaccess/devices/{device_id}/view-images",
            "sync_device": "/api/smartaccess/devices/sync",
            "list_devices": "/api/smartaccess/devices",
            **(endpoints or {}),
        }

    def health(self) -> bool:
        try:
            self._request("GET", self._endpoints["health"])
        except PlatformOffline:
            return False
        return True

    def fetch_task(self) -> dict[str, Any] | None:
        return self._request("GET", self._endpoints["fetch_task"])

    def fetch_template(
        self,
        template_id: str,
        template_version: str,
        source_device_id: str | None = None,
    ) -> dict[str, Any]:
        """拉取指定模板版本，可按执行端 ID 区分同名模板。"""

        path = self._endpoints["fetch_template"].format(
            template_id=quote(template_id, safe=""),
            template_version=quote(template_version, safe=""),
        )
        if source_device_id:
            path = f"{path}?{urlencode({'source_device_id': source_device_id})}"
        try:
            return self._request("GET", path)
        except PlatformOffline as exc:
            if "404" in exc.detail:
                raise TemplateVersionMissing(template_id, template_version) from exc
            raise

    def list_templates(
        self,
        *,
        device_id: str | None = None,
        source_device_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """列出云端模板，按设备 ID 过滤。"""
        path = self._endpoints["list_templates"]
        params = {}
        if device_id:
            params["device_id"] = device_id
        if source_device_id:
            params["source_device_id"] = source_device_id
        if params:
            path = f"{path}?{urlencode(params)}"
        payload = self._request("GET", path)
        return self._extract_template_items(payload)

    @staticmethod
    def _extract_template_items(payload: Any) -> list[dict[str, Any]]:
        """从 SpecLabOS 响应中提取模板列表。

        Args:
            payload: SpecLabOS 模板列表接口响应。

        Returns:
            模板字典列表。
        """

        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if not isinstance(payload, dict):
            return []
        for key in ("items", "templates", "records", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        data = payload.get("data") or payload.get("result")
        if data is payload:
            return []
        return SpecLabOSPlatformClient._extract_template_items(data)

    def publish_template(self, payload: dict[str, Any]) -> dict[str, Any]:
        workflow = dict(payload.get("workflow") or {})
        metadata = workflow.get("metadata", {}) if isinstance(workflow, dict) else {}
        normalized = {
            "template_id": payload["template_id"],
            "template_version": payload["template_version"],
            "workflow_id": str(
                metadata.get("workflow_id") or payload.get("workflow_id") or ""
            ),
            "name": str(metadata.get("workflow_id") or payload["template_id"]),
            "description": str(metadata.get("description") or ""),
            "anchor_profile": str(
                payload.get("anchor_profile") or metadata.get("anchor_profile") or ""
            ),
            "source_device_id": str(
                payload.get("source_device_id") or payload.get("anchor_profile") or ""
            ),
            "published_by": str(payload.get("published_by") or "smartaccess"),
            "workflow": workflow,
        }
        try:
            return self._request("POST", self._endpoints["publish_template"], normalized)
        except PlatformOffline as exc:
            # 平台对「版本已存在且是云端创建的」返回 409，单独翻译出来让站端撤回本地快照
            if "HTTP 409" in exc.detail:
                raise TemplateVersionExists(
                    payload["template_id"], payload["template_version"]
                ) from exc
            raise

    def delete_template(
        self,
        template_id: str,
        template_version: str,
        source_device_id: str | None = None,
    ) -> bool:
        """删除云端模板版本，可按执行端 ID 精确删除同名模板。"""

        path = self._endpoints["delete_template"].format(
            template_id=quote(template_id, safe=""),
            template_version=quote(template_version, safe=""),
        )
        if source_device_id:
            path = f"{path}?{urlencode({'source_device_id': source_device_id})}"
        try:
            self._request("DELETE", path)
        except PlatformOffline as exc:
            if "404" in exc.detail:
                raise TemplateVersionMissing(template_id, template_version) from exc
            raise
        return True

    def upload_status(self, payload: dict[str, Any]) -> bool:
        run_id = quote(
            str(payload.get("run_id") or payload.get("session_id") or ""),
            safe="",
        )
        path = self._endpoints["upload_status"].format(run_id=run_id)
        self._request("POST", path, payload)
        return True

    def upload_run_event(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """上传 SmartAccess 运行事件。

        Args:
            run_id: SpecLabOS 运行 ID。
            payload: 事件载荷。

        Returns:
            平台响应。
        """
        path = f"/api/smartaccess/runs/{quote(run_id, safe='')}/events"
        return self._request("POST", path, payload)

    def upload_logs(self, payload: dict[str, Any]) -> bool:
        self._request("POST", self._endpoints["upload_logs"], payload)
        return True

    def upload_results(self, payload: dict[str, Any]) -> bool:
        self._request("POST", self._endpoints["upload_results"], payload)
        return True

    def report_heartbeat(self, payload: dict[str, Any]) -> bool:
        """上报执行端心跳到 SpecLabOS 平台。

        Args:
            payload: 心跳载荷,包含 node_id、device_info、heartbeat_interval_seconds。

        Returns:
            平台接收成功返回 True。
        """
        self._request("POST", self._endpoints["report_heartbeat"], payload)
        return True

    def register_node(self, payload: dict[str, Any]) -> dict[str, Any]:
        """注册并校验 SmartAccess 执行端节点身份。

        Args:
            payload: 节点注册载荷。

        Returns:
            平台注册响应。
        """

        return self._request("POST", self._endpoints["register_node"], payload)

    def sync_device(self, payload: dict[str, Any]) -> dict[str, Any]:
        """把仪器档案同步到 SpecLabOS。

        Args:
            payload: 包含 device_id、node_id、name、window_title，以及可选的 anchors_revision 与 anchors（锚点配置全量）。

        Returns:
            平台响应。
        """
        return self._request("POST", self._endpoints["sync_device"], payload)

    def list_devices(self) -> list[dict[str, Any]]:
        """列出平台上已接入的全部仪器档案。

        平台按 device_id 唯一保存设备档案，接口不做权限过滤，返回的是全部已接入设备。

        Returns:
            设备档案字典列表；平台上没有设备时为空列表。
        """
        payload = self._request("GET", self._endpoints["list_devices"])
        return self._extract_device_items(payload)

    @staticmethod
    def _extract_device_items(payload: Any) -> list[dict[str, Any]]:
        """从 SpecLabOS 响应中提取设备列表。

        Args:
            payload: SpecLabOS 设备列表接口响应。

        Returns:
            设备字典列表。
        """

        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            items = payload.get("items")
            if isinstance(items, list):
                return [item for item in items if isinstance(item, dict)]
        return []

    def upload_device_image(
        self,
        source_device_id: str,
        image_path: str,
    ) -> dict[str, Any]:
        """上传执行端设备图片到 SpecLabOS。

        Args:
            source_device_id: 当前执行端 ID。
            image_path: 本地设备图片路径。

        Returns:
            平台响应。
        """
        path = Path(image_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(image_path)
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        body, multipart_type = self._build_multipart(
            [("source_device_id", source_device_id)],
            "file",
            f"device-image{path.suffix.lower()}",
            content_type,
            path.read_bytes(),
        )
        return self._send(
            "POST",
            self._endpoints["upload_device_image"],
            body,
            content_type=multipart_type,
        )

    def upload_view_image(
        self,
        device_id: str,
        view_id: str,
        data: bytes,
        *,
        filename: str = "capture.png",
        anchors_revision: str = "",
    ) -> dict[str, Any]:
        """上传设备某个视图的校准截图到 SpecLabOS。

        Args:
            device_id: 仪器设备 ID。
            view_id: 视图 ID。
            data: PNG 截图字节。
            filename: 上传文件名。
            anchors_revision: 截图对应的锚点配置版本号。

        Returns:
            平台响应。
        """
        path = self._endpoints["upload_view_image"].format(
            device_id=quote(device_id, safe="")
        )
        body, multipart_type = self._build_multipart(
            [("view_id", view_id), ("anchors_revision", anchors_revision)],
            "file",
            filename,
            "image/png",
            data,
        )
        return self._send("POST", path, body, content_type=multipart_type)

    @staticmethod
    def _build_multipart(
        fields: list[tuple[str, str]],
        file_field: str,
        filename: str,
        content_type: str,
        content: bytes,
    ) -> tuple[bytes, str]:
        """拼装 multipart/form-data 请求体。

        Args:
            fields: 普通表单字段，每项为 (字段名, 值)。
            file_field: 文件字段名。
            filename: 上传文件名。
            content_type: 文件 MIME 类型。
            content: 文件字节内容。

        Returns:
            (请求体字节, 含 boundary 的 Content-Type)。
        """
        boundary = f"----SmartAccessBoundary{uuid4().hex}"
        parts = [
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"'
                f"\r\n\r\n{value}\r\n"
            ).encode("utf-8")
            for name, value in fields
        ]
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{file_field}"; '
                f'filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode("utf-8")
        )
        parts.append(content)
        parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        return b"".join(parts), f"multipart/form-data; boundary={boundary}"

    def _current_api_key(self) -> str | None:
        """取本次请求要用的令牌。

        静态 api_key 优先（与 apply_login 保留静态令牌的语义一致）；
        没有静态令牌时才向 provider 取最新值（登录后写进 settings 的 token）。

        Returns:
            令牌字符串；两者都没有时返回 None。
        """

        if self._api_key:
            return self._api_key
        if self._api_key_provider is None:
            return None
        return self._api_key_provider()

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        """发送 JSON 请求并解析响应。

        Args:
            method: HTTP 方法。
            path: 请求路径。
            payload: JSON 请求体。

        Returns:
            平台响应。
        """
        body = None
        content_type = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            content_type = "application/json"
        return self._send(method, path, body, content_type=content_type)

    def _send(
        self,
        method: str,
        path: str,
        body: bytes | None,
        *,
        content_type: str | None = None,
    ) -> Any:
        """发送 HTTP 请求并解析 JSON 响应；遇到 401 时自动重新登录并重试一次。

        Args:
            method: HTTP 方法。
            path: 请求路径。
            body: 请求体字节。
            content_type: 请求体 MIME 类型。

        Returns:
            平台响应。

        Raises:
            PlatformUnauthorized: 平台以 401 拒绝了令牌，且没能换到新令牌（重试也只重试一次）。
            PlatformOffline: 连接失败或平台返回了其他错误状态码。
        """
        url = urljoin(self._base_url, path.lstrip("/"))
        headers = {"Accept": "application/json"}
        if content_type:
            headers["Content-Type"] = content_type
        api_key = self._current_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        try:
            raw = self._open(url, method, body, headers)
        except _HttpStatusError as exc:
            if exc.code != 401:
                raise PlatformOffline(
                    f"{method} {url} failed: HTTP {exc.code} {exc.detail}"
                ) from exc
            # 令牌过期：用本机保存的账号密码重新登录换新令牌，成功后只重试这一次请求
            refreshed = (
                self._reauthenticate(api_key) if self._reauthenticate is not None else None
            )
            if not refreshed:
                self._raise_unauthorized(method, url, path, exc.detail, api_key)
            headers["Authorization"] = f"Bearer {refreshed}"
            try:
                raw = self._open(url, method, body, headers)
            except _HttpStatusError as retry_exc:
                if retry_exc.code != 401:
                    raise PlatformOffline(
                        f"{method} {url} failed: HTTP {retry_exc.code} {retry_exc.detail}"
                    ) from retry_exc
                self._raise_unauthorized(method, url, path, retry_exc.detail, refreshed)
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {"raw": raw.decode("utf-8", errors="replace")}

    def _open(
        self,
        url: str,
        method: str,
        body: bytes | None,
        headers: dict[str, str],
    ) -> bytes:
        """发送一次 HTTP 请求并返回响应体字节。

        Args:
            url: 完整请求地址。
            method: HTTP 方法。
            body: 请求体字节；没有请求体时为 None。
            headers: 请求头。

        Returns:
            响应体字节。

        Raises:
            _HttpStatusError: 平台返回了非 2xx 状态码。
            PlatformOffline: 连接失败。
        """
        req = Request(url, data=body, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self._timeout) as resp:  # noqa: S310 - user-configured local/API endpoint
                return resp.read()
        except HTTPError as exc:
            raise _HttpStatusError(
                exc.code,
                exc.read().decode("utf-8", errors="replace"),
            ) from exc
        except URLError as exc:
            raise PlatformOffline(f"{method} {url} failed: {exc.reason}") from exc

    def _raise_unauthorized(
        self,
        method: str,
        url: str,
        path: str,
        detail: str,
        api_key: str | None,
    ) -> NoReturn:
        """记录平台 401 并抛出 PlatformUnauthorized。

        401 是「凭据不被接受」，不是「连不上」：单独抛出，让本地 API 提示重新登录。

        Args:
            method: HTTP 方法。
            url: 完整请求地址。
            path: 请求路径。
            detail: 平台返回的原始错误信息。
            api_key: 本次请求实际使用的令牌。

        Raises:
            PlatformUnauthorized: 始终抛出。
        """
        # 请求发出后令牌已被重新登录替换时，这次 401 属于旧令牌，不记入状态
        stale = bool(api_key) and api_key != self._current_api_key()
        newly_detected = (
            False
            if stale
            else platform_auth_state.mark_unauthorized(
                source=f"{method} {path}",
                detail=detail,
            )
        )
        raise PlatformUnauthorized(
            f"{method} {url} failed: HTTP 401 {detail}",
            authenticated=bool(api_key),
            newly_detected=newly_detected,
        )

