"""检查、下载与安装更新端点。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from smartaccess import VERSION_DISPLAY, __version__
from smartaccess.desktop.shell import updater
from smartaccess.runtime.api.app_info import can_apply_update

router = APIRouter(prefix="/api/updates")


class DownloadRequest(BaseModel):
    """下载指定版本的发布包。"""

    version: str


class InstallRequest(BaseModel):
    """安装已下载的发布包。"""

    path: str


def _release_dict(release: updater.ReleaseAsset | None) -> dict | None:
    if release is None:
        return None
    return {
        "version": release.version,
        "name": release.name,
        "download_url": release.download_url,
        "size": release.size,
    }


@router.post("/check")
def check() -> dict:
    """读取 GitHub 最新正式发布并比较版本。"""

    release = updater.fetch_latest_release()
    can_apply = can_apply_update()
    newer = updater.is_newer_version(release.version)
    if not newer:
        message = f"当前已是最新版本 {VERSION_DISPLAY}。"
    elif not can_apply:
        message = (
            f"发现新版本 v{release.version}。当前不是安装版（源码运行或便携版），"
            "请下载安装包手动安装。"
        )
    else:
        message = f"发现新版本 v{release.version}。"
    return {
        "current": __version__,
        "latest": _release_dict(release),
        "up_to_date": not newer,
        "can_apply": can_apply,
        "message": message,
    }


@router.post("/download")
def download(payload: DownloadRequest) -> dict:
    """下载并校验指定版本的发布包。"""

    release = updater.fetch_latest_release()
    if release.version != payload.version:
        raise HTTPException(status_code=409, detail="最新版本已变化，请重新检查更新")
    path = updater.download_release(release)
    return {"ok": True, "path": str(path)}


@router.post("/install")
def install(payload: InstallRequest, request: Request) -> dict:
    """启动独立更新脚本并退出程序。"""

    if not updater.can_apply_update():
        raise HTTPException(status_code=409, detail="当前不是安装版，请手动下载安装包")
    updater.launch_update(Path(payload.path))
    shell = request.app.state.shell
    if shell is not None:
        shell.quit(force=True)
    return {"ok": True}
