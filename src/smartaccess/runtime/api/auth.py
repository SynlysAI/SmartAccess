"""登录端点：网页化登录成功后在当前进程装配运行时。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from smartaccess.runtime.api.deps import attach_runtime
from smartaccess.shared.auth import (
    AuthError,
    apply_login,
    login,
    logout,
    plane_login,
    remember_login_credentials,
)
from smartaccess.shared.config.credentials import (
    LOGIN_METHOD_OPENEVA,
    LOGIN_METHOD_PORTAL,
)
from smartaccess.shared.logging import get_logger
from smartaccess.shared.platform_auth import platform_auth_state

router = APIRouter(prefix="/api/auth")


class LoginRequest(BaseModel):
    """登录请求。"""

    username: str
    password: str


class PlaneLoginRequest(BaseModel):
    """OpenEVA 账号登录请求。"""

    email: str
    password: str


class RuntimeBuilder:
    """运行时装配器：登录成功后由桌面壳注入，负责构造门面与启动后台服务。"""

    def __init__(self) -> None:
        self._build = None
        self._on_built = None

    def register(self, builder, on_built=None) -> None:
        """注册装配函数。

        Args:
            builder: 装配函数，签名为 (settings) -> facade。
            on_built: 可选回调，装配完成后调用，签名为 (facade) -> None，供原生壳挂上门面。
        """
        self._build = builder
        self._on_built = on_built

    def build(self, settings):
        """执行装配并触发回调；未注册时返回 None。"""
        if self._build is None:
            return None
        facade = self._build(settings)
        if self._on_built is not None and facade is not None:
            self._on_built(facade)
        return facade


def _heartbeat_reporter(request: Request):
    """取出心跳上报器：优先应用状态，状态里没有时回落到进程内登记的那一个。

    Args:
        request: 当前请求，用于读写应用状态。

    Returns:
        心跳上报器；本进程没有启动心跳时返回 None。
    """

    from smartaccess.bootstrap.heartbeat import get_active_reporter

    reporter = getattr(request.app.state, "heartbeat", None)
    if reporter is None:
        reporter = get_active_reporter()
        if reporter is not None:
            request.app.state.heartbeat = reporter
    return reporter


def _ensure_heartbeat_running(request: Request) -> None:
    """登录成功后确保心跳在跑：已暂停或已停就恢复。

    Args:
        request: 当前请求，用于读取应用状态里的心跳上报器。
    """

    reporter = _heartbeat_reporter(request)
    if reporter is None:
        return
    try:
        reporter.resume()
    except Exception as exc:  # noqa: BLE001 - 心跳恢复失败不应阻断登录
        get_logger().warning("登录后恢复心跳失败: %s", exc)


def _stop_heartbeat(request: Request) -> None:
    """退出登录时停掉心跳上报。

    配置了静态 SPECLABOS_API_KEY 的机器不靠登录态鉴权，退出登录后心跳照常上报，不能停。

    Args:
        request: 当前请求，用于读取应用状态与配置。
    """

    settings = request.app.state.settings
    if (getattr(settings, "speclabos_api_key", "") or "").strip():
        get_logger().info("已配置静态 SPECLABOS_API_KEY，退出登录后心跳继续上报")
        return
    reporter = _heartbeat_reporter(request)
    if reporter is None:
        return
    try:
        reporter.stop()
    except Exception as exc:  # noqa: BLE001 - 心跳停不掉不应阻断退出登录
        get_logger().warning("退出登录时停止心跳失败: %s", exc)


def _attach_runtime_after_login(request: Request, settings) -> dict:
    """登录成功后装配运行时并返回登录用户信息。

    统一门户登录与 OpenEVA 登录共用这一段，保证两种登录方式进入主界面的流程一致。

    Args:
        request: 当前请求，用于读写应用状态。
        settings: 已写入登录结果的应用配置。

    Returns:
        含 ok 与 user 的字典。

    Raises:
        HTTPException: 503 运行时装配器未注册。
    """
    builder: RuntimeBuilder | None = getattr(request.app.state, "runtime_builder", None)
    if builder is None:
        raise HTTPException(status_code=503, detail="运行时装配器未注册，无法在网页中登录")
    if request.app.state.facade is None:
        facade = builder.build(settings)
        attach_runtime(
            request.app,
            settings=settings,
            facade=facade,
            broker=request.app.state.broker,
            shell=request.app.state.shell,
        )
        # 重新订阅事件总线：登录前 facade 为空，WS 中枢还没有订阅
        resubscribe = getattr(request.app.state, "resubscribe", None)
        if resubscribe is not None:
            resubscribe(facade.subscribe)

    user = {
        "username": settings.speclabos_username,
        "role": settings.speclabos_user_role,
        "organization": settings.speclabos_user_organization,
    }
    # 登录后凭证就位：心跳若因无凭证暂停或已停，这里恢复（退出 401 退避并立即上报一拍）
    _ensure_heartbeat_running(request)
    return {"ok": True, "user": user}


@router.post("/login")
def login_endpoint(payload: LoginRequest, request: Request) -> dict:
    """登录统一门户并装配运行时。

    Args:
        payload: 用户名与密码。
        request: 当前请求，用于读写应用状态。

    Returns:
        登录用户信息。

    Raises:
        HTTPException: 400 参数缺失、401 账号密码错误、409 设备 ID 冲突、503 装配器未注册。
    """
    settings = request.app.state.settings
    if settings is None:
        raise HTTPException(status_code=503, detail="应用尚未初始化完成")
    username = payload.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="请输入用户名")
    if not payload.password:
        raise HTTPException(status_code=400, detail="请输入密码")

    try:
        result = login(settings, username, payload.password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status if exc.status >= 400 else 400, detail=str(exc)) from exc
    apply_login(settings, result)
    # 账号密码加密保存到本机，平台令牌过期（401）时用它自动重新登录；保存失败不影响本次登录
    remember_login_credentials(username, payload.password, LOGIN_METHOD_PORTAL)

    return _attach_runtime_after_login(request, settings)


@router.post("/plane-login")
def plane_login_endpoint(payload: PlaneLoginRequest, request: Request) -> dict:
    """用 OpenEVA（plane）账号登录统一门户并装配运行时。

    Args:
        payload: OpenEVA 账号邮箱与密码。
        request: 当前请求，用于读写应用状态。

    Returns:
        登录用户信息。

    Raises:
        HTTPException: 400 参数缺失、平台返回的错误状态码（401 邮箱或密码错误/账号已禁用、
            403 OpenEVA 已禁用密码登录、429 尝试过于频繁、502 OpenEVA 登录服务不可用、
            503 OpenEVA 账号登录未配置）、409 设备 ID 冲突、503 装配器未注册。
    """
    settings = request.app.state.settings
    if settings is None:
        raise HTTPException(status_code=503, detail="应用尚未初始化完成")
    email = payload.email.strip()
    if not email:
        raise HTTPException(status_code=400, detail="请输入邮箱")
    if not payload.password:
        raise HTTPException(status_code=400, detail="请输入密码")

    try:
        result = plane_login(settings, email, payload.password)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status if exc.status >= 400 else 400, detail=str(exc)) from exc
    apply_login(settings, result)
    # OpenEVA 凭据单独存一条（邮箱 + 密码），平台令牌过期（401）时按当前登录方式走
    # plane-login 自动重新登录；保存失败不影响本次登录，只是退回提示手动重新登录
    remember_login_credentials(email, payload.password, LOGIN_METHOD_OPENEVA)

    return _attach_runtime_after_login(request, settings)


def _stop_collection(request: Request) -> None:
    """停掉正在运行的采集监听。

    复用采集器自身的停止逻辑，不另写一套；没有采集器或没在运行时什么都不做。

    Args:
        request: 当前请求，用于读取应用状态里的采集器。
    """

    collector = getattr(request.app.state, "collector", None)
    if collector is None or not getattr(collector, "is_running", False):
        return
    try:
        collector.stop()
    except Exception as exc:  # noqa: BLE001 - 采集器停不掉不应阻断退出登录
        get_logger().warning("退出登录时停止采集器失败: %s", exc)


@router.post("/logout")
def logout_endpoint(request: Request) -> dict:
    """退出登录：停掉采集监听与心跳上报，清掉登录态、删除本机凭据并复位平台认证状态。

    未登录时调用也返回 ok，不抛错；静态 API Key 与 DataHub Key 是配置项，不动，
    配置了静态 API Key 的机器退出登录后心跳照常上报。

    Args:
        request: 当前请求，用于读写应用状态。

    Returns:
        {"ok": True}。

    Raises:
        HTTPException: 503 应用尚未初始化完成。
    """

    settings = request.app.state.settings
    if settings is None:
        raise HTTPException(status_code=503, detail="应用尚未初始化完成")
    _stop_collection(request)
    _stop_heartbeat(request)
    logout(settings)
    return {"ok": True}


@router.get("/status")
def auth_status(request: Request) -> dict:
    """返回登录状态，以及平台最近是否以 401 拒绝过认证。

    供前端轮询：后台任务（心跳、模板同步等）遇到平台 401 时会记入共享状态，
    前端据此提示重新登录。

    Args:
        request: 当前请求。

    Returns:
        含 logged_in、login_available、platform_unauthorized 与最近一次 401 详情的字典。
    """

    settings = request.app.state.settings
    snapshot = platform_auth_state.snapshot()
    return {
        "logged_in": bool(settings is not None and settings.speclabos_username),
        "login_available": bool(settings is not None and settings.speclabos_base_url),
        "platform_unauthorized": snapshot.unauthorized,
        "detail": snapshot.detail,
        "source": snapshot.source,
        "detected_at": snapshot.detected_at,
    }
