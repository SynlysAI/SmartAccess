"""工作流端点：增删改查、标准化检查、AI 生成与递增预览。"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request

from smartaccess.runtime.api.deps import get_facade
from smartaccess.runtime.api.schemas import AiDraftRequest, run_summary, workflow_summary
from smartaccess.runtime.application.workflow_input_resolver import runtime_input_fields
from smartaccess.shared.contracts.workflow import WorkflowContract

router = APIRouter(prefix="/api/workflows")


def _require_workflow(facade, workflow_id: str) -> WorkflowContract:
    workflow = facade.get_workflow(workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"工作流不存在: {workflow_id}")
    return workflow


def _validate(payload: dict) -> WorkflowContract:
    try:
        return WorkflowContract.model_validate(payload)
    except Exception as exc:  # noqa: BLE001 - pydantic 校验错误统一转 400
        raise ValueError(f"工作流内容不合法：{exc}") from exc


@router.get("")
def list_workflows(request: Request) -> list[dict]:
    """列出工作流。"""

    return [workflow_summary(w) for w in get_facade(request).list_workflows()]


@router.get("/ai-label")
def ai_label(request: Request) -> dict:
    """返回当前文字模型标签。"""

    return {"label": get_facade(request).workflow_ai_label()}


@router.get("/increment-preview")
def increment_preview(request: Request, workflow_id: str = "", rule: str = "{}") -> dict:
    """预览递增输入的下一个计数值。"""

    try:
        parsed = json.loads(rule or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="递增规则不是合法 JSON") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="递增规则必须是 JSON 对象")
    return {"value": get_facade(request).preview_increment_value(workflow_id, parsed)}


@router.post("/standardize")
def standardize(payload: dict, request: Request) -> dict:
    """执行标准化检查。"""

    result = get_facade(request).standardize(_validate(payload))
    return {"ok": bool(result.ok), "issues": list(result.issues)}


@router.post("/ai-draft")
def ai_draft(payload: AiDraftRequest, request: Request) -> dict:
    """调用文字模型生成工作流（生成后已自动保存）。"""

    facade = get_facade(request)
    workflow = facade.draft_workflow_from_prompt(payload.prompt, payload.context)
    return {
        "workflow": workflow.model_dump(mode="json"),
        "reasoning": facade.workflow_ai_reasoning(),
    }


@router.get("/{workflow_id}")
def get_workflow(workflow_id: str, request: Request) -> dict:
    """读取工作流。"""

    return _require_workflow(get_facade(request), workflow_id).model_dump(mode="json")


@router.put("/{workflow_id}")
def save_workflow(workflow_id: str, payload: dict, request: Request) -> dict:
    """保存工作流；路径 ID 必须与元数据一致。"""

    workflow = _validate(payload)
    if str(workflow.metadata.workflow_id) != workflow_id:
        raise ValueError("路径中的工作流 ID 与内容不一致")
    saved = get_facade(request).save_workflow(workflow)
    return saved.model_dump(mode="json")


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: str, request: Request) -> dict:
    """删除工作流草稿。"""

    facade = get_facade(request)
    _require_workflow(facade, workflow_id)
    facade.delete_workflow(workflow_id)
    return {"ok": True}


@router.get("/{workflow_id}/run-summary")
def workflow_run_summary(workflow_id: str, request: Request) -> dict:
    """返回工作流与绑定设备的运行摘要。"""

    facade = get_facade(request)
    return run_summary(facade, _require_workflow(facade, workflow_id))


@router.get("/{workflow_id}/input-fields")
def input_fields(workflow_id: str, request: Request) -> list[dict]:
    """返回运行前需人工填写的字段。"""

    facade = get_facade(request)
    return [
        {
            "step_id": field.step_id,
            "action": field.action,
            "anchor_id": field.anchor_id,
            "template": field.template,
        }
        for field in runtime_input_fields(_require_workflow(facade, workflow_id))
    ]
