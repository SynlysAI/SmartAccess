"""设备接入端点测试。"""

from __future__ import annotations

import base64

from fastapi.testclient import TestClient

_PNG = base64.b64encode(b"fake-png").decode("ascii")
_DEVICE = "氟基-2236实验室-元能极片电阻仪-01"


def _payload(device_id: str = _DEVICE) -> dict:
    return {
        "title_contains": "元能极片电阻仪",
        "device_image_path": "",
        "main_capture_png": _PNG,
        "views": [
            {
                "view_id": "main",
                "title_contains": "元能极片电阻仪",
                "capture_png": _PNG,
                "capture_metadata": {
                    "width": 1000,
                    "height": 600,
                    "offset_x": 0,
                    "offset_y": 0,
                },
                "capture_windows": [{"title": "x", "hwnd": 1}],
                "anchors": [
                    {
                        "id": "start_button",
                        "action_region": {"x": 100, "y": 200, "width": 50, "height": 20},
                        "precheck": {
                            "mode": "text",
                            "region": {"x": 100, "y": 200, "width": 50, "height": 20},
                        },
                    }
                ],
            },
            {
                "view_id": "view_1",
                "title_contains": "设置弹窗",
                "capture_png": _PNG,
                "capture_metadata": {"width": 400, "height": 300},
                "anchors": [
                    {
                        "id": "ok_button",
                        "action_region": {"x": 10, "y": 10, "width": 40, "height": 20},
                    }
                ],
            },
        ],
    }


def test_save_and_get_instrument(auth: TestClient) -> None:
    response = auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["profile_id"] == _DEVICE
    assert "image_path" in detail
    assert len(detail["anchors"]) == 2
    main = detail["views"][0]
    assert main["anchors"][0]["action_region"]["normalized"]["x"] == 0.1
    assert main["capture_url"].endswith("/capture?view=main")

    listed = auth.get("/api/instruments").json()
    assert listed[0]["device_id"] == _DEVICE
    assert listed[0]["ocr_anchor_count"] == 1
    assert listed[0]["view_count"] == 2

    capture = auth.get(f"/api/instruments/{_DEVICE}/capture?view=main")
    assert capture.status_code == 200
    assert capture.content == b"fake-png"
    assert capture.headers["content-type"] == "image/png"
    view_capture = auth.get(f"/api/instruments/{_DEVICE}/capture?view=view_1")
    assert view_capture.content == b"fake-png"


def test_save_rejects_invalid_device_id(auth: TestClient) -> None:
    response = auth.put("/api/instruments/bad id", json=_payload("bad id"))
    assert response.status_code in {400, 422}


def test_save_requires_anchor_and_main_title(auth: TestClient) -> None:
    payload = _payload()
    payload["views"][0]["anchors"] = []
    response = auth.put(f"/api/instruments/{_DEVICE}", json=payload)
    assert response.status_code == 200
    payload = _payload()
    payload["views"][0]["anchors"] = []
    payload["views"][1]["anchors"] = []
    response = auth.put(f"/api/instruments/{_DEVICE}", json=payload)
    assert response.status_code == 400
    payload = _payload()
    payload["views"] = [payload["views"][1]]
    response = auth.put(f"/api/instruments/{_DEVICE}", json=payload)
    assert response.status_code == 400
    assert "main" in response.json()["detail"]


def test_save_removes_stale_view_capture(auth: TestClient, tmp_path) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    stale = tmp_path / "anchors" / _DEVICE / "views" / "view_1" / "capture.png"
    assert stale.is_file()
    payload = _payload()
    payload["views"] = [payload["views"][0]]
    assert auth.put(f"/api/instruments/{_DEVICE}", json=payload).status_code == 200
    assert not stale.exists()


def test_delete_instrument(auth: TestClient) -> None:
    auth.put(f"/api/instruments/{_DEVICE}", json=_payload())
    assert auth.delete(f"/api/instruments/{_DEVICE}").json() == {"ok": True}
    assert auth.get(f"/api/instruments/{_DEVICE}").status_code == 404


def test_ai_draft_without_generator_is_409(auth: TestClient) -> None:
    response = auth.post("/api/instruments/ai-draft", json={"prompt": "描述", "context": {}})
    assert response.status_code == 409


def test_publish_requires_login(app, auth: TestClient) -> None:
    """未登录时发布设备被拦截，提示先登录。"""

    app.state.facade.settings().device_id = "pc-test"
    response = auth.post(f"/api/instruments/{_DEVICE}/publish", json={"window_title": "x"})
    assert response.status_code == 409
    assert "登录" in response.json()["detail"]


def test_publish_requires_saved_device(app, auth: TestClient) -> None:
    app.state.facade.settings().device_id = "pc-test"
    app.state.facade.settings().speclabos_username = "tester"
    response = auth.post(f"/api/instruments/{_DEVICE}/publish", json={"window_title": "x"})
    assert response.status_code == 409
    assert "先保存" in response.json()["detail"]
