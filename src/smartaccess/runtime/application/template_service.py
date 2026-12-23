"""模板发布和本地版本索引服务。"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from smartaccess.runtime.application.device_publish import compute_anchors_revision
from smartaccess.runtime.application.ports import (
    PlatformClient,
    PlatformUnauthorized,
    TemplateVersionExists,
    TemplateVersionMissing,
)
from smartaccess.runtime.domain.template import (
    TemplateIdentity,
    TemplateVersionStatus,
)
from smartaccess.shared.contracts import validate_workflow_against_anchors
from smartaccess.shared.contracts.anchors import AnchorsContract
from smartaccess.shared.contracts.io import dump_yaml_contract, load_yaml_contract
from smartaccess.shared.contracts.workflow import WorkflowContract
from smartaccess.shared.events.bus import EventBus
from smartaccess.shared.events.runtime import RuntimeEventName
from smartaccess.shared.logging import get_logger


CLOUD_COPY_DIR = "templates_cloud"
CLOUD_META_FILE = "meta.json"
CLOUD_WORKFLOW_FILE = "workflow.yaml"
UNSAFE_PATH_CHARS = set('/\\:*?"<>|')
MAX_IDENTITY_LENGTH = 128


def _now_text() -> str:
    """返回当前本地时间的 ISO 文本。

    Returns:
        当前时间文本。
    """
    return datetime.now().astimezone().isoformat()


@dataclass(slots=True)
class TemplateRecord:
    """模板版本记录。"""

    identity: TemplateIdentity
    status: TemplateVersionStatus
    anchor_profile: str
    source: str
    published_at: str
    workflow_id: str = ""
    error: str = ""
    pulled: bool = False
    runnable: bool = False
    platform_updated_at: str = ""
    # 云端记录在平台上的来源：web 为云端创建，smartaccess 为站端发布
    platform_source: str = ""


@dataclass(slots=True)
class TemplateStats:
    """模板统计信息。"""

    local_count: int = 0
    cloud_count: int = 0
    failed_count: int = 0
    cloud_available: bool = False


class TemplateService:
    """管理本地模板和平台模板索引。"""

    def __init__(
        self,
        *,
        platform: PlatformClient,
        workspace_dir: Path,
        event_bus: EventBus,
        source_device_id: str = "",
        publisher: str = "",
        device_image_path: str = "",
        anchors_loader: Callable[[str], AnchorsContract | None] | None = None,
    ) -> None:
        """初始化模板服务。

        Args:
            platform: 平台客户端。
            workspace_dir: 工作区目录。
            event_bus: 运行时事件总线。
            source_device_id: 当前 SmartAccess 执行端电脑 ID。
            publisher: 当前登录用户名，发布模板时随 payload 上报给平台。
            device_image_path: 兼容旧调用，设备图片已改到设备接入页按仪器上传。
            anchors_loader: 按设备 ID 读取本机锚点配置的函数，用于校验云端模板。
        """

        del device_image_path
        self._platform = platform
        self._workspace_dir = Path(workspace_dir)
        self._event_bus = event_bus
        self._source_device_id = source_device_id
        self._publisher = publisher
        self._anchors_loader = anchors_loader
        self._records: dict[str, list[TemplateRecord]] = {}
        self._last_cloud_count = 0
        self._cloud_available = False
        self._logger = get_logger()
        self.load_all()
        self.refresh_cloud_index()

    def load_all(self) -> None:
        """加载本地模板工作流。"""

        self._records.clear()
        loaded_count = 0
        for path in sorted((self._workspace_dir / "templates").glob("*/*/workflow.yaml")):
            try:
                workflow = load_yaml_contract(path, WorkflowContract)
            except Exception:  # noqa: BLE001 - 单个坏文件不能阻断启动
                self._logger.exception("模板加载失败: %s", path)
                continue
            record = self._local_record(workflow)
            if record is None:
                continue
            self._upsert(record)
            loaded_count += 1
        if loaded_count:
            self._logger.info("已加载 %d 个本地模板", loaded_count)

    def refresh_cloud_index(self, *, raise_unauthorized: bool = False) -> TemplateStats:
        """刷新平台模板索引，并自动拉取新增或有更新的云端模板内容。

        Args:
            raise_unauthorized: 平台以 401 拒绝认证时是否向上抛出。用户主动点「同步云端」时传 True，
                让界面明确提示重新登录；启动时保持 False，只记日志、不影响本地模板。

        Returns:
            刷新后的模板统计。

        Raises:
            PlatformUnauthorized: 平台返回 401 且 raise_unauthorized 为 True。
        """

        try:
            cloud_templates = self._platform.list_templates(
                source_device_id=self._source_device_id or None,
            )
        except PlatformUnauthorized as exc:
            # 平台返回 401：登录 token 已过期或尚未登录。状态由平台客户端记入共享状态，前端据此提示重新登录
            self._cloud_available = False
            if raise_unauthorized or exc.newly_detected:
                self._logger.warning("云端模板同步被平台拒绝（HTTP 401），请重新登录: %s", exc)
            else:
                self._logger.debug("云端模板同步仍被平台拒绝（HTTP 401）: %s", exc)
            if raise_unauthorized:
                raise
            return self.stats()
        except Exception:  # noqa: BLE001 - 平台不可用不影响本地模板
            self._cloud_available = False
            return self.stats()
        self._cloud_available = True
        self._last_cloud_count = len(cloud_templates)
        self._logger.info("云端模板索引已刷新: 共 %d 个模板", self._last_cloud_count)
        seen: set[TemplateIdentity] = set()
        for item in cloud_templates:
            template_id = str(item.get("template_id") or "").strip()
            template_version = str(
                item.get("template_version") or item.get("version") or ""
            ).strip()
            if not template_id or not template_version:
                continue
            identity = TemplateIdentity(template_id, template_version)
            seen.add(identity)
            if self._find_local(identity) is not None:
                # 本站发布的模板也会出现在平台列表里。本地那份才是源头，运行时读的也是它：
                # 保留本地记录，不让云端记录把来源改成 cloud，也不重复下载副本。
                self._discard_stale_cloud_copy(identity)
                continue
            self._upsert(
                TemplateRecord(
                    identity=identity,
                    status=TemplateVersionStatus.PUBLISHED,
                    anchor_profile=str(
                        item.get("anchor_profile")
                        or item.get("instrument_profile")
                        or ""
                    ),
                    source="cloud",
                    published_at=str(item.get("published_at") or ""),
                    workflow_id=str(item.get("workflow_id") or ""),
                    platform_source=str(item.get("source") or ""),
                )
            )
            try:
                self._ensure_cloud_copy(identity, str(item.get("updated_at") or ""))
            except Exception as exc:  # noqa: BLE001 - 单个模板处理异常不能影响其他模板与服务启动
                self._logger.exception(
                    "云端模板处理失败: %s@%s", template_id, template_version
                )
                self._apply_cloud_state(
                    identity,
                    pulled=False,
                    runnable=False,
                    error=f"云端模板处理失败：{exc}",
                    platform_updated_at="",
                )
        self._prune_cloud_copies(seen)
        return self.stats()

    def stats(self) -> TemplateStats:
        """返回模板统计。"""

        records = self.list_all()
        return TemplateStats(
            local_count=sum(1 for item in records if item.source in {"local", "smartaccess"}),
            cloud_count=self._last_cloud_count,
            failed_count=sum(1 for item in records if item.error),
            cloud_available=self._cloud_available,
        )

    def publish(
        self,
        workflow: WorkflowContract,
        *,
        source: str = "smartaccess",
    ) -> TemplateRecord:
        """发布标准化工作流为模板。

        Args:
            workflow: 工作流契约。
            source: 模板来源。

        Returns:
            模板记录。
        """

        meta = workflow.metadata
        if not meta.template_id or not meta.template_version:
            raise ValueError("发布前必须填写 template_id 与 template_version")
        identity = TemplateIdentity(meta.template_id, meta.template_version)
        self._logger.info("发布模板: %s@%s", identity.template_id, identity.template_version)
        published_at = datetime.now().astimezone().isoformat()
        meta.published_at = published_at
        meta.lifecycle_state = "Published"
        path = self._template_path(identity)
        existed_locally = path.exists()
        dump_yaml_contract(workflow, path)
        error = ""
        status = TemplateVersionStatus.PUBLISHED
        try:
            self._platform.publish_template(
                {
                    "template_id": identity.template_id,
                    "template_version": identity.template_version,
                    "anchor_profile": meta.anchor_profile,
                    "source_device_id": self._source_device_id,
                    "published_by": self._publisher or "smartaccess",
                    "workflow": workflow.model_dump(mode="json", exclude_none=True),
                }
            )
        except TemplateVersionExists as exc:
            # 云端已有这个版本且不是本站发布的（画布创建的版本不能覆盖）。刚写入的本地快照
            # 会在本站挡住这张云端模板，所以撤回它，不留副作用。
            if not existed_locally:
                shutil.rmtree(path.parent, ignore_errors=True)
            raise ValueError(
                f"{identity} 在云端已存在且不是本站发布的，不能用发布覆盖；"
                "请换一个版本号或模板 ID"
            ) from exc
        except Exception as exc:  # noqa: BLE001 - 本地保存成功时记录平台错误
            error = str(exc)
            status = TemplateVersionStatus.DRAFT
        for record in self._records.get(identity.template_id, []):
            # 云端其他版本在平台上仍是发布版本，不随本站发布被归档
            if record.source != "cloud" and record.status == TemplateVersionStatus.PUBLISHED:
                record.status = TemplateVersionStatus.SUPERSEDED
        record = TemplateRecord(
            identity=identity,
            status=status,
            anchor_profile=meta.anchor_profile or "",
            source=source,
            published_at=published_at,
            workflow_id=meta.workflow_id,
            error=error,
            runnable=True,
        )
        self._upsert(record)
        self._event_bus.emit(
            RuntimeEventName.TEMPLATE_PUBLISHED,
            template_id=identity.template_id,
            template_version=identity.template_version,
            error=error,
        )
        if error:
            self._logger.warning("模板发布到平台失败: %s", error)
            raise RuntimeError(f"模板已保存到本地，但发布到 SpecLabOS 失败: {error}")
        self._logger.info("模板发布成功: %s@%s", identity.template_id, identity.template_version)
        return record

    def list_versions(self, template_id: str) -> list[TemplateRecord]:
        """列出指定模板的版本。"""

        return list(self._records.get(template_id, []))

    def list_all(self) -> list[TemplateRecord]:
        """列出全部模板版本，按模板 ID 分组、版本倒序排列。"""

        records: list[TemplateRecord] = []
        for template_id in sorted(self._records):
            versions = sorted(
                self._records[template_id],
                key=lambda r: r.identity.template_version,
                reverse=True,
            )
            records.extend(versions)
        return records

    def search_templates(
        self,
        query: str = "",
        status: str = "",
        source: str = "",
    ) -> list[TemplateRecord]:
        """搜索模板记录。

        Args:
            query: 搜索关键字。
            status: 状态过滤。
            source: 来源过滤（local / smartaccess / cloud）。

        Returns:
            匹配的模板记录。
        """

        needle = query.strip().lower()
        wanted_status = status.strip().lower()
        wanted_source = source.strip()
        records = self.list_all()
        if wanted_status and wanted_status != "all":
            records = [
                item for item in records if item.status.value.lower() == wanted_status
            ]
        if wanted_source:
            records = [item for item in records if item.source == wanted_source]
        if not needle:
            return records
        return [
            item
            for item in records
            if needle
            in " ".join(
                [
                    item.identity.template_id,
                    item.identity.template_version,
                    item.workflow_id,
                    item.status.value,
                    item.anchor_profile,
                    item.source,
                    item.error,
                ]
            ).lower()
        ]

    def delete_version(
        self,
        template_id: str,
        template_version: str,
        *,
        force: bool = False,
    ) -> TemplateRecord:
        """删除本地模板版本。"""

        records = self._records.get(template_id, [])
        target = next(
            (
                item
                for item in records
                if item.identity.template_version == template_version
            ),
            None,
        )
        if target is None:
            raise TemplateVersionMissing(template_id, template_version)
        if target.status == TemplateVersionStatus.PUBLISHED and not force:
            raise ValueError("当前发布版本需要确认后才能删除")
        if target.source == "cloud":
            self._remove_cloud_copy(target.identity)
        records.remove(target)
        path = self._template_path(target.identity)
        if path.exists():
            shutil.rmtree(path.parent)
        if not records:
            self._records.pop(template_id, None)
        self._logger.info("模板版本已删除: %s@%s", template_id, template_version)
        return target

    def update_version_metadata(
        self,
        template_id: str,
        template_version: str,
        *,
        anchor_profile: str | None = None,
    ) -> TemplateRecord:
        """更新模板版本元数据。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。
            anchor_profile: 新的设备锚点配置 ID。

        Returns:
            更新后的模板记录。
        """

        target = self._find_record(template_id, template_version)
        if anchor_profile is not None:
            target.anchor_profile = anchor_profile
            path = self._template_path(target.identity)
            if path.exists():
                workflow = load_yaml_contract(path, WorkflowContract)
                workflow.metadata.anchor_profile = anchor_profile
                dump_yaml_contract(workflow, path)
        return target

    def delete_version_cloud_first(
        self,
        template_id: str,
        template_version: str,
        *,
        force: bool = False,
    ) -> TemplateRecord:
        """先删除云端模板，再删除本地副本。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。
            force: 是否允许删除已发布版本。

        Returns:
            已删除的模板记录。
        """

        target = self._find_record(template_id, template_version)
        if target.status == TemplateVersionStatus.PUBLISHED and not force:
            raise ValueError("当前发布版本需要 force=True 确认后才能删除")
        try:
            self._platform.delete_template(
                template_id,
                template_version,
                source_device_id=self._source_device_id or None,
            )
        except TemplateVersionMissing:
            pass
        except Exception as exc:  # noqa: BLE001 - 云端失败时保留本地副本
            raise RuntimeError(
                f"云端删除模板 {template_id}@{template_version} 失败，本地副本已保留。"
            ) from exc
        return self.delete_version(template_id, template_version, force=True)

    def rollback(self, template_id: str, template_version: str) -> TemplateRecord:
        """回滚到指定模板版本。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            回滚后成为发布版本的模板记录。
        """

        records = self._records.get(template_id, [])
        target = self._find_record(template_id, template_version)
        for record in records:
            if record.status == TemplateVersionStatus.PUBLISHED:
                record.status = TemplateVersionStatus.ROLLED_BACK
        target.status = TemplateVersionStatus.PUBLISHED
        self._logger.info("模板已回滚: %s@%s", template_id, template_version)
        return target

    def fetch(self, template_id: str, template_version: str) -> WorkflowContract:
        """读取本地可执行模板工作流。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            工作流契约。
        """

        path = self._template_path(TemplateIdentity(template_id, template_version))
        if not path.exists():
            raise TemplateVersionMissing(template_id, template_version)
        return load_yaml_contract(path, WorkflowContract)

    def load_runnable(self, template_id: str, template_version: str) -> WorkflowContract:
        """读取可在站端运行的模板内容：本地模板优先，其次是已拉取的云端副本。

        云端副本在运行前按本机当前的锚点配置再校验一次：校验结论是刷新时算的，
        锚点配置此后可能已变化；不通过即抛出，并把结论回写到记录。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            工作流契约。

        Raises:
            RuntimeError: 模板不存在、内容未拉取到本地或未通过本机锚点校验。
        """
        label = f"{template_id}@{template_version}"
        try:
            return self.fetch(template_id, template_version)
        except TemplateVersionMissing:
            pass
        record = self._get_record(TemplateIdentity(template_id, template_version))
        if record is None:
            raise RuntimeError(f"模板 {label} 不存在")
        if record.source != "cloud" or not record.pulled:
            raise RuntimeError(f"模板 {label} 的内容尚未拉取到本地，请点「同步云端」")
        if not record.runnable:
            raise RuntimeError(f"模板 {label} 不能在本机运行：{record.error}")
        path = self._cloud_workflow_path(record.identity)
        if not path.exists():
            raise RuntimeError(f"模板 {label} 的本地内容已丢失，请点「同步云端」")
        workflow = load_yaml_contract(path, WorkflowContract)
        if workflow.migration_errors:
            error = "工作流含无法迁移的步骤"
        else:
            error = self._validate_against_anchors(workflow)
        if error:
            record.runnable = False
            record.error = error
            raise RuntimeError(f"模板 {label} 不能在本机运行：{error}")
        return workflow

    def _local_record(self, workflow: WorkflowContract) -> TemplateRecord | None:
        """由一份本地模板工作流生成记录。

        Args:
            workflow: 模板工作流。

        Returns:
            模板记录；缺少模板身份时返回 None。
        """
        meta = workflow.metadata
        if not meta.template_id or not meta.template_version:
            return None
        return TemplateRecord(
            identity=TemplateIdentity(meta.template_id, meta.template_version),
            status=(
                TemplateVersionStatus.PUBLISHED
                if meta.lifecycle_state == "Published"
                else TemplateVersionStatus.DRAFT
            ),
            anchor_profile=meta.anchor_profile or "",
            source="smartaccess" if getattr(meta, "published_at", None) else "local",
            published_at=getattr(meta, "published_at", None) or "",
            workflow_id=meta.workflow_id,
            runnable=True,
        )

    def _ensure_cloud_copy(self, identity: TemplateIdentity, platform_updated_at: str) -> None:
        """确保一个云端模板的内容已在本地，并按本机锚点校验。

        平台暂时不可用、本地写入失败这类瞬时故障不缓存结论，下一次刷新会重试；
        内容不合法、与本机锚点不匹配这类结论缓存到平台更新该版本或本机锚点变化为止。

        Args:
            identity: 模板身份。
            platform_updated_at: 平台返回的模板更新时间，用来判断是否需要重新下载。
        """
        if not self._is_safe_identity(identity):
            self._logger.warning(
                "云端模板 ID 含非法字符，已跳过拉取: %s", identity.template_id
            )
            self._apply_cloud_state(
                identity,
                pulled=False,
                runnable=False,
                error="模板 ID 或版本含非法字符，无法在站端保存",
                platform_updated_at=platform_updated_at,
            )
            return
        meta = self._read_cloud_meta(identity)
        if (
            meta is not None
            and not meta.get("retry")
            and meta.get("platform_updated_at") == platform_updated_at
        ):
            meta = self._revalidate_if_anchors_changed(identity, meta)
            pulled = bool(meta.get("pulled"))
            self._apply_cloud_state(
                identity,
                pulled=pulled,
                runnable=pulled and bool(meta.get("ok")),
                error=str(meta.get("error") or ""),
                platform_updated_at=platform_updated_at,
            )
            return
        try:
            detail = self._platform.fetch_template(
                identity.template_id,
                identity.template_version,
                source_device_id=self._source_device_id or None,
            )
            workflow_data = detail.get("workflow") if isinstance(detail, dict) else None
        except Exception as exc:  # noqa: BLE001 - 平台暂时不可用或模板已下线：不缓存，下次刷新重试
            self._apply_cloud_state(
                identity,
                pulled=False,
                runnable=False,
                error=f"拉取失败：{exc}",
                platform_updated_at="",
            )
            return
        try:
            workflow = WorkflowContract.model_validate(workflow_data)
            # 契约会把无法迁移的旧步骤丢掉并记入 migration_errors，这样的工作流不能运行。
            if workflow.migration_errors:
                details = "；".join(
                    f"步骤 {item.id}（{item.action}）：{item.reason}"
                    for item in workflow.migration_errors
                )
                raise ValueError(f"工作流含无法迁移的步骤：{details}")
        except Exception as exc:  # noqa: BLE001 - 内容不合法：结论缓存到平台更新该版本为止
            error = f"拉取失败或内容不是合法工作流：{exc}"
            self._write_cloud_meta(
                identity,
                {
                    "platform_updated_at": platform_updated_at,
                    "pulled_at": _now_text(),
                    "pulled": False,
                    "ok": False,
                    "error": error,
                },
            )
            self._apply_cloud_state(
                identity,
                pulled=False,
                runnable=False,
                error=error,
                platform_updated_at=platform_updated_at,
            )
            return
        revision = self._local_anchors_revision(workflow.metadata.anchor_profile)
        error = self._validate_against_anchors(workflow)
        pulled = True
        try:
            self._write_cloud_workflow(identity, workflow)
        except Exception as exc:  # noqa: BLE001 - 本地写入失败：不缓存，下次刷新重试
            pulled = False
            error = f"模板内容写入本地失败：{exc}"
        self._write_cloud_meta(
            identity,
            {
                "platform_updated_at": platform_updated_at if pulled else "",
                "pulled_at": _now_text(),
                "pulled": pulled,
                "retry": not pulled,
                "ok": pulled and not error,
                "error": error,
                "anchor_profile": workflow.metadata.anchor_profile,
                "anchors_revision": revision,
            },
        )
        self._apply_cloud_state(
            identity,
            pulled=pulled,
            runnable=pulled and not error,
            error=error,
            platform_updated_at=platform_updated_at,
        )

    def _revalidate_if_anchors_changed(
        self,
        identity: TemplateIdentity,
        meta: dict,
    ) -> dict:
        """本机锚点配置变化时，用本地副本重新校验云端模板。

        Args:
            identity: 模板身份。
            meta: 本地副本的元数据。

        Returns:
            更新后的元数据。
        """
        if not meta.get("pulled"):
            return meta
        revision = self._local_anchors_revision(str(meta.get("anchor_profile") or ""))
        if meta.get("anchors_revision") == revision:
            return meta
        try:
            workflow = load_yaml_contract(
                self._cloud_workflow_path(identity),
                WorkflowContract,
            )
        except Exception as exc:  # noqa: BLE001 - 内容读不出来时按不可运行处理
            meta = {
                **meta,
                "ok": False,
                "error": f"本地模板内容无法读取：{exc}",
                "anchors_revision": revision,
            }
            self._write_cloud_meta(identity, meta)
            return meta
        error = self._validate_against_anchors(workflow)
        meta = {**meta, "ok": not error, "error": error, "anchors_revision": revision}
        self._write_cloud_meta(identity, meta)
        return meta

    def _validate_against_anchors(self, workflow: WorkflowContract) -> str:
        """用本机锚点配置校验一份工作流。

        Args:
            workflow: 工作流契约。

        Returns:
            失败原因；通过时为空字符串。
        """
        device_id = workflow.metadata.anchor_profile
        profile = (
            self._anchors_loader(device_id)
            if self._anchors_loader is not None and device_id
            else None
        )
        if profile is None:
            return f"本机不存在锚点配置：{device_id}"
        issues = validate_workflow_against_anchors(workflow, profile)
        if issues:
            return "与本机锚点配置不匹配：" + "；".join(issues)
        return ""

    def _local_anchors_revision(self, device_id: str) -> str:
        """计算一台设备在本机的锚点版本号。

        Args:
            device_id: 设备 ID。

        Returns:
            锚点版本号；取不到设备时为空字符串。
        """
        profile = (
            self._anchors_loader(device_id)
            if self._anchors_loader is not None and device_id
            else None
        )
        if profile is None:
            return ""
        return compute_anchors_revision(profile.model_dump(mode="json"))

    def _apply_cloud_state(
        self,
        identity: TemplateIdentity,
        *,
        pulled: bool,
        runnable: bool,
        error: str,
        platform_updated_at: str,
    ) -> None:
        """把拉取与校验结论写到模板记录上。

        Args:
            identity: 模板身份。
            pulled: 内容是否已在本地。
            runnable: 能否在站端运行。
            error: 失败原因。
            platform_updated_at: 平台返回的模板更新时间。
        """
        record = self._get_record(identity)
        if record is None or record.source != "cloud":
            return
        record.pulled = pulled
        record.runnable = runnable
        record.error = error
        record.platform_updated_at = platform_updated_at

    def _prune_cloud_copies(self, seen: set[TemplateIdentity]) -> None:
        """清理平台上已不存在的云端模板。

        Args:
            seen: 平台当前返回的模板身份集合。
        """
        for template_id in list(self._records):
            for record in list(self._records[template_id]):
                if record.source != "cloud" or record.identity in seen:
                    continue
                self._remove_cloud_copy(record.identity)
                self._records[template_id].remove(record)
                if self._template_path(record.identity).exists():
                    self._restore_local_record(record.identity)
                if not self._records.get(template_id):
                    self._records.pop(template_id, None)

    def _restore_local_record(self, identity: TemplateIdentity) -> None:
        """本地模板目录存在同一身份的文件时恢复其记录。

        Args:
            identity: 模板身份。
        """
        try:
            workflow = load_yaml_contract(self._template_path(identity), WorkflowContract)
        except Exception:  # noqa: BLE001 - 文件损坏时保持无记录
            self._logger.exception("本地模板加载失败: %s", identity)
            return
        record = self._local_record(workflow)
        if record is not None:
            self._upsert(record)

    def _remove_cloud_copy(self, identity: TemplateIdentity) -> None:
        """删除一个云端模板的本地副本目录。

        Args:
            identity: 模板身份。
        """
        if self._is_safe_identity(identity):
            shutil.rmtree(self._cloud_dir(identity), ignore_errors=True)

    def _get_record(self, identity: TemplateIdentity) -> TemplateRecord | None:
        """按模板身份查找记录。

        Args:
            identity: 模板身份。

        Returns:
            模板记录；不存在时返回 None。
        """

        return next(
            (
                item
                for item in self._records.get(identity.template_id, [])
                if item.identity.template_version == identity.template_version
            ),
            None,
        )

    def _find_local(self, identity: TemplateIdentity) -> TemplateRecord | None:
        """查找一个模板身份在本地的记录。

        这里的本地指本地草稿或本站发布的模板，不含只拉了副本的云端记录。

        Args:
            identity: 模板身份。

        Returns:
            本地模板记录；没有或只是云端记录时返回 None。
        """

        record = self._get_record(identity)
        if record is None or record.source == "cloud":
            return None
        return record

    def _discard_stale_cloud_copy(self, identity: TemplateIdentity) -> None:
        """清掉本地模板身份下多余的云端副本。

        旧版本会把本站发布的模板再下载一份到 templates_cloud/；
        本地原件还在时这份副本永远不会被读到。

        Args:
            identity: 模板身份。
        """

        if self._is_safe_identity(identity) and self._template_path(identity).exists():
            self._remove_cloud_copy(identity)

    @staticmethod
    def _is_safe_identity(identity: TemplateIdentity) -> bool:
        """判断模板身份能否安全地作为目录名。

        Args:
            identity: 模板身份。

        Returns:
            模板 ID 与版本都合法时返回 True。
        """
        for value in (identity.template_id, identity.template_version):
            if not value or value != value.strip() or value in {".", ".."}:
                return False
            if len(value) > MAX_IDENTITY_LENGTH:
                return False
            if any(char in UNSAFE_PATH_CHARS for char in value):
                return False
        return True

    def _cloud_dir(self, identity: TemplateIdentity) -> Path:
        """返回云端模板副本的版本目录。

        Args:
            identity: 模板身份。

        Returns:
            版本目录路径。
        """
        return (
            self._workspace_dir
            / CLOUD_COPY_DIR
            / identity.template_id
            / identity.template_version
        )

    def _cloud_workflow_path(self, identity: TemplateIdentity) -> Path:
        """返回云端模板副本的工作流文件路径。

        Args:
            identity: 模板身份。

        Returns:
            工作流文件路径。
        """
        return self._cloud_dir(identity) / CLOUD_WORKFLOW_FILE

    def _cloud_meta_path(self, identity: TemplateIdentity) -> Path:
        """返回云端模板副本的元数据文件路径。

        Args:
            identity: 模板身份。

        Returns:
            元数据文件路径。
        """
        return self._cloud_dir(identity) / CLOUD_META_FILE

    def _read_cloud_meta(self, identity: TemplateIdentity) -> dict | None:
        """读取云端模板副本的元数据。

        Args:
            identity: 模板身份。

        Returns:
            元数据字典；不存在或损坏时返回 None。
        """
        path = self._cloud_meta_path(identity)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _write_cloud_meta(self, identity: TemplateIdentity, meta: dict) -> None:
        """写入云端模板副本的元数据；失败只记日志。

        Args:
            identity: 模板身份。
            meta: 元数据字典。
        """
        try:
            self._write_text_atomic(
                self._cloud_meta_path(identity),
                json.dumps(meta, ensure_ascii=False, indent=2),
            )
        except OSError:
            self._logger.exception("云端模板元数据写入失败: %s", identity)

    def _write_cloud_workflow(
        self,
        identity: TemplateIdentity,
        workflow: WorkflowContract,
    ) -> None:
        """把云端模板内容写到本地副本。

        Args:
            identity: 模板身份。
            workflow: 工作流契约。

        Raises:
            OSError: 目录无法创建或文件无法写入。
        """
        path = self._cloud_workflow_path(identity)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{CLOUD_WORKFLOW_FILE}.tmp")
        dump_yaml_contract(workflow, tmp)
        tmp.replace(path)

    @staticmethod
    def _write_text_atomic(path: Path, text: str) -> None:
        """先写临时文件再替换，避免留下写了一半的文件。

        Args:
            path: 目标文件路径。
            text: 文件内容。
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)

    def _template_path(self, identity: TemplateIdentity) -> Path:
        """返回模板工作流路径。"""

        return (
            self._workspace_dir
            / "templates"
            / identity.template_id
            / identity.template_version
            / "workflow.yaml"
        )

    def _upsert(self, record: TemplateRecord) -> None:
        """插入或更新模板记录。"""

        records = self._records.setdefault(record.identity.template_id, [])
        for index, existing in enumerate(records):
            if existing.identity.template_version == record.identity.template_version:
                records[index] = record
                return
        records.append(record)

    def _find_record(
        self,
        template_id: str,
        template_version: str,
    ) -> TemplateRecord:
        """查找模板版本记录。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            模板记录。
        """

        records = self._records.get(template_id, [])
        target = next(
            (
                item
                for item in records
                if item.identity.template_version == template_version
            ),
            None,
        )
        if target is None:
            raise TemplateVersionMissing(template_id, template_version)
        return target
