"""工作流端点测试。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from .test_instruments import _DEVICE, _payload


def _workflow(workflow_id: str = "wf_demo") -> dict:
    return {
        "metadata": {
            "workflow_id": workflow_id,
            "anchor_profile": _DEVICE,
            "author": "tester",
            "lifecycle_state": "Draft",
            "experiment_type": "generic_automation",
        },
        "steps": [
            {"id": "step_1", "action": "type", "anchor_id": "start_button", "value": "{input}"},
            {"id": "step_2", "action": "click", "anchor_id": "start_button"},
            {
                "id": "step_3",
                "action": "ocr",
                "anchor_id": "start_button",
                "expected_text": "完成",
                "match_mode": "contains",
            },
        ],
        "retry_policy": {"max_attempts": 1},
    }


def test_save_list_get_delete_workflow(auth: TestClient) -> None:
    created = auth.put("/api/workflows/wf_demo", json=_workflow())
    assert created.status_code == 200, created.text
    assert created.json()["metadata"]["workflow_id"] == "wf_demo"
    listed = auth.get("/api/workflows").json()
    assert [w["workflow_id"] for w in listed] == ["wf_demo"]
    assert listed[0]["step_count"] == 3
    fetched = auth.get("/api/workflows/wf_demo").json()
    assert [s["id"] for s in fetched["steps"]] == ["step_1", "step_2", "step_3"]
    assert auth.delete("/api/workflows/wf_demo").json() == {"ok": True}
    assert auth.get("/api/workflows/wf_demo").status_code == 404


def test_save_rejects_id_mismatch(auth: TestClient) -> None:
    assert auth.put("/api/workflows/other", json=_workflow("wf_demo")).status_code == 400


def test_standardize_reports_issues(auth: TestClient) -> None:
    result = auth.post("/api/workflows/standardize", json=_workflow()).json()
    assert result["ok"] is False
    assert result["issues"]


def test_run_summary_without_device(auth: TestClient) -> None:
    auth.put("/api/workflows/wf_demo", json=_workflow())
    data = auth.get("/api/workflows/wf_demo/run-summary").json()
    assert data["device_found"] is False
    assert data["status_text"] == "未找到绑定设备配置"


def test_run_summary_with_device(auth: TestClient) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    auth.put("/api/workflows/wf_demo", json=_workflow())
    data = auth.get("/api/workflows/wf_demo/run-summary").json()
    assert data["device_found"] is True
    assert data["anchor_count"] == 2
    assert data["ocr_anchor_count"] == 1


def test_input_fields(auth: TestClient) -> None:
    auth.put("/api/workflows/wf_demo", json=_workflow())
    fields = auth.get("/api/workflows/wf_demo/input-fields").json()
    assert fields == [
        {"step_id": "step_1", "action": "type", "anchor_id": "start_button", "template": "{input}"}
    ]


def test_increment_preview(auth: TestClient) -> None:
    rule = {"pattern": "{device_id}-{counter:03d}", "start": 1, "width": 3, "sequence_key": "default"}
    data = auth.get(
        "/api/workflows/increment-preview",
        params={"workflow_id": "wf_demo", "rule": json.dumps(rule)},
    ).json()
    assert data["value"] == 1


def test_increment_preview_rejects_bad_json(auth: TestClient) -> None:
    response = auth.get(
        "/api/workflows/increment-preview", params={"workflow_id": "wf", "rule": "not json"}
    )
    assert response.status_code == 400


def test_ai_draft_without_generator_is_409(auth: TestClient) -> None:
    response = auth.post("/api/workflows/ai-draft", json={"prompt": "打开软件", "context": {}})
    assert response.status_code == 409
    assert auth.get("/api/workflows/ai-label").json()["label"] == "未配置"
