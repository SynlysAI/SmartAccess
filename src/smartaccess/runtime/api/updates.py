"""检查、下载与安装更新端点。"""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from smartaccess import VERSION_DISPLAY, __version__
from smartaccess.desktop.shell import updater
from smartaccess.runtime.api.app_info import can_apply_update

router = APIRouter(prefix="/api/updates")

# 安装包有两百多 MB，下载放在后台线程，进度记在模块级状态里由前端轮询；同一时间只允许一个下载。
_lock = threading.Lock()
_progress: dict = {
    "state": "idle",
    "version": "",
    "received": 0,
    "total": 0,
    "path": None,
    "error": None,
}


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


def _snapshot() -> dict:
    """返回当前下载进度的快照。"""

    with _lock:
        return dict(_progress)


def _set_progress(**fields) -> None:
    """更新下载进度的部分字段。"""

    with _lock:
        _progress.update(fields)


def _on_progress(received: int, total: int) -> None:
    """记录已接收字节数，供 /progress 轮询。

    Args:
        received: 已接收字节数。
        total: 安装包总字节数；未知时为 0。
    """

    _set_progress(received=received, total=total)


def _download_worker(release: updater.ReleaseAsset) -> None:
    """后台下载安装包并记录结果。

    Args:
        release: 要下载的发布包信息。
    """

    try:
        path = updater.download_release(release, progress=_on_progress)
    except Exception as exc:  # noqa: BLE001 - 任何异常都要写进进度反馈给前端
        _set_progress(state="error", error=str(exc) or exc.__class__.__name__)
        return
    _set_progress(state="done", path=str(path))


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
    """启动后台下载并立即返回；进度通过 /progress 轮询，完成后再调 /install。"""

    release = updater.fetch_latest_release()
    if release.version != payload.version:
        raise HTTPException(status_code=409, detail="最新版本已变化，请重新检查更新")
    with _lock:
        if _progress["state"] == "downloading":
            raise HTTPException(status_code=409, detail="已有更新正在下载，请等待下载完成")
        _progress.update(
            state="downloading",
            version=release.version,
            received=0,
            total=release.size,
            path=None,
            error=None,
        )
    threading.Thread(
        target=_download_worker, args=(release,), name="update-download", daemon=True
    ).start()
    return {"ok": True, "total": release.size}


@router.get("/progress")
def progress() -> dict:
    """返回后台下载的当前进度。"""

    return _snapshot()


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
