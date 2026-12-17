"""API 请求模型与序列化助手。"""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from smartaccess.runtime.application.facade import RuntimeStatus
from smartaccess.runtime.domain.run_session import RunSession
from smartaccess.shared.contracts.anchors import AnchorsContract
from smartaccess.shared.events.bus import RuntimeEvent


def iso(value: datetime | None) -> str | None:
    """把时间转换为 ISO 8601 字符串。

    Args:
        value: 时间；为空时返回 None。

    Returns:
        ISO 字符串。
    """

    return value.isoformat() if value is not None else None


def status_to_dict(status: RuntimeStatus) -> dict:
    """序列化运行时状态。

    Args:
        status: 运行时状态。

    Returns:
        可 JSON 序列化的字典。
    """

    return {
        "workspace_dir": str(status.workspace_dir),
        "automation_provider": status.automation_provider,
        "ocr_mode": status.ocr_mode,
        "platform_provider": status.platform_provider,
        "ai_text_provider": status.ai_text_provider,
        "ai_vision_provider": status.ai_vision_provider,
    }


def event_to_dict(event: RuntimeEvent) -> dict:
    """序列化运行时事件。

    Args:
        event: 运行时事件。

    Returns:
        可 JSON 序列化的字典。
    """

    return {
        "name": str(event.name.value),
        "session_id": event.session_id,
        "payload": event.payload,
        "timestamp": iso(event.timestamp),
    }


def session_to_dict(session: RunSession) -> dict:
    """序列化运行会话。

    Args:
        session: 运行会话。

    Returns:
        可 JSON 序列化的字典。
    """

    return {
        "session_id": session.session_id,
        "workflow_id": session.workflow_id,
        "workflow_name": session.workflow_name,
        "device_id": session.device_id,
        "author": session.author,
        "template_id": session.template_id,
        "template_version": session.template_version,
        "status": str(session.status.value),
        "steps": [
            {
                "step_id": step.step_id,
                "action": step.action,
                "status": str(step.status.value),
            }
            for step in session.steps
        ],
        "emitted_events": list(session.emitted_events),
        "trigger_source": session.trigger_source,
    }


def migration_report_to_dict(report) -> dict:
    """序列化旧工作区导入报告。

    Args:
        report: 导入报告。

    Returns:
        可 JSON 序列化的字典。
    """

    return {
        "imported_anchors": int(report.imported_anchors),
        "imported_workflows": int(report.imported_workflows),
        "imported_templates": int(report.imported_templates),
        "skipped": list(report.skipped),
    }


class CaptureRequest(BaseModel):
    """窗口截图请求。"""

    hwnds: list[int] = Field(min_length=1)


class RegionInput(BaseModel):
    """像素区域。"""

    x: float
    y: float
    width: float = Field(gt=0)
    height: float = Field(gt=0)


class PrecheckInput(BaseModel):
    """执行前校验配置。"""

    mode: Literal["none", "image", "text", "image_text"] = "none"
    region: RegionInput | None = None
    image_threshold: float | None = Field(default=None, ge=0, le=1)


class AnchorInput(BaseModel):
    """锚点输入。"""

    id: str = Field(min_length=1)
    action_region: RegionInput
    precheck: PrecheckInput | None = None


class CaptureMetadataInput(BaseModel):
    """截图画布元数据。"""

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    origin_x: int = 0
    origin_y: int = 0
    window_x: int = 0
    window_y: int = 0
    offset_x: int = 0
    offset_y: int = 0
    capture_mode: Literal["window", "screen_canvas"] = "window"


class ViewInput(BaseModel):
    """单个视图的保存载荷。"""

    view_id: str = Field(min_length=1)
    title_contains: str = ""
    capture_png: str | None = None
    capture_metadata: CaptureMetadataInput | None = None
    capture_windows: list[dict] = Field(default_factory=list)
    anchors: list[AnchorInput] = Field(default_factory=list)


class InstrumentSaveRequest(BaseModel):
    """设备保存请求。"""

    title_contains: str = ""
    device_image_path: str = ""
    main_capture_png: str | None = None
    views: list[ViewInput] = Field(min_length=1)


class PublishInstrumentRequest(BaseModel):
    """设备发布到平台请求。"""

    window_title: str = ""
    image_path: str = ""


class AiDraftRequest(BaseModel):
    """AI 生成请求。"""

    prompt: str = Field(min_length=1)
    context: dict = Field(default_factory=dict)


class OcrPreviewRequest(BaseModel):
    """OCR 校验预览请求。"""

    capture_png: str
    anchor: dict


def decode_png(encoded: str | None) -> bytes | None:
    """解码 base64 PNG。

    Args:
        encoded: base64 字符串（可带 data URL 前缀）。

    Returns:
        PNG 字节；为空时返回 None。
    """

    if not encoded:
        return None
    payload = encoded.split(",", 1)[1] if encoded.startswith("data:") else encoded
    return base64.b64decode(payload)


def instrument_summary(profile: AnchorsContract) -> dict:
    """生成设备摘要。

    Args:
        profile: 锚点配置。

    Returns:
        列表页使用的摘要字典。
    """

    main = profile.view_map().get("main")
    title = (
        main.window_signature.title_contains
        if main
        else profile.window_signature.title_contains
    )
    ocr_count = sum(
        1
        for anchor in profile.anchors
        if anchor.precheck is not None and anchor.precheck.mode in {"text", "image_text"}
    )
    return {
        "device_id": profile.profile_id,
        "title_contains": title,
        "anchor_count": len(profile.anchors),
        "ocr_anchor_count": ocr_count,
        "view_count": len(profile.views),
        "actions": list(profile.actions),
        "image_url": f"/api/instruments/{profile.profile_id}/image",
    }


def instrument_detail(profile: AnchorsContract) -> dict:
    """生成设备详情（契约 + 资源 URL）。

    Args:
        profile: 锚点配置。

    Returns:
        契约字典，并附带每个视图的截图 URL。
    """

    data = profile.model_dump(mode="json")
    for view in data.get("views", []):
        view["capture_url"] = (
            f"/api/instruments/{profile.profile_id}/capture?view={view['view_id']}"
        )
    data["image_url"] = f"/api/instruments/{profile.profile_id}/image"
    return data
