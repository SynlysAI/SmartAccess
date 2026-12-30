"""设备接入端点：锚点配置、校准截图、平台发布与 AI 辅助。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import (
    AiDraftRequest,
    AnchorInput,
    RegionInput,
    CaptureMetadataInput,
    InstrumentSaveRequest,
    OcrPreviewRequest,
    PublishInstrumentRequest,
    ViewInput,
    decode_png,
    instrument_detail,
    instrument_summary,
)
from smartaccess.shared.contracts.anchors import AnchorsContract
from smartaccess.shared.logging import get_logger

router = APIRouter(prefix="/api/instruments")

_IMAGE_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


@router.get("")
def list_instruments(request: Request) -> list[dict]:
    """列出已保存设备摘要。"""

    return [instrument_summary(p) for p in get_facade(request).list_instruments()]


# 静态路径必须声明在 /{device_id} 之前，否则会被它当成设备 ID 吞掉。
@router.get("/image-preview")
def preview_image(path: str) -> FileResponse:
    """按本地路径返回图片文件，供保存前的预览使用。

    Args:
        path: 用户在文件对话框里选中的本地图片路径。

    Returns:
        图片文件响应。

    Raises:
        HTTPException: 后缀不是受支持的图片格式（415），或路径不是已有文件（404）。
    """

    source = Path(path)
    media_type = _IMAGE_MEDIA_TYPES.get(source.suffix.lower())
    if media_type is None:
        raise HTTPException(status_code=415, detail="不支持的图片格式")
    if not source.is_file():
        raise HTTPException(status_code=404, detail="图片文件不存在")
    return FileResponse(source, media_type=media_type)


@router.get("/ai-label")
def ai_label(request: Request) -> dict:
    """返回当前多模态模型标签。"""

    return {"label": get_facade(request).ai_label()}


@router.post("/ai-draft")
def ai_draft(payload: AiDraftRequest, request: Request) -> dict:
    """调用多模态模型生成锚点建议。"""

    facade = get_facade(request)
    profile = facade.draft_instrument_from_prompt(payload.prompt, payload.context)
    return {"profile": instrument_detail(profile), "reasoning": facade.ai_reasoning()}


@router.post("/ocr-preview")
def ocr_preview(payload: OcrPreviewRequest, request: Request) -> dict:
    """对当前截图中的锚点执行一次 OCR 预览。"""

    reading = get_facade(request).preview_anchor_ocr(
        capture_data=decode_png(payload.capture_png) or b"",
        anchor_payload=_anchor_for_preview(payload.anchor, payload.capture_png),
    )
    return {
        "roi": reading.roi,
        "text": reading.text,
        "confidence": reading.confidence,
        "detail": reading.detail,
    }


@router.get("/{device_id}")
def get_instrument(device_id: str, request: Request) -> dict:
    """读取设备锚点配置。"""

    facade = get_facade(request)
    profile = _require(request, device_id)
    return instrument_detail(profile, facade.load_device_image_path(profile.profile_id))


@router.put("/{device_id}")
def save_instrument(device_id: str, payload: InstrumentSaveRequest, request: Request) -> dict:
    """保存设备：创建锚点配置、逐视图保存截图、清理已删除视图的截图、复制设备图片。"""

    facade = get_facade(request)
    threshold = facade.settings().default_precheck_image_threshold
    anchors, views = _build_contract_payload(payload, threshold)
    main_view = next((v for v in views if v["view_id"] == "main"), None)
    if main_view is None:
        raise ValueError("必须包含 main 视图")
    if not anchors:
        raise ValueError("请至少添加一个锚点")
    if not str(main_view["window_signature"]["title_contains"] or "").strip():
        raise ValueError("请先在 main 视图填写主窗口标题，再保存弹窗视图")
    previous = facade.get_instrument(device_id)
    signature = main_view["window_signature"]
    profile = facade.create_calibration(
        device_id=device_id,
        title_contains=signature["title_contains"],
        anchors=anchors,
        views=views,
        capture_width=signature["screenshot_size"]["width"],
        capture_height=signature["screenshot_size"]["height"],
        capture_origin_x=signature["capture_origin_x"],
        capture_origin_y=signature["capture_origin_y"],
        capture_mode=signature["capture_mode"],
        capture_screen_origin_x=signature["capture_screen_origin_x"],
        capture_screen_origin_y=signature["capture_screen_origin_y"],
        capture_windows=signature["capture_windows"],
    )
    main_png = decode_png(payload.main_capture_png) or decode_png(
        next((v.capture_png for v in payload.views if v.view_id == "main"), None)
    )
    if main_png:
        facade.save_instrument_capture(profile.profile_id, main_png)
    for view in payload.views:
        if view.view_id == "main":
            continue
        data = decode_png(view.capture_png)
        if data:
            facade.save_instrument_capture(profile.profile_id, data, view_id=view.view_id)
    if previous is not None:
        kept = {view.view_id for view in payload.views}
        for stale in {view.view_id for view in previous.views} - kept:
            facade.delete_instrument_capture(profile.profile_id, view_id=stale)
    if payload.device_image_path:
        facade.save_device_image_path(profile.profile_id, payload.device_image_path)
    saved = facade.get_instrument(profile.profile_id)
    return instrument_detail(saved, facade.load_device_image_path(saved.profile_id))


@router.delete("/{device_id}")
def delete_instrument(device_id: str, request: Request) -> dict:
    """删除设备及其截图。"""

    _require(request, device_id)
    get_facade(request).delete_instrument(device_id)
    return {"ok": True}


@router.get("/{device_id}/capture")
def get_capture(device_id: str, request: Request, view: str = "main") -> Response:
    """返回视图校准截图 PNG。"""

    profile = _require(request, device_id)
    facade = get_facade(request)
    # main 视图的截图存放在设备根目录 capture.png，服务层用 view_id=None 表示。
    data = facade.load_instrument_capture(
        profile.profile_id, view_id=None if view == "main" else view
    )
    if not data:
        raise HTTPException(status_code=404, detail=f"视图 {view} 没有校准截图")
    return Response(content=data, media_type="image/png")


@router.get("/{device_id}/image")
def get_image(device_id: str, request: Request) -> FileResponse:
    """返回设备展示图片。"""

    profile = _require(request, device_id)
    path = Path(get_facade(request).load_device_image_path(profile.profile_id) or "")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="设备没有设置图片")
    return FileResponse(
        path,
        media_type=_IMAGE_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream"),
    )


@router.get("/{device_id}/platform-device")
def get_platform_device(device_id: str, request: Request) -> dict:
    """查询平台上是否已存在同 ID 的设备档案，供发布前判断要不要提示覆盖风险。

    平台按 device_id 唯一保存设备档案，重名发布会覆盖原记录且无法回滚。
    判定只看平台记录里的 ``node_id`` 是否等于本机执行端 ID（不比较机器指纹）：
    相同说明就是本机之前发布的，当作更新；不同才需要用户确认覆盖。
    查询失败时返回 ``checked=False`` 并带上原因，由前端弹「无法确认」确认框。

    Args:
        device_id: 仪器设备 ID。
        request: 当前请求，用于读取运行时门面与本机配置。

    Returns:
        含 checked、exists、same_node、device 与 detail 的字典。
    """

    facade = get_facade(request)
    try:
        record = facade.find_platform_device(device_id)
    except Exception as exc:  # noqa: BLE001 - 查不到时把原因交给前端，由用户决定是否继续
        get_logger().warning(
            "发布前查询平台设备 %s 失败，无法判断是否与已有设备冲突: %s", device_id, exc
        )
        return {
            "checked": False,
            "exists": False,
            "same_node": False,
            "device": None,
            "detail": str(exc),
        }
    if record is None:
        return {
            "checked": True,
            "exists": False,
            "same_node": False,
            "device": None,
            "detail": "",
        }
    local_node_id = (getattr(facade.settings(), "device_id", "") or "").strip()
    # 本机没配执行端 ID 时无从判断，一律按「不同」处理，宁可多弹一次确认也不误判成更新
    same_node = bool(local_node_id) and str(record.get("node_id") or "").strip() == local_node_id
    if same_node:
        get_logger().info(
            "平台已有同 ID 设备 %s 且属于本执行端（node_id=%s），视为更新，直接发布",
            device_id,
            local_node_id,
        )
    return {
        "checked": True,
        "exists": True,
        "same_node": same_node,
        "device": record,
        "detail": "",
    }


@router.post("/{device_id}/publish")
def publish_instrument(
    device_id: str, payload: PublishInstrumentRequest, request: Request
) -> dict:
    """把设备同步到 SpecLabOS 并上传各视图截图。"""

    # 不在此处查设备是否存在：门面会区分「未配置执行端」与「请先保存设备」两种原因。
    failed = get_facade(request).sync_instrument_to_platform(
        device_id, payload.window_title, payload.image_path
    )
    return {"ok": not failed, "failed_views": list(failed)}


def _require(request: Request, device_id: str) -> AnchorsContract:
    profile = get_facade(request).get_instrument(device_id)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"设备不存在: {device_id}")
    return profile


def _anchor_for_preview(anchor: dict, capture_png: str) -> dict:
    """把预览请求里的像素区域补成契约要求的像素加归一化坐标。

    Args:
        anchor: 前端提交的锚点，区域只有像素坐标。
        capture_png: 当前截图，用于读取归一化基准尺寸。

    Returns:
        可直接校验为锚点契约的字典。
    """

    width, height = _png_size(capture_png)
    prepared = dict(anchor)
    prepared["action_region"] = _normalize_region(anchor.get("action_region") or {}, width, height)
    precheck = anchor.get("precheck")
    if isinstance(precheck, dict) and precheck.get("region"):
        prepared["precheck"] = {
            **precheck,
            "region": _normalize_region(precheck["region"], width, height),
        }
    return prepared


def _png_size(capture_png: str) -> tuple[int, int]:
    """读取 PNG 尺寸。"""

    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(decode_png(capture_png) or b"")) as image:
        return image.size


def _normalize_region(region: dict, width: int, height: int) -> dict:
    """像素区域转成契约区域；已经带归一化坐标时保持原样。"""

    if "normalized" in region and "pixel" in region:
        return region
    pixel = RegionInput.model_validate(region.get("pixel") or region)
    return _region(pixel, width, height)


def _region(region, width: int, height: int) -> dict:
    pixel = region.model_dump()
    normalized = {
        "x": min(1.0, max(0.0, region.x / width)),
        "y": min(1.0, max(0.0, region.y / height)),
        "width": min(1.0, region.width / width),
        "height": min(1.0, region.height / height),
    }
    return {"pixel": pixel, "normalized": normalized}


def _anchor_dict(anchor: AnchorInput, width: int, height: int, threshold: float) -> dict:
    if anchor.precheck is not None and anchor.precheck.mode != "none":
        if anchor.precheck.region is None:
            raise ValueError(f"锚点 {anchor.id} 已配置执行前校验，但缺少校验区域")
        precheck = {
            "mode": anchor.precheck.mode,
            "region": _region(anchor.precheck.region, width, height),
            "image_threshold": (
                anchor.precheck.image_threshold
                if anchor.precheck.image_threshold is not None
                else threshold
            ),
            "ignore_case": True,
            "normalize_text": True,
        }
    else:
        precheck = None
    return {
        "id": anchor.id,
        "action_region": _region(anchor.action_region, width, height),
        "precheck": precheck,
    }


def _view_anchor_payload(view: ViewInput, threshold: float) -> tuple[list[dict], dict]:
    meta: CaptureMetadataInput | None = view.capture_metadata
    if meta is None:
        raise ValueError(f"视图 {view.view_id} 缺少截图尺寸，无法计算归一化坐标")
    anchors = [_anchor_dict(anchor, meta.width, meta.height, threshold) for anchor in view.anchors]
    legacy_origin = (
        (0, 0) if meta.capture_mode == "screen_canvas" else (meta.offset_x, meta.offset_y)
    )
    view_payload = {
        "view_id": view.view_id,
        "window_signature": {
            "title_contains": view.title_contains,
            "screenshot_size": {"width": meta.width, "height": meta.height},
            "capture_origin_x": legacy_origin[0],
            "capture_origin_y": legacy_origin[1],
            "capture_mode": meta.capture_mode,
            "capture_screen_origin_x": meta.origin_x,
            "capture_screen_origin_y": meta.origin_y,
            "capture_windows": view.capture_windows or [],
        },
        "screenshot_size": {"width": meta.width, "height": meta.height},
        "anchors": anchors,
        "capture_asset_path": (
            "capture.png" if view.view_id == "main" else f"views/{view.view_id}/capture.png"
        ),
    }
    return anchors, view_payload


def _build_contract_payload(
    payload: InstrumentSaveRequest, threshold: float
) -> tuple[list[dict], list[dict]]:
    all_anchors: list[dict] = []
    views: list[dict] = []
    for view in payload.views:
        anchors, view_payload = _view_anchor_payload(view, threshold)
        all_anchors.extend(anchors)
        views.append(view_payload)
    return all_anchors, views
