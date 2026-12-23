"""数据采集端点。"""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel

from smartaccess.data_collection.config import (
    CollectionConfig,
    WatcherConfig,
    default_config,
    load_config,
    save_config,
    validate_config,
)
from smartaccess.data_collection.controller import CollectionController
from smartaccess.runtime.api.deps import get_facade
from smartaccess.shared.auth import relogin_after_unauthorized
from smartaccess.shared.config.settings import AppSettings

router = APIRouter(prefix="/api/collection")


class CollectionStartRequest(BaseModel):
    """启动采集请求。"""

    upload_existing: bool = True
    force_upload_existing: bool = False


def _controller(request: Request) -> CollectionController:
    collector = getattr(request.app.state, "collector", None)
    if collector is None:
        collector = CollectionController()
        request.app.state.collector = collector
    return collector


def _config_path(request: Request) -> Path:
    return get_facade(request).workspace_dir() / "data_collection" / "collector.yaml"


def _with_environment(
    request: Request, config: CollectionConfig, *, require_values: bool
) -> CollectionConfig:
    settings = get_facade(request).settings()
    device_id = settings.device_id.strip()
    base_url = (settings.speclabos_base_url or "").strip().rstrip("/")
    # DataHub 接口同时接受专用 Key 与用户登录 token；优先专用 Key，没有就用平台令牌
    # （静态 Key 优先，其次最近一次登录的 token），这样普通用户只需账号密码登录即可上传数据
    api_token = _current_api_token(settings)
    if require_values and not device_id:
        raise ValueError("请先在系统设置中填写执行端设备 ID")
    if require_values and not base_url:
        raise ValueError("请先在系统设置中填写平台地址")
    if require_values and not api_token:
        raise ValueError("未登录平台，请先登录或在系统设置的高级选项中填写 DataHub Key")
    return replace(
        config,
        collector=replace(config.collector, device_id=device_id),
        server=replace(config.server, base_url=base_url, api_token=api_token),
    )


def _current_api_token(settings: AppSettings) -> str:
    """取采集上传当前应使用的令牌。

    Args:
        settings: 应用配置。

    Returns:
        DataHub 专用 Key 优先，其次平台令牌（静态 Key 优先，再其次最近一次登录的 token）。
    """

    return (settings.speclabos_datahub_key or settings.platform_api_key()).strip()


def _make_reauthenticate(settings: AppSettings):
    """构造采集上传遇到 401 时换取新令牌的回调。

    Args:
        settings: 应用配置。

    Returns:
        接收被拒绝的令牌、返回新令牌的回调；无法刷新时返回 None。
    """

    def _reauthenticate(failed_token: str | None) -> str | None:
        datahub_key = (settings.speclabos_datahub_key or "").strip()
        if datahub_key and failed_token == datahub_key:
            # 被拒绝的是静态 DataHub Key，重新登录换不了它
            return None
        return relogin_after_unauthorized(settings, failed_token)

    return _reauthenticate


def _config_to_dict(config: CollectionConfig) -> dict:
    data = asdict(config)
    data["queue"]["sqlite_path"] = str(config.queue.sqlite_path)
    for watcher in data["watchers"]:
        watcher["path"] = str(watcher["path"])
    return data


def _dict_to_config(raw: dict, base: CollectionConfig) -> CollectionConfig:
    watchers = [
        WatcherConfig(
            name=str(watcher.get("name") or ""),
            type=str(watcher.get("type") or "file"),
            path=Path(str(watcher.get("path") or "")),
            patterns=[str(pattern) for pattern in (watcher.get("patterns") or ["*"])],
            recursive=bool(watcher.get("recursive", True)),
            data_type=str(watcher.get("data_type") or "other"),
            settle_seconds=int(watcher.get("settle_seconds", 5)),
            watch_updates=bool(watcher.get("watch_updates", False)),
            update_debounce_seconds=(
                int(watcher["update_debounce_seconds"])
                if watcher.get("update_debounce_seconds") is not None
                else None
            ),
            site=str(watcher.get("site") or ""),
        )
        for watcher in raw.get("watchers", [])
    ]
    collector_raw = raw.get("collector", {})
    server_raw = raw.get("server", {})
    queue_raw = raw.get("queue", {})
    return replace(
        base,
        collector=replace(
            base.collector,
            collector_id=str(collector_raw.get("collector_id") or ""),
            site=str(collector_raw.get("site") or ""),
        ),
        server=replace(
            base.server,
            timeout_seconds=int(
                server_raw.get("timeout_seconds", base.server.timeout_seconds)
            ),
        ),
        queue=replace(
            base.queue,
            retry_interval_seconds=int(
                queue_raw.get("retry_interval_seconds", base.queue.retry_interval_seconds)
            ),
            max_retry_count=int(
                queue_raw.get("max_retry_count", base.queue.max_retry_count)
            ),
        ),
        watchers=watchers,
    )


@router.get("/config")
def get_config(request: Request) -> dict:
    """读取采集配置；不存在时返回默认配置，并列出可作为站点的设备 ID。"""

    facade = get_facade(request)
    path = _config_path(request)
    config = (
        load_config(path)
        if path.is_file()
        else default_config(facade.workspace_dir(), facade.settings().device_id)
    )
    config = _with_environment(request, config, require_values=False)
    _controller(request).load_queue(config)
    return {
        **_config_to_dict(config),
        "site_choices": [profile.profile_id for profile in facade.list_instruments()],
        "config_path": str(path),
    }


@router.put("/config")
def save_config_endpoint(payload: dict, request: Request) -> dict:
    """校验并保存采集配置。"""

    path = _config_path(request)
    base = (
        load_config(path)
        if path.is_file()
        else default_config(get_facade(request).workspace_dir(), "")
    )
    config = _dict_to_config(payload, base)
    # 先用 .env 覆盖连接信息再做校验，与旧采集页的保存顺序一致。
    config = _with_environment(request, config, require_values=True)
    try:
        validate_config(config)
    except FileNotFoundError as exc:
        raise ValueError(str(exc)) from exc
    save_config(config, path)
    return {"ok": True, "config_path": str(path)}


@router.post("/start")
def start(payload: CollectionStartRequest, request: Request) -> dict:
    """保存配置并启动采集器。"""

    path = _config_path(request)
    config = (
        load_config(path)
        if path.is_file()
        else default_config(get_facade(request).workspace_dir(), "")
    )
    config = _with_environment(request, config, require_values=True)
    settings = get_facade(request).settings()
    _controller(request).start(
        config,
        upload_existing=payload.upload_existing,
        force_upload_existing=payload.force_upload_existing,
        operator=settings.speclabos_username,
        # 每次上传现取最新令牌；遇到 401 时自动重新登录并重试一次
        api_token_provider=lambda: _current_api_token(settings),
        reauthenticate=_make_reauthenticate(settings),
    )
    return {"ok": True}


@router.post("/stop")
def stop(request: Request) -> dict:
    """停止采集器。"""

    _controller(request).stop()
    return {"ok": True}


@router.get("/status")
def status(request: Request) -> dict:
    """返回采集器实时状态。"""

    controller = _controller(request)
    current = controller.status()
    return {
        "state": current.state,
        "message": current.message,
        "running": controller.is_running,
        "started_at": (
            current.started_at.isoformat()
            if isinstance(current.started_at, datetime)
            else None
        ),
        "watcher_states": [
            {"name": name, "path": path, "running": running}
            for name, path, running in current.watcher_states
        ],
        "queue_counts": dict(current.queue_counts),
        "initial_scan_files": current.initial_scan_files,
    }


@router.get("/terminal-failures")
def terminal_failures(request: Request) -> list[dict]:
    """列出停止自动重试的上传失败条目。"""

    return [
        {
            "item_id": item.item_id,
            "filename": item.filename,
            "file_path": str(item.file_path),
            "watcher_name": item.watcher_name,
            "attempt_count": item.attempt_count,
            "last_error": item.last_error,
        }
        for item in _controller(request).list_terminal_failures()
    ]


@router.post("/terminal-failures/{item_id}/retry")
def retry_failure(item_id: int, request: Request) -> dict:
    """手动重新入队一条终止失败条目。"""

    return {"ok": bool(_controller(request).retry_terminal_failure(item_id))}
