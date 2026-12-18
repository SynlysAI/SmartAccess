"""设备发布载荷测试：设备信息加锚点配置。"""

from pathlib import Path

import pytest

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.application.device_publish import (
    build_device_sync_payload,
    compute_anchors_revision,
)
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import AnchorsContract


def _profile(device_id: str = "dev-1") -> AnchorsContract:
    """构造一台带两个锚点的设备配置。

    Args:
        device_id: 设备 ID。

    Returns:
        锚点配置契约。
    """
    return AnchorsContract.model_validate(
        {
            "profile_id": device_id,
            "window_signature": {"title_contains": "电阻仪"},
            "anchors": [
                {
                    "id": anchor_id,
                    "action_region": {
                        "pixel": {"x": 10, "y": 10, "width": 80, "height": 32},
                        "normalized": {
                            "x": 0.01,
                            "y": 0.01,
                            "width": 0.08,
                            "height": 0.03,
                        },
                    },
                }
                for anchor_id in ("开始按钮", "样品编号")
            ],
        }
    )


def test_sync_payload_carries_anchors_and_revision() -> None:
    """发布载荷包含设备信息、锚点配置全量与锚点版本号。"""
    payload = build_device_sync_payload(
        _profile(),
        node_id="pc-workstation",
        window_title="电阻仪",
        published_by="xiaoxu",
    )

    assert payload["device_id"] == "dev-1"
    assert payload["node_id"] == "pc-workstation"
    assert payload["name"] == "dev-1"
    assert payload["window_title"] == "电阻仪"
    assert payload["published_by"] == "xiaoxu"
    assert payload["anchors_revision"].startswith("sha256:")
    assert len(payload["anchors_revision"]) == len("sha256:") + 64
    assert payload["anchors"]["profile_id"] == "dev-1"
    assert [item["id"] for item in payload["anchors"]["anchors"]] == [
        "开始按钮",
        "样品编号",
    ]
    assert payload["anchors"] == _profile().model_dump(mode="json")


def test_revision_ignores_key_order_and_changes_with_content() -> None:
    """版本号与键序无关；内容变化时版本号变化。"""
    first = compute_anchors_revision({"b": 1, "a": {"y": [1, 2], "x": "值"}})
    reordered = compute_anchors_revision({"a": {"x": "值", "y": [1, 2]}, "b": 1})
    changed = compute_anchors_revision({"b": 2, "a": {"y": [1, 2], "x": "值"}})

    assert first == reordered
    assert first != changed


def test_facade_publish_requires_login(tmp_path: Path) -> None:
    """未登录时发布设备被拦截，不向平台发送任何数据。"""
    settings = AppSettings(workspace_dir=tmp_path)
    settings.device_id = "pc-workstation"
    settings.platform_provider = "stub"
    facade = build_runtime_facade(settings)
    facade.save_instrument(_profile())

    with pytest.raises(RuntimeError, match="登录"):
        facade.sync_instrument_to_platform("dev-1", "电阻仪")

    assert facade.providers()["platform"].uploads == []


def test_facade_publish_sends_anchors(tmp_path: Path) -> None:
    """门面的发布把锚点配置与版本号发给平台，原有五个字段不变。"""
    settings = AppSettings(workspace_dir=tmp_path)
    settings.device_id = "pc-workstation"
    settings.speclabos_username = "tester"
    settings.platform_provider = "stub"
    facade = build_runtime_facade(settings)
    facade.save_instrument(_profile())

    facade.sync_instrument_to_platform("dev-1", "电阻仪")

    platform = facade.providers()["platform"]
    payloads = [
        payload for kind, payload in platform.uploads if kind == "sync_device"
    ]
    assert len(payloads) == 1
    sent = payloads[0]
    assert sent["device_id"] == "dev-1"
    assert sent["node_id"] == "pc-workstation"
    assert sent["name"] == "dev-1"
    assert sent["window_title"] == "电阻仪"
    assert sent["published_by"] == "tester"
    assert sent["anchors_revision"].startswith("sha256:")
    assert sent["anchors"]["profile_id"] == "dev-1"


def test_facade_publish_uploads_view_captures(tmp_path: Path) -> None:
    """发布时把各视图的校准截图一并发给平台；没有截图的视图不上传。"""
    settings = AppSettings(workspace_dir=tmp_path)
    settings.device_id = "pc-workstation"
    settings.speclabos_username = "tester"
    settings.platform_provider = "stub"
    facade = build_runtime_facade(settings)
    facade.save_instrument(_profile())
    facade.save_instrument_capture("dev-1", b"main-capture")

    failed = facade.sync_instrument_to_platform("dev-1", "电阻仪")

    platform = facade.providers()["platform"]
    uploads = [
        payload for kind, payload in platform.uploads if kind == "view_image"
    ]
    assert failed == []
    assert [(item["view_id"], item["size"]) for item in uploads] == [
        ("main", len(b"main-capture"))
    ]
    assert uploads[0]["anchors_revision"].startswith("sha256:")
    assert uploads[0]["device_id"] == "dev-1"


def test_facade_publish_reports_failed_view_capture(tmp_path: Path) -> None:
    """单个视图截图上传失败不中断发布，返回失败的视图 ID 供界面提示。"""
    settings = AppSettings(workspace_dir=tmp_path)
    settings.device_id = "pc-workstation"
    settings.speclabos_username = "tester"
    settings.platform_provider = "stub"
    facade = build_runtime_facade(settings)
    facade.save_instrument(_profile())
    facade.save_instrument_capture("dev-1", b"main-capture")
    platform = facade.providers()["platform"]

    def _fail_upload(*args, **kwargs):
        raise RuntimeError("platform offline")

    platform.upload_view_image = _fail_upload  # type: ignore[method-assign]

    failed = facade.sync_instrument_to_platform("dev-1", "电阻仪")

    assert failed == ["main"]
    assert any(kind == "sync_device" for kind, _ in platform.uploads)
