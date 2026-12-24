"""SpecLabOS 统一门户登录与执行端注册（不依赖 Qt，可供桌面壳与本地 API 共用）。"""

from __future__ import annotations

import json
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from smartaccess.shared.config.credentials import (
    LOGIN_METHOD_OPENEVA,
    LOGIN_METHOD_PORTAL,
    clear_credentials,
    load_active_method,
    load_credentials,
    save_credentials,
)
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.logging import get_logger
from smartaccess.shared.platform_auth import platform_auth_state

REGISTER_URL = "/api/smartaccess/nodes/register"
LOGIN_URL = "/api/v1/auth/login"
# OpenEVA（plane）账号登录：凭据校验与临时账号创建都在 SpecLabOS 侧完成，
# 这里的 plane 地址只在 SpecLabOS 配（PLANE_BASE_URL），本端不持有也不需要
PLANE_LOGIN_URL = "/api/v1/auth/plane-login"

# 自动重新登录的冷却时间：同一进程内两次重新登录尝试至少间隔这么多秒，
# 避免令牌失效期间多个后台任务反复刷平台的登录接口
RELOGIN_COOLDOWN_SECONDS = 60.0

# 自动重新登录的进程内状态；锁保证同一时刻只有一个线程去重新登录，其余线程等它换好令牌
RELOGIN_LOCK = threading.Lock()
LAST_RELOGIN_ATTEMPT: float | None = None
# 保存的账号密码已被平台明确拒绝（密码改了或账号被禁），或本次登录的密码没能保存
# （见 disable_auto_relogin），直到用户手动重新登录前不再重试
CREDENTIALS_REJECTED = False
# 本进程内最近一次成功登录的方式；为空时以凭据文件里记录的方式为准
CURRENT_LOGIN_METHOD: str | None = None


class AuthError(Exception):
    """登录或注册失败；message 已是面向用户的说明。"""

    def __init__(
        self,
        message: str,
        *,
        status: int = 400,
        server_detail: str = "",
    ) -> None:
        super().__init__(message)
        self.status = status
        # 平台在错误响应里给出的说明（如「邮箱或密码错误」）；取不到时为空字符串
        self.server_detail = server_detail


def extract_error_detail(body: str) -> str:
    """从平台错误响应体里取出面向用户的说明文字。

    Args:
        body: 平台错误响应的原始文本。

    Returns:
        响应里 detail（其次 message）字段的文本；响应不是 JSON 或两个字段都没有时返回空字符串。
    """
    try:
        parsed = json.loads(body)
    except (json.JSONDecodeError, ValueError):
        return ""
    if not isinstance(parsed, dict):
        return ""
    for key in ("detail", "message"):
        value = parsed.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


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
        raise AuthError(
            f"HTTP {exc.code}: {detail[:300]}",
            status=exc.code,
            server_detail=extract_error_detail(detail),
        ) from exc
    except URLError as exc:
        raise AuthError(f"无法连接: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise AuthError("登录响应格式不合法，请稍后重试") from exc


def needs_login(settings: AppSettings) -> bool:
    """判断是否需要登录：配置了平台地址且没有可用凭据。"""

    if not settings.speclabos_base_url:
        return False
    return not (settings.speclabos_api_key or settings.speclabos_username)


def _complete_login(settings: AppSettings, resp: object, fallback_name: str) -> dict:
    """校验登录响应、注册当前执行端并整理登录结果。

    统一门户登录与 OpenEVA 登录拿到的响应结构完全一致，收尾流程也完全一致，
    所以两种登录方式共用这一段。

    Args:
        settings: 应用配置。
        resp: 平台返回的 JSON 响应。
        fallback_name: 响应里没有用户名时使用的兜底名称。

    Returns:
        含 token、username、role、organization 的字典。

    Raises:
        AuthError: 响应格式不合法或执行端注册失败。
    """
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
        "username": str(user.get("username") or fallback_name),
        "role": str(user.get("role") or ""),
        "organization": str(user.get("organization") or ""),
    }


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

    return _complete_login(settings, resp, username)


def plane_login(settings: AppSettings, email: str, password: str) -> dict:
    """用 OpenEVA（plane）账号登录统一门户并注册当前执行端。

    与 login() 只在凭据类型上不同：这里送邮箱而不是用户名，OpenEVA 账号的校验与
    临时账号创建都由 SpecLabOS 完成；拿到令牌后的执行端注册与结果整理完全一致。

    Args:
        settings: 应用配置。
        email: OpenEVA 账号邮箱。
        password: OpenEVA 账号密码。

    Returns:
        含 token、username、role、organization 的字典。

    Raises:
        AuthError: 登录或注册失败；平台给出的说明（如「邮箱或密码错误」「尝试过于频繁，请稍后再试」）
            原样透出，状态码与平台一致（401/403/429/502/503），409 为设备 ID 冲突。
    """
    base_url = (settings.speclabos_base_url or "").rstrip("/")
    try:
        resp = http_post_json(
            f"{base_url}{PLANE_LOGIN_URL}",
            {"email": email, "password": password},
            timeout=settings.speclabos_timeout_seconds,
        )
    except AuthError as exc:
        if exc.server_detail:
            # 平台已经给出面向用户的说明，原样透出，不改写文案也不改状态码
            raise AuthError(exc.server_detail, status=exc.status) from exc
        get_logger().warning("OpenEVA 登录请求失败: %s", exc)
        raise AuthError(
            "登录请求失败，请检查网络或服务配置后重试", status=exc.status
        ) from exc

    return _complete_login(settings, resp, email)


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


def remember_login_credentials(
    account: str,
    password: str,
    method: str = LOGIN_METHOD_PORTAL,
) -> bool:
    """手动登录成功后按登录方式加密保存账号密码，并重置自动重新登录的冷却与拒绝状态。

    保存失败不影响登录本身：此时停用自动重新登录，平台令牌过期后提示用户手动重新登录，
    不会用旧密码或别的账号悄悄换掉当前身份。

    Args:
        account: 门户用户名或 OpenEVA 邮箱。
        password: 登录密码。
        method: 登录方式，门户账号或 OpenEVA 账号。

    Returns:
        凭据保存成功返回 True；保存失败返回 False。
    """

    global LAST_RELOGIN_ATTEMPT, CREDENTIALS_REJECTED, CURRENT_LOGIN_METHOD
    with RELOGIN_LOCK:
        LAST_RELOGIN_ATTEMPT = None
        CREDENTIALS_REJECTED = False
        CURRENT_LOGIN_METHOD = method
    if save_credentials(account, password, method):
        return True
    # 这次登录的密码没落盘：停用自动重新登录，退回提示用户手动重新登录
    disable_auto_relogin()
    return False


def disable_auto_relogin() -> None:
    """停用基于本机保存账号密码的自动重新登录。

    只停用、不删除已保存的凭据；下次手动登录成功后会重新启用。
    """
    global LAST_RELOGIN_ATTEMPT, CREDENTIALS_REJECTED
    with RELOGIN_LOCK:
        LAST_RELOGIN_ATTEMPT = None
        CREDENTIALS_REJECTED = True


def logout(settings: AppSettings) -> None:
    """退出登录：清掉内存里的登录态、删除本机保存的凭据并复位自动续期状态。

    静态 API Key 与 DataHub Key 是配置项，不动。删除凭据后重启软件不会自动登录，
    下次需要重新输入密码；自动续期的冷却、拒绝标记与当前登录方式一并复位，
    避免退出后立刻又用残留状态去重登。

    Args:
        settings: 应用配置。
    """

    global LAST_RELOGIN_ATTEMPT, CREDENTIALS_REJECTED, CURRENT_LOGIN_METHOD
    settings.speclabos_login_token = None
    settings.speclabos_username = ""
    settings.speclabos_user_role = ""
    settings.speclabos_user_organization = ""
    clear_credentials()
    with RELOGIN_LOCK:
        LAST_RELOGIN_ATTEMPT = None
        CREDENTIALS_REJECTED = False
        CURRENT_LOGIN_METHOD = None
    platform_auth_state.clear()
    get_logger().info("用户已退出登录")


def current_login_method() -> str:
    """返回当前登录方式：进程内最近一次成功登录优先，其次凭据文件里记录的方式。

    凭据会跨重启保留，但当前身份由最近一次成功登录决定，所以进程内记录优先于
    凭据文件；进程刚启动、还没登录过时以凭据文件里记录的方式为准。

    Returns:
        登录方式标识（门户账号或 OpenEVA 账号）。
    """

    if CURRENT_LOGIN_METHOD:
        return CURRENT_LOGIN_METHOD
    return load_active_method()


def relogin_after_unauthorized(
    settings: AppSettings,
    failed_token: str | None = None,
) -> str | None:
    """平台返回 401 后，用本机保存的账号密码按当前登录方式自动重新登录换取新令牌。

    只在配置了平台地址、没有静态 API Key 且本机存有当前登录方式的账号密码时才会重新登录：
    门户账号走 login()，OpenEVA 账号走 plane_login()。同一进程内两次尝试至少间隔
    RELOGIN_COOLDOWN_SECONDS 秒（plane 侧按每分钟每 IP 限流，自动重登必须受这个冷却保护）；
    账号密码被平台明确拒绝（401/403）后不再重试，直到用户手动重新登录。

    Args:
        settings: 应用配置。
        failed_token: 被平台拒绝的令牌；用于识别其他线程已经换好的新令牌。

    Returns:
        可用于重试的新令牌；不需要或无法重新登录时返回 None。
    """

    global LAST_RELOGIN_ATTEMPT, CREDENTIALS_REJECTED, CURRENT_LOGIN_METHOD
    if (settings.speclabos_api_key or "").strip():
        # 静态 Key 永不过期且优先级最高，401 只能说明它被平台拒绝，重新登录无济于事
        return None
    if not (settings.speclabos_base_url or "").strip():
        return None

    with RELOGIN_LOCK:
        current = settings.platform_api_key()
        if failed_token and current and current != failed_token:
            # 等锁期间别的线程已经重新登录，本次请求直接改用新令牌
            return current
        if CREDENTIALS_REJECTED:
            return None
        now = time.monotonic()
        if (
            LAST_RELOGIN_ATTEMPT is not None
            and now - LAST_RELOGIN_ATTEMPT < RELOGIN_COOLDOWN_SECONDS
        ):
            return None
        method = current_login_method()
        saved = load_credentials(method)
        if saved is None:
            return None
        account, password = saved
        LAST_RELOGIN_ATTEMPT = now
        try:
            if method == LOGIN_METHOD_OPENEVA:
                result = plane_login(settings, account, password)
            else:
                result = login(settings, account, password)
        except AuthError as exc:
            if exc.status in (401, 403):
                CREDENTIALS_REJECTED = True
            get_logger().warning("平台 401 后自动重新登录失败: %s", exc)
            platform_auth_state.mark_unauthorized(source="自动重新登录", detail=str(exc))
            return None
        apply_login(settings, result)
        CURRENT_LOGIN_METHOD = method
        get_logger().info("平台 401 后已自动重新登录并换取新令牌")
        return settings.platform_api_key() or None
