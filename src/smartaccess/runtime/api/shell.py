"""原生壳能力端点。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from smartaccess.runtime.api.app_info import can_apply_update
from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import migration_report_to_dict
from smartaccess.runtime.api.shell_bridge import ShellUnavailable

router = APIRouter(prefix="/api/shell")


class PickPathRequest(BaseModel):
    """文件/目录选择请求。"""

    kind: str = Field(pattern="^(file|dir)$")
    title: str = ""
    file_filter: str = ""


class OpenPathRequest(BaseModel):
    """打开路径请求。"""

    path: str


class QuitRequest(BaseModel):
    """退出请求。"""

    force: bool = False


class ImportLegacyRequest(BaseModel):
    """导入旧工作区请求。"""

    legacy_workspace: str = "workspace"


def _shell_or_503(request: Request):
    shell = request.app.state.shell
    if shell is None:
        raise HTTPException(status_code=503, detail="当前环境不提供原生能力")
    return shell


@router.get("/capabilities")
def capabilities(request: Request) -> dict:
    """返回当前宿主提供的原生能力。"""

    shell = request.app.state.shell
    is_qt = shell is not None and shell.host == "qt"
    return {
        "host": "browser" if shell is None else shell.host,
        "tray_available": bool(shell is not None and shell.tray_available()),
        "can_pick_path": is_qt,
        "can_apply_update": is_qt and can_apply_update(),
    }


@router.post("/hide-to-tray")
def hide_to_tray(request: Request) -> dict:
    """隐藏主窗口到系统托盘。"""

    shell = _shell_or_503(request)
    if not shell.hide_to_tray():
        raise HTTPException(status_code=503, detail="系统托盘不可用")
    return {"ok": True}


@router.post("/pick-path")
def pick_path(payload: PickPathRequest, request: Request) -> dict:
    """弹出系统文件/目录选择对话框。"""

    shell = _shell_or_503(request)
    try:
        path = shell.pick_path(
            kind=payload.kind, title=payload.title, file_filter=payload.file_filter
        )
    except ShellUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"path": path}


@router.post("/open-path")
def open_path(payload: OpenPathRequest, request: Request) -> dict:
    """用系统默认程序打开路径。"""

    shell = _shell_or_503(request)
    return {"ok": shell.open_path(payload.path)}


@router.post("/quit")
def quit_app(payload: QuitRequest, request: Request) -> dict:
    """请求退出应用（有活跃任务时由原生壳确认）。"""

    shell = _shell_or_503(request)
    shell.quit(payload.force)
    return {"ok": True}


@router.post("/import-legacy-workspace")
def import_legacy_workspace(payload: ImportLegacyRequest, request: Request) -> dict:
    """从旧工作区导入可兼容数据。"""

    report = get_facade(request).import_legacy_workspace(payload.legacy_workspace)
    return migration_report_to_dict(report)
