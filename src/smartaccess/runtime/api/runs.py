"""运行端点：启动、停止、会话、轨迹、人工确认与截图。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from smartaccess.runtime.api.deps import get_broker, get_facade
from smartaccess.runtime.api.schemas import (
    ConfirmRunRequest,
    StartRunRequest,
    StopRunRequest,
    session_to_dict,
    trace_to_dict,
)

router = APIRouter(prefix="/api/runs")


@router.get("")
def list_runs(request: Request, limit: int = 50) -> list[dict]:
    """列出最近的运行会话。"""

    return [session_to_dict(s) for s in get_facade(request).recent_sessions(limit)]


@router.post("", status_code=201)
def start_run(payload: StartRunRequest, request: Request) -> dict:
    """启动工作流运行。"""

    facade = get_facade(request)
    workflow = facade.get_workflow(payload.workflow_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"工作流不存在: {payload.workflow_id}")
    session = facade.start_run(
        workflow,
        background=True,
        runtime_inputs=payload.runtime_inputs,
        trigger_source=payload.trigger_source,
    )
    return session_to_dict(session)


@router.get("/{session_id}")
def get_run(session_id: str, request: Request) -> dict:
    """返回会话详情与轨迹。"""

    facade = get_facade(request)
    session = _require(facade, session_id)
    trace = facade.get_trace(session_id)
    return {**session_to_dict(session), "trace": [trace_to_dict(r) for r in trace]}


@router.get("/{session_id}/trace")
def get_trace(session_id: str, request: Request) -> list[dict]:
    """返回运行轨迹记录。"""

    facade = get_facade(request)
    _require(facade, session_id)
    return [trace_to_dict(r) for r in facade.get_trace(session_id)]


@router.post("/{session_id}/stop")
def stop_run(session_id: str, payload: StopRunRequest, request: Request) -> dict:
    """请求停止运行。"""

    return {
        "ok": bool(get_facade(request).request_run_stop(session_id, reason=payload.reason))
    }


@router.post("/{session_id}/confirm")
def confirm_run(session_id: str, payload: ConfirmRunRequest, request: Request) -> dict:
    """回应人工确认；未指定步骤且该会话只有一个待确认项时自动匹配。"""

    broker = get_broker(request)
    step_id = payload.step_id
    if not step_id:
        pending = [p for p in broker.pending() if p.session_id == session_id]
        if len(pending) != 1:
            return {"ok": False}
        step_id = pending[0].step_id
    return {"ok": broker.resolve(session_id, step_id, payload.confirmed)}


@router.get("/{session_id}/screenshot")
def get_screenshot(session_id: str, request: Request, path: str) -> FileResponse:
    """返回轨迹截图；只允许访问工作区 runs 目录内的文件。"""

    facade = get_facade(request)
    workspace = Path(facade.workspace_dir()).resolve()
    target = Path(path).resolve()
    if workspace not in target.parents or "runs" not in target.parts:
        raise HTTPException(status_code=403, detail="只能访问工作区 runs 目录内的截图")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="截图文件不存在")
    return FileResponse(target, media_type="image/png")


@router.get("/{session_id}/artifact")
def get_artifact(session_id: str, request: Request) -> dict:
    """返回轨迹文件与产物目录。"""

    facade = get_facade(request)
    _require(facade, session_id)
    artifact_dir = Path(facade.workspace_dir()) / "runs" / session_id
    return {
        "artifact_dir": str(artifact_dir),
        "trace_path": str(artifact_dir / "run_trace.jsonl"),
    }


def _require(facade, session_id: str):
    session = facade.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"会话不存在: {session_id}")
    return session
