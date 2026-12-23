"""模板/平台端点。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import (
    PublishTemplateRequest,
    TemplateRunRequest,
    session_to_dict,
    stats_to_dict,
    template_to_dict,
)
from smartaccess.runtime.application.workflow_input_resolver import runtime_input_fields
from smartaccess.shared.contracts.workflow import WorkflowContract

router = APIRouter(prefix="/api/templates")
DEFAULT_TEMPLATE_VERSION = "1.0.0"


@router.get("")
def list_templates(
    request: Request, query: str = "", status: str = "", source: str = ""
) -> list[dict]:
    """按条件列出模板。"""

    records = get_facade(request).search_templates(
        query=query, status=status, source=source
    )
    return [template_to_dict(r) for r in records]


@router.get("/next-version")
def next_version(request: Request, workflow_id: str) -> dict:
    """计算模板的下一个版本号。"""

    return {"version": _next_version(get_facade(request), workflow_id)}


@router.post("/publish")
def publish(payload: PublishTemplateRequest, request: Request) -> dict:
    """发布工作流为模板；已存在时可覆盖或发布新版本。"""

    facade = get_facade(request)
    workflow = facade.get_workflow(payload.workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"工作流不存在: {payload.workflow_id}")
    template_id = payload.template_id or payload.workflow_id
    version = payload.version or DEFAULT_TEMPLATE_VERSION
    existing = facade.search_templates(query=template_id)
    same = [
        r
        for r in existing
        if r.identity.template_id == template_id and r.identity.template_version == version
    ]
    if same:
        record = same[0]
        if record.source == "cloud" and record.platform_source != "smartaccess":
            raise ValueError("云端创建的模板不能用发布覆盖，请在平台上操作")
        if payload.mode == "new_version":
            version = _next_version(facade, template_id)
    workflow = WorkflowContract.model_validate(
        workflow.model_dump(mode="json", exclude_none=True)
    )
    workflow.metadata.template_id = template_id
    workflow.metadata.template_version = version
    return template_to_dict(facade.publish_template(workflow))


@router.post("/sync-cloud")
def sync_cloud(request: Request) -> dict:
    """同步云端模板索引；平台以 401 拒绝认证时由统一错误处理返回「登录已过期」。"""

    return stats_to_dict(
        get_facade(request).refresh_cloud_templates(raise_unauthorized=True)
    )


@router.delete("/{template_id}/{version}")
def delete_template(
    template_id: str, version: str, request: Request, scope: str = "local"
) -> dict:
    """删除模板版本；scope=cloud_first 时先删云端再删本地副本。"""

    facade = get_facade(request)
    if scope == "cloud_first":
        facade.delete_template_version_cloud_first(template_id, version, force=True)
    else:
        facade.delete_template_version(template_id, version, force=True)
    return {"ok": True}


@router.get("/{template_id}/{version}/input-fields")
def input_fields(template_id: str, version: str, request: Request) -> list[dict]:
    """返回模板运行前需填写的字段。"""

    workflow = get_facade(request).load_runnable_template(template_id, version)
    return [
        {
            "step_id": field.step_id,
            "action": field.action,
            "anchor_id": field.anchor_id,
            "template": field.template,
        }
        for field in runtime_input_fields(workflow)
    ]


@router.post("/{template_id}/{version}/run", status_code=201)
def run_template(
    template_id: str, version: str, payload: TemplateRunRequest, request: Request
) -> dict:
    """按模板内容启动一次本地运行。"""

    facade = get_facade(request)
    workflow = facade.load_runnable_template(template_id, version)
    session = facade.start_run(
        workflow,
        background=True,
        runtime_inputs=payload.runtime_inputs,
        trigger_source="local",
    )
    return session_to_dict(session)


def _next_version(facade, template_id: str) -> str:
    versions = [
        r.identity.template_version
        for r in facade.list_templates()
        if r.identity.template_id == template_id
    ]
    semantic = [tuple(int(p) for p in v.split(".")) for v in versions if _is_semantic(v)]
    if semantic:
        major, minor, patch = max(semantic)
        return f"{major}.{minor}.{patch + 1}"
    numeric = [int(v) for v in versions if v.isdigit()]
    return str(max(numeric) + 1) if numeric else DEFAULT_TEMPLATE_VERSION


def _is_semantic(version: str) -> bool:
    parts = version.split(".")
    return len(parts) == 3 and all(part.isdigit() for part in parts)
