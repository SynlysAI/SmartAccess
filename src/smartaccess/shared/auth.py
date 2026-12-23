"""SpecLabOS 统一门户登录与执行端注册（不依赖 Qt，可供桌面壳与本地 API 共用）。"""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.logging import get_logger
from smartaccess.shared.platform_auth import platform_auth_state

REGISTER_URL = "/api/smartaccess/nodes/register"
LOGIN_URL = "/api/v1/auth/login"


class AuthError(Exception):
    """登录或注册失败；message 已是面向用户的说明。"""

    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def http_post_json(
    url: str,
    payload: dict,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
) -> dict:
    """发送 JSON POST 请求（内网直连，绕过系统代理）。

    Args:
        url: 请求地址。
        payload: JSON 请求体。
        timeout: 超时秒数。
        headers: 可选 HTTP 头。

    Returns:
        JSON 响应字典。

    Raises:
        AuthError: 连接失败或响应不是 JSON。
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request_headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        **(headers or {}),
    }
    req = Request(url, data=body, headers=request_headers, method="POST")
    # SpecLabOS 是内网服务，强制直连，避免系统代理把请求绕到代理软件（如 Clash）
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise AuthError(f"HTTP {exc.code}: {detail[:300]}", status=exc.code) from exc
    except URLError as exc:
        raise AuthError(f"无法连接: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise AuthError("登录响应格式不合法，请稍后重试") from exc


def needs_login(settings: AppSettings) -> bool:
    """判断是否需要登录：配置了平台地址且没有可用凭据。"""

    if not settings.speclabos_base_url:
        return False
    return not (settings.speclabos_api_key or settings.speclabos_username)


def login(settings: AppSettings, username: str, password: str) -> dict:
    """登录统一门户并注册当前执行端。

    Args:
        settings: 应用配置。
        username: 门户用户名。
        password: 门户密码。

    Returns:
        含 token、username、role、organization 的字典。

    Raises:
        AuthError: 登录或注册失败；401/403 为账号密码错误，409 为设备 ID 冲突。
    """
    base_url = (settings.speclabos_base_url or "").rstrip("/")
    try:
        resp = http_post_json(
            f"{base_url}{LOGIN_URL}",
            {"username": username, "password": password},
            timeout=settings.speclabos_timeout_seconds,
        )
    except AuthError as exc:
        if exc.status in (401, 403):
            raise AuthError("用户名或密码错误，请重新输入", status=401) from exc
        get_logger().warning("SmartAccess 登录请求失败: %s", exc)
        raise AuthError("登录请求失败，请检查网络或服务配置后重试") from exc

    data = resp.get("data") if isinstance(resp, dict) else None
    if not isinstance(data, dict):
        raise AuthError("登录响应格式不合法，请稍后重试")
    token = str(data.get("token") or "").strip()
    user = data.get("user")
    if not token or not isinstance(user, dict):
        raise AuthError("登录响应缺少必要信息，请稍后重试")

    register_node(settings, token)
    return {
        "token": token,
        "username": str(user.get("username") or username),
        "role": str(user.get("role") or ""),
        "organization": str(user.get("organization") or ""),
    }


def register_node(settings: AppSettings, token: str) -> None:
    """向平台注册并校验当前执行端。

    Args:
        settings: 应用配置。
        token: 登录后获得的访问令牌。

    Raises:
        AuthError: 未配置设备 ID、ID 冲突或注册请求失败。
    """
    if not settings.device_id:
        raise AuthError("未配置 SMARTACCESS_DEVICE_ID，请先在 .env 中配置唯一执行端 ID")

    from smartaccess.bootstrap.heartbeat import (
        build_device_info,
        build_machine_fingerprint,
    )

    base_url = (settings.speclabos_base_url or "").rstrip("/")
    payload = {
        "node_id": settings.device_id,
        "machine_fingerprint": build_machine_fingerprint(settings),
        "device_info": build_device_info(settings),
    }
    try:
        http_post_json(
            f"{base_url}{REGISTER_URL}",
            payload,
            timeout=settings.speclabos_timeout_seconds,
            headers={"Authorization": f"Bearer {token}"},
        )
    except AuthError as exc:
        if exc.status == 409:
            raise AuthError(
                f"当前 SMARTACCESS_DEVICE_ID 已被另一台电脑注册（{settings.device_id}），"
                "请修改 .env 中的 SMARTACCESS_DEVICE_ID 后重新登录，例如 pc-用户名-机器名",
                status=409,
            ) from exc
        raise AuthError(f"执行端注册检查失败: {exc}") from exc


def apply_login(settings: AppSettings, result: dict) -> None:
    """把登录结果写入配置。

    静态 SPECLABOS_API_KEY 保留（永不过期）且优先于登录 token；
    登录 token 写进独立字段，每次登录都覆盖旧值，这样过期后重新登录能立刻生效。

    Args:
        settings: 应用配置。
        result: login() 的返回值。
    """
    settings.speclabos_login_token = str(result["token"])
    settings.speclabos_username = str(result["username"])
    settings.speclabos_user_role = str(result.get("role") or "")
    settings.speclabos_user_organization = str(result.get("organization") or "")
    settings.platform_provider = "real"
    platform_auth_state.clear()
    get_logger().info("用户 %s 登录成功", settings.speclabos_username)
