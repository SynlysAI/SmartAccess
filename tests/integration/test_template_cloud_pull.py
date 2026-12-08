"""云端模板自动拉取测试。"""

import json
from pathlib import Path

import pytest

from smartaccess.runtime.application.ports import TemplateVersionExists
from smartaccess.runtime.application.template_service import TemplateService
from smartaccess.runtime.domain.template import TemplateVersionStatus
from smartaccess.shared.contracts import AnchorsContract, WorkflowContract
from smartaccess.shared.contracts.io import dump_yaml_contract
from smartaccess.shared.events import EventBus

COPY_VERSION_DIR = Path("templates_cloud") / "tpl_web" / "1.0.0"


def _profile(profile_id: str, *anchor_ids: str) -> AnchorsContract:
    """构造一台设备的锚点配置。

    Args:
        profile_id: 设备 ID。
        *anchor_ids: 设备上的锚点 ID。

    Returns:
        锚点配置契约。
    """
    return AnchorsContract.model_validate(
        {
            "profile_id": profile_id,
            "window_signature": {"title_contains": "测试"},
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
                for anchor_id in anchor_ids
            ],
        }
    )


def _cloud_workflow(anchor_id: str = "开始按钮", version: str = "1.0.0") -> dict:
    """构造一条云端创建的模板工作流。

    Args:
        anchor_id: 单击步骤引用的锚点 ID。
        version: 模板版本。

    Returns:
        工作流字典。
    """
    return {
        "metadata": {
            "workflow_id": "wf_web",
            "anchor_profile": "dev-1",
            "author": "xiaoxu",
            "lifecycle_state": "Published",
            "template_id": "tpl_web",
            "template_version": version,
        },
        "steps": [{"id": "step_1", "anchor_id": anchor_id, "action": "click"}],
    }


class FakeCloudPlatform:
    """返回固定云端模板列表与内容的测试平台。"""

    def __init__(
        self,
        templates: dict[tuple[str, str], dict],
        *,
        offline: bool = False,
    ) -> None:
        """初始化平台。

        Args:
            templates: 键为（模板 ID, 版本），值为含 workflow 与可选 updated_at、
                source（默认 web）的字典。
            offline: 是否模拟平台离线。
        """
        self.templates = templates
        self.offline = offline
        self.fetch_error = ""
        self.fetched: list[tuple[str, str]] = []
        self.publish_conflict = False

    def list_templates(
        self,
        *,
        device_id: str | None = None,
        source_device_id: str | None = None,
    ) -> list[dict]:
        """返回模板列表；离线时抛错。"""
        if self.offline:
            raise RuntimeError("平台离线")
        items = []
        for (template_id, template_version), item in self.templates.items():
            metadata = item["workflow"]["metadata"]
            entry = {
                "template_id": template_id,
                "template_version": template_version,
                "workflow_id": metadata["workflow_id"],
                "anchor_profile": metadata["anchor_profile"],
                "source": item.get("source", "web"),
            }
            if item.get("updated_at"):
                entry["updated_at"] = item["updated_at"]
            items.append(entry)
        return items

    def publish_template(self, payload: dict) -> dict:
        """记录站端发布的模板；设置 publish_conflict 时模拟平台拒绝覆盖云端模板。"""
        if self.publish_conflict:
            raise TemplateVersionExists(
                payload["template_id"], payload["template_version"]
            )
        self.templates[(payload["template_id"], payload["template_version"])] = {
            "source": "smartaccess",
            "workflow": payload["workflow"],
        }
        return {"ok": True}

    def fetch_template(
        self,
        template_id: str,
        template_version: str,
        source_device_id: str | None = None,
    ) -> dict:
        """返回模板详情并记录拉取；离线或设置了 fetch_error 时抛错。"""
        if self.offline:
            raise RuntimeError("平台离线")
        if self.fetch_error:
            raise RuntimeError(self.fetch_error)
        self.fetched.append((template_id, template_version))
        return {
            "template_id": template_id,
            "template_version": template_version,
            "workflow": self.templates[(template_id, template_version)]["workflow"],
        }


def _build_service(
    tmp_path: Path,
    platform: FakeCloudPlatform,
    profiles: dict[str, AnchorsContract] | None,
) -> TemplateService:
    """用给定的平台与本机锚点配置构造模板服务。

    Args:
        tmp_path: 测试工作区。
        platform: 测试平台。
        profiles: 本机锚点配置，键为设备 ID；构造后会按调用时的内容读取。

    Returns:
        模板服务。
    """
    return TemplateService(
        platform=platform,
        workspace_dir=tmp_path,
        event_bus=EventBus(),
        source_device_id="pc-1",
        anchors_loader=(profiles or {}).get,
    )


def _record(service: TemplateService, template_id: str = "tpl_web"):
    """取指定模板最新版本的记录。

    Args:
        service: 模板服务。
        template_id: 模板 ID。

    Returns:
        模板记录。
    """
    return next(
        item
        for item in service.list_all()
        if item.identity.template_id == template_id
    )


def _write_local_template(tmp_path: Path, template_id: str) -> None:
    """在本地模板目录放一条站端发布的模板。

    Args:
        tmp_path: 测试工作区。
        template_id: 模板 ID。
    """
    source = _cloud_workflow()
    workflow = WorkflowContract.model_validate(
        {
            **source,
            "metadata": {
                **source["metadata"],
                "workflow_id": f"wf_{template_id}",
                "template_id": template_id,
            },
        }
    )
    dump_yaml_contract(
        workflow,
        tmp_path / "templates" / template_id / "1.0.0" / "workflow.yaml",
    )


def test_pulls_new_cloud_template_and_marks_runnable(tmp_path: Path) -> None:
    """首次刷新下载云端模板内容，锚点校验通过后标记为可运行。"""
    platform = FakeCloudPlatform(
        {
            ("tpl_web", "1.0.0"): {
                "updated_at": "2026-12-07T00:00:00+00:00",
                "workflow": _cloud_workflow(),
            }
        }
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.source == "cloud"
    assert record.platform_source == "web"
    assert record.pulled is True
    assert record.runnable is True
    assert record.error == ""
    assert record.platform_updated_at == "2026-12-07T00:00:00+00:00"
    assert (tmp_path / COPY_VERSION_DIR / "workflow.yaml").exists()
    meta = json.loads(
        (tmp_path / COPY_VERSION_DIR / "meta.json").read_text(encoding="utf-8")
    )
    assert meta["ok"] is True
    assert meta["pulled"] is True
    assert meta["anchor_profile"] == "dev-1"
    assert not (tmp_path / "templates" / "tpl_web").exists()


def test_does_not_redownload_when_platform_update_time_unchanged(
    tmp_path: Path,
) -> None:
    """平台没有给出更新时间时，重复刷新不重复下载。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    service.refresh_cloud_index()
    service.refresh_cloud_index()

    assert platform.fetched == [("tpl_web", "1.0.0")]
    assert _record(service).runnable is True


def test_redownloads_when_platform_update_time_changes(tmp_path: Path) -> None:
    """平台更新时间变化后重新下载。"""
    item = {"updated_at": "t1", "workflow": _cloud_workflow()}
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): item})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    item["updated_at"] = "t2"
    service.refresh_cloud_index()

    assert platform.fetched == [("tpl_web", "1.0.0"), ("tpl_web", "1.0.0")]
    assert _record(service).platform_updated_at == "t2"


def test_marks_not_runnable_when_anchors_mismatch(tmp_path: Path) -> None:
    """工作流引用的锚点本机没有时保留内容，但标记不可运行。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"workflow": _cloud_workflow(anchor_id="不存在的锚点")}}
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.pulled is True
    assert record.runnable is False
    assert "不匹配" in record.error
    assert (tmp_path / COPY_VERSION_DIR / "workflow.yaml").exists()


def test_marks_not_runnable_when_workflow_invalid(tmp_path: Path) -> None:
    """内容不是合法工作流时不写入文件，只记录原因。"""
    broken = _cloud_workflow()
    broken["steps"][0]["action"] = "explode"
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": broken}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.pulled is False
    assert record.runnable is False
    assert "不是合法工作流" in record.error
    assert not (tmp_path / COPY_VERSION_DIR / "workflow.yaml").exists()


def test_marks_not_runnable_when_workflow_has_migration_errors(tmp_path: Path) -> None:
    """含无法迁移的旧步骤的工作流视为不合法：不写内容、不运行，而不是丢掉步骤后照常运行。"""
    mixed = _cloud_workflow()
    mixed["steps"].append({"id": "step_2", "anchor_id": "开始按钮", "action": "explode"})
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": mixed}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.pulled is False
    assert record.runnable is False
    assert "无法迁移" in record.error
    assert "explode" in record.error
    assert not (tmp_path / COPY_VERSION_DIR / "workflow.yaml").exists()


def test_platform_offline_keeps_local_records(tmp_path: Path) -> None:
    """平台不可用时跳过本轮，不影响本地模板。"""
    _write_local_template(tmp_path, "tpl_local")
    offline = FakeCloudPlatform({}, offline=True)
    service = _build_service(tmp_path, offline, {"dev-1": _profile("dev-1", "开始按钮")})
    assert _record(service, "tpl_local").runnable is True

    stats = service.refresh_cloud_index()

    assert stats.cloud_available is False
    assert _record(service, "tpl_local").runnable is True


def test_prunes_cloud_copy_removed_on_platform(tmp_path: Path) -> None:
    """平台上已删除的云端模板，本地副本与记录一并清理。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    assert (tmp_path / COPY_VERSION_DIR).exists()

    platform.templates.clear()
    service.refresh_cloud_index()

    assert all(item.identity.template_id != "tpl_web" for item in service.list_all())
    assert not (tmp_path / COPY_VERSION_DIR).exists()


def test_keeps_local_record_when_platform_lists_same_identity(tmp_path: Path) -> None:
    """平台列表里有同身份的模板时保留本地记录：来源不变、不下载副本，云端删除后也还在。"""
    _write_local_template(tmp_path, "tpl_web")
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"source": "smartaccess", "workflow": _cloud_workflow()}}
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service)
    assert record.source == "local"
    assert record.runnable is True
    assert record.error == ""
    assert platform.fetched == []
    assert not (tmp_path / COPY_VERSION_DIR).exists()

    platform.templates.clear()
    service.refresh_cloud_index()

    kept = _record(service)
    assert kept.source == "local"
    assert kept.runnable is True


def test_discards_stale_cloud_copy_of_local_template(tmp_path: Path) -> None:
    """旧版本为本站模板下载的多余副本，在本地原件还在时清掉。"""
    _write_local_template(tmp_path, "tpl_web")
    stale_copy = tmp_path / COPY_VERSION_DIR
    stale_copy.mkdir(parents=True)
    (stale_copy / "workflow.yaml").write_text("stale", encoding="utf-8")
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"source": "smartaccess", "workflow": _cloud_workflow()}}
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    assert _record(service).source == "local"
    assert not stale_copy.exists()


def test_station_published_template_keeps_source_after_sync(tmp_path: Path) -> None:
    """站端发布后再同步云端，来源仍是本站发布，不变成云端记录。"""
    platform = FakeCloudPlatform({})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    service.publish(WorkflowContract.model_validate(_cloud_workflow()))

    service.refresh_cloud_index()

    record = _record(service)
    assert record.source == "smartaccess"
    assert record.status == TemplateVersionStatus.PUBLISHED
    assert record.runnable is True
    assert record.error == ""
    assert platform.fetched == []


def test_publish_over_cloud_created_template_leaves_no_local_file(
    tmp_path: Path,
) -> None:
    """发布撞上云端创建的模板版本时撤回本地快照，云端记录照常可见。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}}
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    platform.publish_conflict = True

    with pytest.raises(ValueError, match="不能用发布覆盖"):
        service.publish(WorkflowContract.model_validate(_cloud_workflow()))

    assert not (tmp_path / "templates" / "tpl_web" / "1.0.0").exists()
    record = _record(service)
    assert record.source == "cloud"
    assert record.runnable is True


def test_publish_does_not_supersede_cloud_records(tmp_path: Path) -> None:
    """本站发布新版本时，同模板的云端版本在平台上仍是发布版本，不被归档。"""
    platform = FakeCloudPlatform(
        {
            ("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()},
            ("tpl_web", "1.1.0"): {"workflow": _cloud_workflow(version="1.1.0")},
        }
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    service.publish(WorkflowContract.model_validate(_cloud_workflow(version="1.2.0")))

    statuses = {
        item.identity.template_version: item.status
        for item in service.list_versions("tpl_web")
    }
    assert statuses == {
        "1.0.0": TemplateVersionStatus.PUBLISHED,
        "1.1.0": TemplateVersionStatus.PUBLISHED,
        "1.2.0": TemplateVersionStatus.PUBLISHED,
    }


def test_search_templates_filters_by_source(tmp_path: Path) -> None:
    """来源过滤只保留匹配的记录。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    assert [item.identity.template_id for item in service.search_templates(source="cloud")] == [
        "tpl_web"
    ]
    assert service.search_templates(source="smartaccess") == []


def test_skips_unsafe_template_id(tmp_path: Path) -> None:
    """模板 ID 含路径分隔符时跳过，不下载也不写目录。"""
    platform = FakeCloudPlatform({("../evil", "1.0.0"): {"workflow": _cloud_workflow()}})
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    record = _record(service, "../evil")
    assert record.pulled is False
    assert "非法" in record.error
    assert platform.fetched == []
    assert not (tmp_path / "evil").exists()


def test_revalidates_cached_copy_after_local_anchors_change(tmp_path: Path) -> None:
    """本机锚点配置变化后，已缓存的云端模板自动重新校验，且不重新下载。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"updated_at": "t1", "workflow": _cloud_workflow()}}
    )
    profiles = {"dev-1": _profile("dev-1", "别的锚点")}
    service = _build_service(tmp_path, platform, profiles)
    assert _record(service).runnable is False

    profiles["dev-1"] = _profile("dev-1", "开始按钮")
    service.refresh_cloud_index()

    record = _record(service)
    assert record.runnable is True
    assert record.error == ""
    assert platform.fetched == [("tpl_web", "1.0.0")]


def test_load_runnable_prefers_local_copy_over_cloud_copy(tmp_path: Path) -> None:
    """平台也列出同身份模板时，运行读的仍是本地那份。"""
    _write_local_template(tmp_path, "tpl_web")
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"source": "smartaccess", "workflow": _cloud_workflow()}}
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    assert _record(service).source == "local"

    workflow = service.load_runnable("tpl_web", "1.0.0")

    assert workflow.metadata.workflow_id == "wf_tpl_web"
    assert service.fetch("tpl_web", "1.0.0").metadata.workflow_id == "wf_tpl_web"


def test_load_runnable_reads_cloud_copy_and_explains_failures(tmp_path: Path) -> None:
    """云端副本可运行时读副本；不存在、不可运行时给出中文原因。"""
    platform = FakeCloudPlatform(
        {
            ("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()},
            ("tpl_bad", "1.0.0"): {
                "workflow": {**_cloud_workflow(), "metadata": {
                    **_cloud_workflow()["metadata"],
                    "template_id": "tpl_bad",
                }, "steps": [{"id": "step_1", "anchor_id": "没有的锚点", "action": "click"}]},
            },
        }
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})

    assert service.load_runnable("tpl_web", "1.0.0").metadata.template_id == "tpl_web"
    assert not (tmp_path / "templates" / "tpl_web").exists()

    with pytest.raises(RuntimeError, match="不能在本机运行"):
        service.load_runnable("tpl_bad", "1.0.0")
    with pytest.raises(RuntimeError, match="不存在"):
        service.load_runnable("tpl_none", "1.0.0")


def test_corrupted_meta_json_does_not_break_refresh(tmp_path: Path) -> None:
    """meta.json 被改坏成合法 JSON 但不是对象时，刷新照常进行并重新下载。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"updated_at": "t1", "workflow": _cloud_workflow()}}
    )
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    (tmp_path / COPY_VERSION_DIR / "meta.json").write_text("[]", encoding="utf-8")

    stats = service.refresh_cloud_index()

    assert stats.cloud_available is True
    assert _record(service).runnable is True
    assert len(platform.fetched) == 2


def test_failing_anchor_loader_does_not_break_refresh(tmp_path: Path) -> None:
    """锚点读取函数抛错时只影响该模板并记录原因，不向外抛。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})

    def broken_loader(device_id: str):
        """模拟损坏的锚点存储。"""
        raise RuntimeError("锚点存储损坏")

    service = TemplateService(
        platform=platform,
        workspace_dir=tmp_path,
        event_bus=EventBus(),
        source_device_id="pc-1",
        anchors_loader=broken_loader,
    )

    record = _record(service)
    assert record.runnable is False
    assert "处理失败" in record.error
    assert "锚点存储损坏" in record.error


def test_transient_fetch_failure_is_retried_on_next_refresh(tmp_path: Path) -> None:
    """拉取失败不缓存：平台恢复后下一次刷新自动重试并变为可运行。"""
    platform = FakeCloudPlatform(
        {("tpl_web", "1.0.0"): {"updated_at": "t1", "workflow": _cloud_workflow()}}
    )
    platform.fetch_error = "平台暂时不可用"
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    first = _record(service)
    assert first.pulled is False
    assert first.runnable is False
    assert "拉取失败" in first.error

    platform.fetch_error = ""
    service.refresh_cloud_index()

    assert _record(service).runnable is True
    assert len(platform.fetched) == 1


def test_write_failure_is_retried_on_next_refresh(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """本地写入失败不缓存：恢复后下一次刷新自动重试，平台不下发 updated_at 时也一样。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    original_write = TemplateService._write_cloud_workflow

    def failing_write(self, identity, workflow):
        """模拟磁盘写不进去。"""
        raise OSError("磁盘已满")

    monkeypatch.setattr(TemplateService, "_write_cloud_workflow", failing_write)
    service = _build_service(tmp_path, platform, {"dev-1": _profile("dev-1", "开始按钮")})
    failed = _record(service)
    assert failed.pulled is False
    assert failed.runnable is False
    assert "写入本地失败" in failed.error

    monkeypatch.setattr(TemplateService, "_write_cloud_workflow", original_write)
    service.refresh_cloud_index()

    record = _record(service)
    assert record.pulled is True
    assert record.runnable is True
    assert len(platform.fetched) == 2


def test_load_runnable_revalidates_against_current_anchors(tmp_path: Path) -> None:
    """运行前按当前锚点重新校验：锚点变了之后不刷新也不能运行，结论回写记录。"""
    platform = FakeCloudPlatform({("tpl_web", "1.0.0"): {"workflow": _cloud_workflow()}})
    profiles = {"dev-1": _profile("dev-1", "开始按钮")}
    service = _build_service(tmp_path, platform, profiles)
    assert _record(service).runnable is True

    profiles["dev-1"] = _profile("dev-1", "别的锚点")

    with pytest.raises(RuntimeError, match="不能在本机运行"):
        service.load_runnable("tpl_web", "1.0.0")
    stale = _record(service)
    assert stale.runnable is False
    assert "不匹配" in stale.error
