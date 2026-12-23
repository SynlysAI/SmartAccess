"""应用信息与运行时状态端点。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from smartaccess import (
    APP_NAME,
    RELEASE_CHANNEL,
    RELEASE_DATE,
    VERSION_DISPLAY,
    __version__,
)
from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import status_to_dict
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.platform_auth import platform_auth_state

router = APIRouter(prefix="/api")


def can_apply_update() -> bool:
    """判断是否运行在可覆盖的打包目录中（无 Qt 依赖，失败按 False 处理）。"""

    try:
        from smartaccess.desktop.shell.updater import can_apply_update as _check

        return bool(_check())
    except Exception:  # noqa: BLE001 - 更新能力探测失败不应影响启动
        return False


@router.get("/bootstrap")
def bootstrap(request: Request) -> dict:
    """返回前端启动所需的应用信息。"""

    settings: AppSettings | None = request.app.state.settings
    shell = request.app.state.shell
    user = None
    if settings is not None:
        user = {
            "username": settings.speclabos_username,
            "role": settings.speclabos_user_role,
            "organization": settings.speclabos_user_organization,
        }
    # 只有桌面壳注册了运行时装配器且运行时尚未装配时，才需要走网页登录
    auth_required = (
        settings is not None
        and getattr(request.app.state, "runtime_builder", None) is not None
        and request.app.state.facade is None
    )
    return {
        "app_name": APP_NAME,
        "version": __version__,
        "version_display": VERSION_DISPLAY,
        "release_channel": RELEASE_CHANNEL,
        "release_date": RELEASE_DATE,
        "env_file_exists": AppSettings.env_file_exists(),
        "auth_required": auth_required,
        "login_available": bool(settings is not None and settings.speclabos_base_url),
        "logged_in": bool(settings is not None and settings.speclabos_username),
        "platform_unauthorized": platform_auth_state.snapshot().unauthorized,
        "user": user,
        "runtime_ready": request.app.state.facade is not None,
        "tray_available": bool(shell is not None and shell.tray_available()),
        "can_apply_update": can_apply_update(),
        "host": "browser" if shell is None else shell.host,
        "workspace_dir": str(settings.workspace_dir) if settings else "",
        "device_id": settings.device_id if settings else "",
    }


@router.get("/status")
def status(request: Request) -> dict:
    """返回运行时提供方状态摘要。"""

    return status_to_dict(get_facade(request).status())
