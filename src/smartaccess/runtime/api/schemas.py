"""API 请求模型与序列化助手。"""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from smartaccess.runtime.application.facade import RuntimeStatus
from smartaccess.runtime.domain.run_session import RunSession
from smartaccess.shared.contracts.anchors import AnchorsContract
from smartaccess.shared.contracts.workflow import WorkflowContract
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


def instrument_detail(profile: AnchorsContract, image_path: str = "") -> dict:
    """生成设备详情（契约 + 资源 URL）。

    Args:
        profile: 锚点配置。
        image_path: 已保存的设备图片本地路径；发布到平台时需要原样回传。

    Returns:
        契约字典，并附带每个视图的截图 URL 与设备图片路径。
    """

    data = profile.model_dump(mode="json")
    for view in data.get("views", []):
        view["capture_url"] = (
            f"/api/instruments/{profile.profile_id}/capture?view={view['view_id']}"
        )
    data["image_url"] = f"/api/instruments/{profile.profile_id}/image"
    data["image_path"] = image_path
    return data


def workflow_summary(workflow: WorkflowContract) -> dict:
    """生成工作流列表项。

    Args:
        workflow: 工作流契约。

    Returns:
        列表使用的摘要字典。
    """

    meta = workflow.metadata
    return {
        "workflow_id": str(meta.workflow_id),
        "anchor_profile": str(meta.anchor_profile or ""),
        "lifecycle_state": str(meta.lifecycle_state),
        "author": str(meta.author or ""),
        "template_label": template_label(meta.template_id, meta.template_version),
        "step_count": len(workflow.steps),
    }


def template_label(template_id, template_version) -> str:
    """格式化模板版本标签。"""

    if template_id and template_version:
        return f"{template_id}@{template_version}"
    if template_id:
        return str(template_id)
    return "-"


def run_summary(facade, workflow: WorkflowContract) -> dict:
    """生成工作流与绑定设备的运行摘要（与旧监控页一致）。"""

    meta = workflow.metadata
    profile_id = str(meta.anchor_profile or "")
    base = {
        "workflow_id": str(meta.workflow_id),
        "lifecycle_state": str(meta.lifecycle_state),
        "template_label": template_label(meta.template_id, meta.template_version),
        "anchor_profile": profile_id,
    }
    profile = facade.get_instrument(profile_id)
    if profile is None:
        return {
            **base,
            "device_found": False,
            "status_text": "未找到绑定设备配置",
            "title_contains": None,
            "match_mode": "equals",
            "process_name": None,
            "anchor_count": 0,
            "ocr_anchor_count": 0,
            "actions": [],
        }
    ocr_count = sum(
        1
        for anchor in profile.anchors
        if anchor.precheck is not None and anchor.precheck.mode in {"text", "image_text"}
    )
    signature = profile.window_signature
    return {
        **base,
        "device_found": True,
        "status_text": "已绑定设备配置",
        "title_contains": signature.title_contains,
        "match_mode": signature.match_mode or "equals",
        "process_name": signature.process_name,
        "anchor_count": len(profile.anchors),
        "ocr_anchor_count": ocr_count,
        "actions": list(profile.actions),
    }


def trace_to_dict(record) -> dict:
    """序列化运行轨迹记录。"""

    return record.model_dump(mode="json")


def template_to_dict(record) -> dict:
    """序列化模板记录。"""

    identity = record.identity
    published_at = record.published_at
    updated_at = record.platform_updated_at
    return {
        "identity": {
            "template_id": identity.template_id,
            "template_version": identity.template_version,
        },
        "template_id": identity.template_id,
        "template_version": identity.template_version,
        "status": str(record.status.value),
        "anchor_profile": record.anchor_profile,
        "source": record.source,
        "published_at": _iso_or_text(published_at),
        "workflow_id": record.workflow_id,
        "error": record.error,
        "pulled": bool(record.pulled),
        "runnable": bool(record.runnable),
        "platform_updated_at": _iso_or_text(updated_at),
        "platform_source": record.platform_source,
    }


def _iso_or_text(value) -> str | None:
    """ datetime 转 ISO，其它原样转字符串。"""

    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def stats_to_dict(stats) -> dict:
    """序列化模板统计。"""

    return {
        "local_count": stats.local_count,
        "cloud_count": stats.cloud_count,
        "failed_count": stats.failed_count,
        "cloud_available": bool(stats.cloud_available),
    }


class StartRunRequest(BaseModel):
    """启动运行请求。"""

    workflow_id: str
    runtime_inputs: dict[str, str] | None = None
    trigger_source: str = "local"


class StopRunRequest(BaseModel):
    """停止运行请求。"""

    reason: str = "用户请求停止"


class ConfirmRunRequest(BaseModel):
    """回应人工确认请求。"""

    confirmed: bool
    step_id: str | None = None


class PublishTemplateRequest(BaseModel):
    """发布模板请求。"""

    workflow_id: str
    template_id: str | None = None
    version: str = "1.0.0"
    mode: str = "overwrite"


class TemplateRunRequest(BaseModel):
    """按模板启动运行请求。"""

    runtime_inputs: dict[str, str] | None = None
