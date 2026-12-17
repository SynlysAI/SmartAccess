"""API 请求模型与序列化助手。"""

from __future__ import annotations

from datetime import datetime

from smartaccess.runtime.application.facade import RuntimeStatus
from smartaccess.runtime.domain.run_session import RunSession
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
