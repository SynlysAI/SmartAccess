"""桌面 UI 使用的粗粒度运行时门面。"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, replace
from pathlib import Path
import threading
import time
from typing import TYPE_CHECKING, Any

from smartaccess.runtime.application.ports import (
    ArtifactStore,
    AutomationProvider,
    OcrReading,
    PlatformClient,
    VisionProvider,
    WindowInfo,
    InstrumentProfileDraftGenerator,
)
from smartaccess.runtime.application.anchor_service import AnchorService
from smartaccess.runtime.application.incident_service import IncidentService
from smartaccess.runtime.application.migration_service import (
    MigrationReport,
    MigrationService,
)
from smartaccess.runtime.application.platform_sync_service import PlatformSyncService
from smartaccess.runtime.application.run_session_service import (
    IncrementCounterService,
    RunSessionService,
)
from smartaccess.runtime.application.template_service import (
    TemplateRecord,
    TemplateStats,
    TemplateService,
)
from smartaccess.runtime.application.workflow_service import (
    StandardizationResult,
    WorkflowService,
)
from smartaccess.runtime.application.workspace_service import (
    DashboardProjection,
    WorkspaceService,
)
from smartaccess.runtime.application.workflow_input_resolver import (
    resolve_runtime_input_placeholders,
)
from smartaccess.runtime.domain.run_session import RunContext, RunSession, RunStep
from smartaccess.runtime.orchestration import Orchestrator
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts.anchors import AnchorDefinition, AnchorsContract
from smartaccess.shared.contracts.capability import InstrumentCapability
from smartaccess.shared.contracts.run_trace import RunTraceRecord
from smartaccess.shared.contracts.workflow import WorkflowContract, WorkflowIncrementRule
from smartaccess.shared.events.bus import EventBus, Subscriber
from smartaccess.shared.logging import get_logger

if TYPE_CHECKING:  # station 包会反向导入本模块，运行期只能懒加载
    from smartaccess.station.mcp_call_log import McpCallLog, McpCallRecord


@dataclass(slots=True)
class RuntimeStatus:
    """运行时依赖状态摘要。"""

    workspace_dir: Path
    automation_provider: str
    ocr_mode: str
    platform_provider: str
    ai_text_provider: str
    ai_vision_provider: str


@dataclass(frozen=True, slots=True)
class McpStatus:
    """Unified MCP 服务状态（桌面「AI 接管」面板展示用）。

    ``state`` 只有三种：``running`` / ``stopped`` / ``error``；``reason`` 说明原因，
    ``warning`` 只在「界面设置已应用、但进程环境变量会在重启后覆盖它」时出现。
    """

    state: str
    host: str
    port: int
    url: str | None = None
    token_path: Path | None = None
    token_source: str = "none"
    reason: str = ""
    warning: str | None = None


class RuntimeFacade:
    """桌面层访问运行时能力的统一入口。"""

    def __init__(
        self,
        *,
        settings: AppSettings,
        event_bus: EventBus,
        automation: AutomationProvider,
        vision: VisionProvider,
        platform: PlatformClient,
        artifacts: ArtifactStore,
        anchors: AnchorService,
        workflows: WorkflowService,
        templates: TemplateService,
        workspace: WorkspaceService,
        run_sessions: RunSessionService,
        incidents: IncidentService,
        platform_sync: PlatformSyncService,
        increment_counters: IncrementCounterService | None = None,
        orchestrator: Orchestrator | None = None,
        migration: MigrationService | None = None,
        ai_generator: InstrumentProfileDraftGenerator | None = None,
        capabilities: Any | None = None,
        data_intelligence: Any | None = None,
    ) -> None:
        """初始化运行时门面。

        Args:
            settings: 应用配置。
            event_bus: 运行时事件总线。
            automation: 自动化适配器。
            vision: 视觉适配器。
            platform: 平台适配器。
            artifacts: 运行产物存储。
            anchors: 锚点服务。
            workflows: 工作流服务。
            templates: 模板服务。
            workspace: 工作区概览服务。
            run_sessions: 运行会话服务。
            incidents: 异常服务。
            platform_sync: 平台同步服务。
            orchestrator: 可选工作流编排器。
            migration: 可选旧工作区导入服务。
            ai_generator: 可选 AI 草稿生成器。
            capabilities: 能力描述存储（``CapabilityStore``）；为空时不提供能力访谈与存储。
            data_intelligence: 数据智能服务（``DataIntelligenceService``）；为空时 MCP 工具面
                会按工作区自建一个。
        """

        self._settings = settings
        self._event_bus = event_bus
        self._automation = automation
        self._vision = vision
        self._platform = platform
        self._artifacts = artifacts
        self._anchors = anchors
        self._workflows = workflows
        self._templates = templates
        self._workspace = workspace
        self._run_sessions = run_sessions
        self._incidents = incidents
        self._platform_sync = platform_sync
        self._increment_counters = increment_counters
        self._orchestrator = orchestrator
        self._migration = migration
        self._ai_generator = ai_generator
        self._capabilities = capabilities
        self._data_intelligence = data_intelligence
        self._logger = get_logger()
        self._mcp: Any | None = None
        self._mcp_call_log: McpCallLog | None = None
        self._evolution: Any | None = None
        self._evolution_lock = threading.Lock()

    @property
    def evolution(self) -> Any:
        """Edge Evolution Runtime（提案收件 / 评测 / 生命周期 / 灰度）；首次访问时构造。"""

        if self._evolution is None:
            with self._evolution_lock:
                if self._evolution is None:
                    from smartaccess.runtime.evolution.service import EvolutionService

                    self._evolution = EvolutionService(self)
        return self._evolution

    @property
    def capabilities(self) -> Any | None:
        """返回能力描述存储；未装配时为 None。"""

        return self._capabilities

    @property
    def data_intelligence(self) -> Any | None:
        """返回数据智能服务；未装配时为 None。"""

        return self._data_intelligence

    def subscribe(self, callback: Subscriber):
        """订阅运行时事件。

        Args:
            callback: 事件回调。

        Returns:
            取消订阅函数。
        """

        return self._event_bus.subscribe(callback)

    def status(self) -> RuntimeStatus:
        """返回运行时状态摘要。"""

        return RuntimeStatus(
            workspace_dir=Path(self._settings.workspace_dir),
            automation_provider=self._settings.automation_provider,
            ocr_mode=self._settings.ocr_mode,
            platform_provider=self._settings.platform_provider,
            ai_text_provider=self._settings.ai_text_provider,
            ai_vision_provider=self._settings.ai_vision_provider,
        )

    def workspace_dir(self) -> Path:
        """返回 工作区目录。"""

        return Path(self._settings.workspace_dir)

    def settings(self) -> AppSettings:
        """返回应用配置。"""

        return self._settings

    def preview_increment_value(
        self,
        workflow_id: str,
        rule: dict[str, Any] | WorkflowIncrementRule,
    ) -> int:
        """Return the next persisted increment value for a workflow rule."""

        normalized = (
            rule
            if isinstance(rule, WorkflowIncrementRule)
            else WorkflowIncrementRule.model_validate(rule)
        )
        if self._increment_counters is None:
            return normalized.start
        return self._increment_counters.preview_next(workflow_id, normalized)

    def discover_windows(self) -> list[WindowInfo]:
        """扫描可接入窗口。"""

        return self._automation.discover_windows()

    def capture_window(self, hwnd: int) -> bytes | None:
        """截取指定窗口。

        Args:
            hwnd: 窗口句柄。

        Returns:
            PNG 字节；失败时返回 None。
        """

        return self._automation.capture_window(hwnd)

    def capture_windows(self, hwnds: list[int]) -> bytes | None:
        """截取多个窗口的屏幕联合区域。

        Args:
            hwnds: 窗口句柄列表。

        Returns:
            PNG 字节；失败时返回 None。
        """

        method = getattr(self._automation, "capture_windows", None)
        if callable(method):
            return method(hwnds)
        if len(hwnds) == 1:
            return self._automation.capture_window(hwnds[0])
        return None

    def capture_metadata(self) -> dict[str, int]:
        """返回当前自动化提供者记录的最近一次截图画布元数据。

        Returns:
            元数据字典；提供者不支持时为空字典。
        """

        method = getattr(self._automation, "last_capture_metadata", None)
        return dict(method()) if callable(method) else {}

    def capture_error_reason(self) -> str:
        """返回当前自动化提供者记录的最近一次截图失败原因。"""

        method = getattr(self._automation, "last_capture_error", None)
        return str(method() or "") if callable(method) else ""

    def platform_health(self) -> bool:
        """返回平台连接是否可用。"""

        return self._platform.health()

    def dashboard(self) -> DashboardProjection:
        """返回运行概览投影。"""

        return self._workspace.dashboard()

    def list_instruments(self) -> list[AnchorsContract]:
        """列出设备锚点配置。"""

        return self._anchors.list_profiles()

    def get_instrument(self, device_id: str | None) -> AnchorsContract | None:
        """读取设备锚点配置。"""

        return self._anchors.get_profile(device_id)

    def load_device_image_path(self, device_id: str) -> str:
        """读取设备展示图片路径。

        Args:
            device_id: 设备 ID。

        Returns:
            本地图片路径。
        """
        return self._anchors.load_device_image_path(device_id)

    def save_device_image_path(self, device_id: str, image_path: str) -> str:
        """把设备展示图片复制到锚点目录。

        Args:
            device_id: 设备 ID。
            image_path: 用户选择的图片路径，空字符串表示清除。

        Returns:
            锚点目录中的图片路径；已清除时返回空字符串。
        """
        return self._anchors.save_device_image_path(device_id, image_path)

    def sync_instrument_to_platform(
        self,
        device_id: str,
        window_title: str,
        image_path: str = "",
    ) -> None:
        """把已保存设备同步到 SpecLabOS，并上传该设备自己的图片。

        Args:
            device_id: 仪器设备 ID。
            window_title: 绑定的窗口标题。
            image_path: 可选的本地展示图片路径。
        """
        node_id = (self._settings.device_id or "").strip()
        if not node_id:
            raise RuntimeError("未配置执行端设备 ID，请先在系统设置中填写。")
        if self._anchors.get_profile(device_id) is None:
            raise RuntimeError("请先保存设备，再同步到平台。")
        self._platform.sync_device(
            {
                "device_id": device_id,
                "node_id": node_id,
                "name": device_id,
                "window_title": window_title,
                "published_by": (self._settings.speclabos_username or "").strip()
                or "smartaccess",
            }
        )
        stored_image = self._anchors.save_device_image_path(device_id, image_path)
        if stored_image:
            self._platform.upload_device_image(device_id, stored_image)

    def save_instrument(self, profile: AnchorsContract) -> AnchorsContract:
        """保存设备锚点配置。"""

        self._anchors.save_profile(profile)
        return profile

    def create_calibration(
        self,
        *,
        device_id: str,
        title_contains: str,
        anchors: list[dict[str, Any]],
        views: list[dict[str, Any]] | None = None,
        capture_width: int | None,
        capture_height: int | None,
        capture_origin_x: int | None = None,
        capture_origin_y: int | None = None,
        capture_mode: str = "window",
        capture_screen_origin_x: int | None = None,
        capture_screen_origin_y: int | None = None,
        capture_windows: list[dict[str, Any]] | None = None,
    ) -> AnchorsContract:
        """创建并保存设备校准配置。

        Args:
            device_id: 设备 ID。
            title_contains: 窗口标题包含文本。
            anchors: 锚点原始数据。
            capture_width: 校准截图宽度。
            capture_height: 校准截图高度。
            capture_origin_x: 兼容旧窗口模式的截图原点 X 偏移。
            capture_origin_y: 兼容旧窗口模式的截图原点 Y 偏移。
            capture_mode: 截图坐标模式。
            capture_screen_origin_x: 校准截图画布在屏幕上的左上角 X。
            capture_screen_origin_y: 校准截图画布在屏幕上的左上角 Y。
            capture_windows: 参与截图的窗口元数据。

        Returns:
            已保存的锚点配置。
        """

        return self._anchors.create_profile(
            profile_id=device_id,
            title_contains=title_contains,
            anchors=anchors,
            views=views,
            capture_width=capture_width,
            capture_height=capture_height,
            capture_origin_x=capture_origin_x,
            capture_origin_y=capture_origin_y,
            capture_mode=capture_mode,
            capture_screen_origin_x=capture_screen_origin_x,
            capture_screen_origin_y=capture_screen_origin_y,
            capture_windows=capture_windows,
        )

    def save_instrument_capture(
        self,
        device_id: str,
        data: bytes,
        *,
        view_id: str | None = None,
    ) -> Path:
        """保存设备校准截图。

        Args:
            device_id: 设备 ID。
            data: PNG 截图字节。

        Returns:
            保存后的截图路径。
        """

        return self._anchors.save_capture(device_id, data, view_id=view_id)

    def load_instrument_capture(
        self,
        device_id: str | None,
        *,
        view_id: str | None = None,
    ) -> bytes | None:
        """读取设备校准截图。

        Args:
            device_id: 设备 ID。

        Returns:
            PNG 截图字节；不存在时返回 None。
        """

        return self._anchors.load_capture(device_id, view_id=view_id)

    def delete_instrument_capture(
        self,
        device_id: str,
        *,
        view_id: str | None = None,
    ) -> None:
        """删除设备校准截图。

        Args:
            device_id: 设备 ID。
            view_id: 视图 ID；为空或 main 时删除主截图。
        """

        self._anchors.delete_capture(device_id, view_id=view_id)

    def preview_anchor_ocr(
        self,
        *,
        capture_data: bytes,
        anchor_payload: dict[str, Any],
    ) -> OcrReading:
        """对一张校准截图中的单个锚点执行一次 OCR 预览。"""

        anchor = AnchorDefinition.model_validate(anchor_payload)
        method = getattr(self._vision, "read_roi_text", None)
        if not callable(method):
            raise RuntimeError("当前视觉提供者不支持锚点 OCR 预览")
        return method(screenshot=capture_data, anchor=anchor, roi=None)

    def draft_instrument_from_prompt(
        self,
        prompt: str,
        context: dict[str, Any],
    ) -> AnchorsContract:
        """调用 AI 生成设备锚点草稿。

        Args:
            prompt: 用户描述。
            context: 生成上下文。

        Returns:
            锚点配置草稿。
        """

        if self._ai_generator is None:
            raise RuntimeError("AI 生成功能未配置")
        method = getattr(self._ai_generator, "draft_instrument_profile", None)
        if not callable(method):
            raise RuntimeError("当前 AI 生成器不支持设备接入")
        self._logger.info("AI 辅助接入: 生成锚点草稿中... prompt=%.100s", prompt)
        result = method(prompt, context)
        self._logger.info("AI 辅助接入: 锚点草稿生成完成 profile_id=%s, 锚点数=%d",
                          result.profile_id, len(result.anchors))
        return result

    def draft_workflow_from_prompt(
        self,
        prompt: str,
        context: dict[str, Any],
    ) -> WorkflowContract:
        """调用 AI 生成工作流草稿。

        Args:
            prompt: 用户描述。
            context: 生成上下文。

        Returns:
            工作流草稿。
        """

        return self._workflows.draft_from_prompt(prompt, context)

    def workflow_ai_reasoning(self) -> str:
        """返回最近一次工作流 AI 生成摘要。"""

        return self._workflows.last_reasoning()

    def workflow_ai_label(self) -> str:
        """返回工作流 AI 生成器标签。"""

        return self._workflows.generator_label()

    def ai_reasoning(self) -> str:
        """返回最近一次 AI 生成摘要。"""

        if self._ai_generator is None:
            return ""
        return str(getattr(self._ai_generator, "last_reasoning", "") or "")

    def ai_label(self) -> str:
        """返回 AI 生成器标签。"""

        if self._ai_generator is None:
            return "未配置"
        label = getattr(self._ai_generator, "generator_label", None)
        return str(label()) if callable(label) else type(self._ai_generator).__name__

    def delete_instrument(self, device_id: str) -> None:
        """删除设备锚点配置。"""

        self._anchors.delete_profile(device_id)

    # ---------------------------------------------------------------- 能力访谈
    def scan_instrument_capability(
        self,
        device_id: str | None,
        *,
        use_uia: bool = True,
    ) -> Any:
        """扫描一台已校准仪器，产出能力访谈上下文。

        Args:
            device_id: 设备 ID。
            use_uia: 是否尝试读取 UIA 控件树（可选增强，失败自动降级）。

        Returns:
            ``InterviewScan``。

        Raises:
            ValueError: 设备不存在。
        """

        import dataclasses

        from smartaccess.runtime.adapters.vision_stub import StubVisionProvider
        from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi
        from smartaccess.station.capability_interview import read_uia_controls, scan_instrument
        from smartaccess.station.window_match import match_window

        profile = self.get_instrument(device_id)
        if profile is None:
            raise ValueError(f"设备不存在: {device_id}")
        window = match_window(profile, self._automation.discover_windows())
        capture: bytes | None = None
        if window is not None:
            capture = (
                self._automation.capture_window(window.hwnd)
                if window.hwnd is not None
                else self._automation.screenshot("capability_interview")
            )
        signature = profile.window_signature

        ocr_is_stub = isinstance(self._vision, StubVisionProvider)

        def read_label(image: bytes, anchor: AnchorDefinition) -> OcrReading:
            roi = resolve_anchor_roi(
                anchor,
                signature,
                current_width=window.width if window is not None else None,
                current_height=window.height if window is not None else None,
                purpose="observe",
            )
            return self._vision.read_roi_text(screenshot=image, anchor=anchor, roi=roi)

        scan = scan_instrument(
            profile,
            capture=capture,
            window=window,
            # stub 会按 ROI 名返回占位文本（如 "OK"），不能当作真实观测喂给模型
            ocr=None if ocr_is_stub else read_label,
            uia=read_uia_controls if use_uia else None,
        )
        if ocr_is_stub:
            scan = dataclasses.replace(
                scan,
                warnings=tuple(scan.warnings)
                + ("OCR 未配置（stub provider）：跳过观测区文本，仅提供整窗截图与锚点裁剪",),
            )
        return scan

    def draft_capability(self, scan: Any, prompt: str) -> Any:
        """调用 AI 生成器把扫描结果变成能力描述草稿。

        Args:
            scan: ``scan_instrument_capability`` 的返回值。
            prompt: 工程师的补充说明。

        Returns:
            ``CapabilityDraft``。

        Raises:
            RuntimeError: AI 生成器未配置或不支持能力访谈。
        """

        from smartaccess.station.capability_interview import normalize_capability_draft

        if self._ai_generator is None:
            raise RuntimeError("AI 生成功能未配置")
        method = getattr(self._ai_generator, "draft_capability_profile", None)
        if not callable(method):
            raise RuntimeError("当前 AI 生成器不支持能力访谈")
        self._logger.info("AI 能力访谈: 生成草稿中... instrument=%s", scan.instrument_id)
        context: dict[str, Any] = {
            "device_id": scan.instrument_id,
            "scan": scan.to_prompt_payload(),
            "screenshot": (
                {"data": scan.window_image_base64, "mime_type": "image/png"}
                if scan.window_image_base64
                else None
            ),
        }
        raw = method(prompt, context)
        draft = normalize_capability_draft(raw, scan)
        self._logger.info(
            "AI 能力访谈: 草稿完成 instrument=%s, 动作=%d, 警告=%d",
            scan.instrument_id,
            len(draft.actions),
            len(draft.warnings),
        )
        return draft

    def save_capability_draft(
        self,
        draft: Any,
        decisions: dict[str, Any],
    ) -> InstrumentCapability:
        """按逐条确认结果生成并写入 ``draft`` 能力描述。

        Args:
            draft: ``draft_capability`` 的返回值。
            decisions: 以 ``anchor_id`` 为键的 ``ActionDecision`` 或等价字典。

        Returns:
            已写入、带 revision 的能力描述。

        Raises:
            ValueError: 仍有候选动作未处理。
            CapabilityError: 校验不通过。
        """

        from smartaccess.station.capability import capability_path, save_capability
        from smartaccess.station.capability_interview import apply_decisions

        profile = self.get_instrument(draft.instrument_id)
        if profile is None:
            raise ValueError(f"设备不存在: {draft.instrument_id}")
        capability = apply_decisions(draft, decisions, profile=profile)
        saved = save_capability(
            capability,
            capability_path(self.workspace_dir(), capability.instrument_id),
            anchors=profile,
        )
        self._reload_capabilities()
        return saved

    def activate_capability(self, device_id: str | None) -> InstrumentCapability:
        """把 ``draft`` 能力描述激活为 ``active``。

        「跑通 3 次回归才能激活」由调用方把关；这里只做状态流转。

        Args:
            device_id: 设备 ID。

        Returns:
            激活后的能力描述。
        """

        from smartaccess.station.capability import activate_capability as _activate
        from smartaccess.station.capability import capability_path

        profile = self.get_instrument(device_id)
        if profile is None:
            raise ValueError(f"设备不存在: {device_id}")
        activated = _activate(
            capability_path(self.workspace_dir(), profile.profile_id), anchors=profile
        )
        self._reload_capabilities()
        return activated

    def _reload_capabilities(self) -> None:
        """能力描述落盘后刷新共享存储。"""

        if self._capabilities is not None:
            self._capabilities.load_all()

    def list_workflows(self) -> list[WorkflowContract]:
        """列出工作流。"""

        return self._workflows.list_workflows()

    def get_workflow(self, workflow_id: str) -> WorkflowContract | None:
        """读取工作流。"""

        return self._workflows.get(workflow_id)

    def save_workflow(self, workflow: WorkflowContract) -> WorkflowContract:
        """保存工作流。"""

        return self._workflows.update(workflow)

    def delete_workflow(self, workflow_id: str) -> None:
        """删除工作流。"""

        self._workflows.delete_workflow(workflow_id)

    def standardize(self, workflow: WorkflowContract) -> StandardizationResult:
        """执行工作流标准化检查。"""

        return self._workflows.standardize_check(workflow)

    def list_templates(self) -> list[TemplateRecord]:
        """列出模板记录。"""

        return self._templates.list_all()

    def search_templates(
        self,
        query: str = "",
        status: str = "",
    ) -> list[TemplateRecord]:
        """搜索模板记录。

        Args:
            query: 关键字。
            status: 模板状态过滤。

        Returns:
            模板记录列表。
        """

        return self._templates.search_templates(query=query, status=status)

    def refresh_cloud_templates(self) -> TemplateStats:
        """刷新云端模板索引。"""

        return self._templates.refresh_cloud_index()

    def publish_template(self, workflow: WorkflowContract) -> TemplateRecord:
        """发布模板。"""

        return self._templates.publish(workflow)

    def delete_template_version(
        self,
        template_id: str,
        template_version: str,
        *,
        force: bool = False,
    ) -> TemplateRecord:
        """删除模板版本。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。
            force: 是否强制删除发布版本。

        Returns:
            已删除的模板记录。
        """

        return self._templates.delete_version(
            template_id,
            template_version,
            force=force,
        )

    def delete_template_version_cloud_first(
        self,
        template_id: str,
        template_version: str,
        *,
        force: bool = False,
    ) -> TemplateRecord:
        """先删云端再删本地模板版本。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。
            force: 是否强制删除发布版本。

        Returns:
            已删除的模板记录。
        """

        return self._templates.delete_version_cloud_first(
            template_id,
            template_version,
            force=force,
        )

    def update_template_version(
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
            anchor_profile: 新设备锚点配置 ID。

        Returns:
            更新后的模板记录。
        """

        return self._templates.update_version_metadata(
            template_id,
            template_version,
            anchor_profile=anchor_profile,
        )

    def rollback_template(
        self,
        template_id: str,
        template_version: str,
    ) -> TemplateRecord:
        """回滚到指定模板版本。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            回滚后的模板记录。
        """

        return self._templates.rollback(template_id, template_version)

    def fetch_template(
        self,
        template_id: str,
        template_version: str,
    ) -> WorkflowContract:
        """读取本地模板工作流。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。

        Returns:
            工作流契约。
        """

        return self._templates.fetch(template_id, template_version)

    def sync_platform_outbox(self):
        """同步平台 outbox。"""

        return self._platform_sync.sync()

    def import_legacy_workspace(
        self,
        legacy_workspace: str | Path = "workspace",
    ) -> MigrationReport:
        """导入旧工作区数据并刷新本地缓存。

        Args:
            legacy_workspace: 旧工作区目录。

        Returns:
            导入报告。
        """

        if self._migration is None:
            raise RuntimeError("旧工作区导入服务未配置")
        report = self._migration.import_legacy_workspace(legacy_workspace)
        self._anchors.load_all()
        self._workflows.load_all()
        self._templates.load_all()
        return report

    def set_confirm_handler(self, handler) -> None:
        """设置运行时人工确认回调。

        Args:
            handler: 人工确认回调；传入 None 时使用默认允许策略。
        """

        if self._orchestrator is not None:
            self._orchestrator.set_confirm_handler(handler)

    def start_run(
        self,
        workflow: WorkflowContract,
        *,
        background: bool = True,
        runtime_inputs: dict[str, str] | None = None,
        trigger_source: str = "local",
        context: RunContext | None = None,
    ) -> RunSession:
        """启动工作流运行。

        Args:
            workflow: 待运行工作流。
            background: 是否在后台线程运行。
            runtime_inputs: 运行前填写的输入步骤值。
            trigger_source: 发起来源，local 为本地界面，remote 为云端远程任务。
            context: 站端运行上下文（模式 / 实验 ID / grant / revisions）；缺省为 live。

        Returns:
            创建的运行会话。
        """

        if self._orchestrator is None:
            raise RuntimeError("运行编排器未配置")
        self._logger.info("启动工作流运行: workflow_id=%s, 步骤数=%d, 后台=%s",
                          workflow.metadata.workflow_id, len(workflow.steps), background)
        runtime_workflow = resolve_runtime_input_placeholders(
            workflow,
            runtime_inputs,
        )
        profile = self.get_instrument(runtime_workflow.metadata.anchor_profile)
        session = self._run_sessions.create_session(
            runtime_workflow.metadata.workflow_id,
            steps=[
                RunStep(step_id=step.id, action=step.action)
                for step in runtime_workflow.steps
            ],
            device_id=runtime_workflow.metadata.anchor_profile,
            author=runtime_workflow.metadata.author,
            workflow_name=runtime_workflow.metadata.workflow_id,
            template_id=runtime_workflow.metadata.template_id,
            template_version=runtime_workflow.metadata.template_version,
            trigger_source=trigger_source,
            context=context,
        )

        def _run() -> None:
            """后台执行工作流。"""

            # 启动前固定等待 1 秒，避免目标窗口弹出时与用户当前鼠标键盘操作冲突造成误触
            time.sleep(1.0)
            self._orchestrator.run(
                workflow=runtime_workflow,
                profile=profile,
                session=session,
            )

        if background:
            thread = threading.Thread(
                target=_run,
                name=f"smartaccess-run-{session.session_id}",
                daemon=True,
            )
            thread.start()
        else:
            _run()
        return session

    def request_run_stop(
        self,
        session_id: str,
        *,
        reason: str = "stopped by user",
    ) -> bool:
        """请求停止运行会话。

        Args:
            session_id: 运行会话 ID。
            reason: 停止原因。

        Returns:
            是否成功发出停止请求。
        """

        return self._run_sessions.request_stop(session_id, reason=reason)

    def list_sessions(self) -> list[RunSession]:
        """列出全部运行会话。"""

        return self._run_sessions.list_sessions()

    def recent_sessions(self, limit: int = 10) -> list[RunSession]:
        """返回最近运行会话。

        Args:
            limit: 最大返回数量。

        Returns:
            最近运行会话列表。
        """

        return self._run_sessions.recent(limit)

    def get_session(self, session_id: str) -> RunSession | None:
        """读取运行会话。"""

        return self._run_sessions.get_session(session_id)

    def get_trace(self, session_id: str):
        """读取运行轨迹。"""

        return self._run_sessions.get_trace(session_id)

    def read_trace_records(self, session_id: str) -> list[RunTraceRecord]:
        """读取运行轨迹契约记录；内存中没有时回退到磁盘上的 run_trace.jsonl。

        Args:
            session_id: 运行会话 ID。

        Returns:
            轨迹记录列表；会话不存在且无文件时为空。
        """

        records = self._run_sessions.get_trace(session_id)
        if records:
            return list(records)
        return [
            RunTraceRecord.model_validate_json(line)
            for line in self._artifacts.read_jsonl(session_id, "run_trace.jsonl")
        ]

    def providers(self) -> dict[str, Any]:
        """返回底层 provider 对象，供后续服务装配过渡使用。"""

        return {
            "automation": self._automation,
            "vision": self._vision,
            "platform": self._platform,
            "artifacts": self._artifacts,
            "event_bus": self._event_bus,
            "anchors": self._anchors,
            "workflows": self._workflows,
            "templates": self._templates,
            "workspace": self._workspace,
            "run_sessions": self._run_sessions,
            "incidents": self._incidents,
            "platform_sync": self._platform_sync,
            "orchestrator": self._orchestrator,
            "migration": self._migration,
            "ai_generator": self._ai_generator,
        }

    # ------------------------------------------------------------------ MCP
    # SmartAccess 是唯一的 MCP Server；句柄由门面持有，桌面「AI 接管」面板只读状态、
    # 通过这里启停。mcp/uvicorn 是可选依赖，只在真正需要启动时才导入。
    def attach_mcp_server(self, handle: Any | None) -> None:
        """接管由外部（如启动脚本）已启动的 MCP 句柄。

        Args:
            handle: ``McpServerHandle``；传入 None 等价于丢弃当前句柄而不停止服务。
        """

        self._mcp = handle

    def mcp_status(self) -> McpStatus:
        """返回 Unified MCP 的当前状态。"""

        from smartaccess.station.mcp_server import TOKEN_FILE, is_loopback

        settings = self._settings
        base = McpStatus(
            state="stopped",
            host=settings.mcp_host,
            port=settings.mcp_port,
        )
        token_path: Path | None = None
        if settings.mcp_token:
            base = replace(base, token_source=self._mcp_token_source())
        else:
            candidate = self.workspace_dir() / TOKEN_FILE
            token_path = candidate if candidate.exists() else None
            base = replace(base, token_source="file" if token_path else "none", token_path=token_path)
        handle = self._mcp
        if handle is None:
            reason = "未启用" if not settings.mcp_enabled else "未启动"
            if settings.mcp_enabled and not is_loopback(settings.mcp_host):
                reason = "已启用，但 host 不是 loopback 地址，服务拒绝启动"
            return replace(base, reason=reason)
        if not handle.alive:
            return replace(
                base,
                state="error",
                port=handle.config.port,
                reason=f"服务未启动或已退出（端口 {handle.config.port} 可能被占用）",
            )
        return replace(
            base,
            state="running",
            port=handle.port,
            url=handle.url,
            reason="AI Agent 可通过该地址接入",
        )

    def start_mcp_server(self) -> McpStatus:
        """按当前配置启动 MCP；未启用或前置检查失败时返回对应状态，不抛异常。"""

        if not self._settings.mcp_enabled:
            return self.mcp_status()
        from smartaccess.station.mcp_server import mcp_preflight, start_mcp_server

        reason = mcp_preflight(self._settings)
        if reason == "dependency_missing":
            self._logger.warning("Unified MCP 未启动：未安装 mcp/uvicorn（pip install smartaccess[mcp]）")
            return replace(
                self.mcp_status(),
                state="error",
                reason="未安装 mcp/uvicorn（pip install smartaccess[mcp]）",
            )
        if reason == "non_loopback":
            self._logger.warning(
                "Unified MCP 未启动：host=%s 不是 loopback 地址", self._settings.mcp_host
            )
            return replace(
                self.mcp_status(),
                state="error",
                reason="Unified MCP 只允许绑定本机 loopback 地址",
            )
        if reason == "disabled":
            return self.mcp_status()
        self._stop_mcp_handle()
        handle = start_mcp_server(self._settings, self, call_log=self._mcp_call_log_or_create())
        self._mcp = handle
        status = self.mcp_status()
        if handle is None:
            self._logger.error("Unified MCP 启动失败，未拿到服务句柄")
            return replace(status, state="error", reason="MCP 服务启动失败")
        if status.state == "running":
            self._logger.info("Unified MCP 已由门面接管: %s", status.url)
        else:
            self._logger.warning("Unified MCP 启动失败：%s", status.reason)
        return status

    def stop_mcp_server(self) -> McpStatus:
        """停止运行中的 MCP 服务并返回状态。"""

        self._stop_mcp_handle()
        return self.mcp_status()

    def restart_mcp_server(self) -> McpStatus:
        """重启 MCP 服务；未启用时等价于停止。"""

        if not self._settings.mcp_enabled:
            self._stop_mcp_handle()
        return self.start_mcp_server()

    def apply_mcp_settings(
        self,
        *,
        enabled: bool,
        host: str,
        port: int,
        token: str | None,
        persist: bool = True,
    ) -> McpStatus:
        """校验、（可选）持久化并立即应用 MCP 配置。

        保存即生效：默认先写工作区用户配置（``persist=False`` 时跳过，供「恢复 .env 默认」使用），
        再改当前进程配置并按需启停服务——值没有变化且服务已处于目标状态时不重启
        （避免「保存配置」无故让 ScienceDiscovery 断连），「已启用但未运行」时视为重试；
        最后回读 ``AppSettings.from_env()``，若进程环境变量覆盖了本次设置，
        在 ``warning`` 里说明「重启后会恢复为环境变量的值」。

        Args:
            enabled: 是否启用。
            host: 绑定地址，必须是 loopback。
            port: 端口。
            token: 访问 token；为空表示使用工作区自动生成的 token。
            persist: 是否把本次设置写入工作区用户配置。

        Returns:
            应用后的状态；参数非法时返回 ``error`` 且不改动任何配置。
        """

        from smartaccess.station.mcp_server import is_loopback

        host = (host or "").strip()
        port = int(port)
        if not is_loopback(host):
            return McpStatus(
                state="error",
                host=host or self._settings.mcp_host,
                port=port,
                reason="Unified MCP 只允许绑定本机 loopback 地址（127.0.0.1 / localhost / ::1）",
            )
        if not 0 <= port <= 65535:
            return McpStatus(
                state="error",
                host=host,
                port=port,
                reason="端口必须在 0–65535 之间",
            )
        token = (token or "").strip() or None
        if persist:
            try:
                overrides = AppSettings.load_user_overrides(self.workspace_dir())
                overrides.update(
                    {
                        "SMARTACCESS_MCP_ENABLED": "true" if enabled else "false",
                        "SMARTACCESS_MCP_HOST": host,
                        "SMARTACCESS_MCP_PORT": str(port),
                        "SMARTACCESS_MCP_TOKEN": token or "",
                    }
                )
                AppSettings.save_user_overrides(self.workspace_dir(), overrides)
            except OSError as exc:
                return McpStatus(state="error", host=host, port=port, reason=f"配置写入失败：{exc}")
        changed = (
            enabled != self._settings.mcp_enabled
            or host != self._settings.mcp_host
            or port != self._settings.mcp_port
            or token != self._settings.mcp_token
        )
        self._settings.mcp_enabled = enabled
        self._settings.mcp_host = host
        self._settings.mcp_port = port
        self._settings.mcp_token = token
        running = self._mcp is not None and self._mcp.alive
        if changed or enabled != running:
            # 值有变化，或「已启用但未在跑」（上次启动失败，点应用即重试）才动服务；
            # start 内部会先停掉旧句柄；未启用时 start 不会启动任何服务，需显式停
            if enabled:
                status = self.start_mcp_server()
            else:
                self._stop_mcp_handle()
                status = self.mcp_status()
        else:
            status = self.mcp_status()
        overridden = self._mcp_env_overrides(enabled, host, port, token)
        if overridden:
            return replace(
                status,
                warning=(
                    "进程环境变量优先于界面设置："
                    + "、".join(overridden)
                    + "；本次已立即生效，但重启软件后将恢复为环境变量的值"
                ),
            )
        return status

    def regenerate_mcp_token(self) -> McpStatus:
        """轮换 token 并重启服务，使其立即使用新凭据。

        Returns:
            应用后的状态；token 由进程环境变量提供时拒绝并说明原因，界面配置的 token
            则让位给新生成的文件 token。
        """

        from smartaccess.station.mcp_server import TOKEN_FILE

        if self._mcp_token_source() == "env":
            return replace(
                self.mcp_status(),
                warning=(
                    "token 由环境变量 SMARTACCESS_MCP_TOKEN 提供，无法在界面轮换；"
                    "请修改 .env 或系统环境后重启软件"
                ),
            )
        import os

        path = self.workspace_dir() / TOKEN_FILE
        token = secrets.token_urlsafe(32)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(token + "\n", encoding="utf-8")
            os.chmod(path, 0o600)
            overrides = AppSettings.load_user_overrides(self.workspace_dir())
            overrides["SMARTACCESS_MCP_TOKEN"] = ""
            AppSettings.save_user_overrides(self.workspace_dir(), overrides)
        except OSError as exc:
            return replace(self.mcp_status(), reason=f"token 写入失败：{exc}")
        # 界面显式配置的 token 让位给文件 token，重启后服务即使用新凭据
        self._settings.mcp_token = None
        status = self.start_mcp_server()
        return replace(status, reason=f"token 已轮换，旧凭据立即失效。{status.reason}")

    @staticmethod
    def _mcp_token_source() -> str:
        """显式 token 的来源：进程环境变量 ``env``，否则为界面 / 用户配置 ``config``。"""

        import os

        return "env" if os.getenv("SMARTACCESS_MCP_TOKEN") else "config"

    def mcp_recent_calls(self, limit: int = 10) -> list[McpCallRecord]:
        """返回最近的工具调用元数据（newest 在前）。"""

        if self._mcp_call_log is None:
            return []
        return self._mcp_call_log.recent(limit)

    def _mcp_call_log_or_create(self) -> McpCallLog:
        from smartaccess.station.mcp_call_log import McpCallLog

        if self._mcp_call_log is None:
            self._mcp_call_log = McpCallLog(self.workspace_dir())
        return self._mcp_call_log

    def _stop_mcp_handle(self) -> None:
        handle = self._mcp
        self._mcp = None
        if handle is None:
            return
        try:
            handle.stop()
        except Exception:  # noqa: BLE001 - 停止失败不能阻断重启
            self._logger.exception("停止 MCP 服务失败")

    def _mcp_env_overrides(
        self, enabled: bool, host: str, port: int, token: str | None
    ) -> list[str]:
        """找出会覆盖界面设置的进程环境变量名。"""

        effective = AppSettings.from_env(workspace_dir=self.workspace_dir())
        names: list[str] = []
        if effective.mcp_enabled != enabled:
            names.append("SMARTACCESS_MCP_ENABLED")
        if effective.mcp_host != host:
            names.append("SMARTACCESS_MCP_HOST")
        if effective.mcp_port != port:
            names.append("SMARTACCESS_MCP_PORT")
        if (effective.mcp_token or None) != token:
            names.append("SMARTACCESS_MCP_TOKEN")
        return names

    # ------------------------------------------------------------ 运行审计
    def start_shadow_dry_run(
        self,
        workflow: WorkflowContract,
        *,
        runtime_inputs: dict[str, str] | None = None,
    ) -> RunSession:
        """发起一次空跑：复用编排器的非 live 路径，不产生真实输入。

        ``RunContext(mode="shadow_dry_run")`` 让编排器对非 wait/ocr 步骤跳过执行器与
        人工确认栅栏，只做动作前校验与动作后观测；trace 记 ``mode`` 与 ``provider_mode``。

        Args:
            workflow: 待空跑的工作流。
            runtime_inputs: 运行前填写的输入步骤值。

        Returns:
            创建的运行会话。
        """

        return self.start_run(
            workflow,
            background=True,
            runtime_inputs=runtime_inputs,
            trigger_source="local",
            context=RunContext(mode="shadow_dry_run"),
        )

    def failure_attributions(self, session_id: str) -> list[dict[str, Any]]:
        """返回会话中失败步骤的完整归因结论（来自 trace 持久化字段，不重新推断）。

        Args:
            session_id: 运行会话 ID。

        Returns:
            每条失败记录一个字典：step_id / status / error / failure_class /
            confidence / reason / evidence。旧 trace 缺少扩展字段时相应值为 None。
        """

        items: list[dict[str, Any]] = []
        for record in self.read_trace_records(session_id):
            if record.status not in ("failed", "timeout"):
                continue
            items.append(
                {
                    "step_id": record.step_id,
                    "status": record.status,
                    "error": (
                        record.error.model_dump(exclude_none=True) if record.error else None
                    ),
                    "failure_class": record.failure_class,
                    "confidence": record.failure_confidence,
                    "reason": record.failure_reason,
                    "evidence": dict(record.failure_evidence or {}),
                    "trace_legacy": record.failure_reason is None,
                }
            )
        return items

    def run_context_summary(self, session_id: str) -> dict[str, Any] | None:
        """返回一次运行的上下文摘要（模式、触发来源、grant、实验与 revisions）。

        Args:
            session_id: 运行会话 ID。

        Returns:
            摘要字典；会话不存在且无 trace 时为 None。
        """

        session = self.get_session(session_id)
        records = self.read_trace_records(session_id)
        if session is None and not records:
            return None
        context = session.context if session is not None else None
        record = records[0] if records else None
        revisions = next((item.revisions for item in records if item.revisions is not None), None)
        return {
            "session_id": session_id,
            "workflow_id": (
                session.workflow_id if session is not None else (record.workflow_id if record else None)
            ),
            "mode": (context.mode if context is not None else None) or (record.mode if record else None),
            "trigger_source": session.trigger_source if session is not None else None,
            "experiment_id": (
                context.experiment_id if context is not None else None
            )
            or (record.experiment_id if record else None),
            "grant_id": (
                context.grant_id if context is not None else None
            )
            or (record.grant_id if record else None),
            "revisions": revisions.model_dump(exclude_none=True) if revisions is not None else {},
            "provider_modes": sorted(
                {item.provider_mode for item in records if item.provider_mode}
            ),
            "trace_records": len(records),
        }

    def export_evidence_bundle(self, session_id: str) -> dict[str, Any]:
        """把一次运行打成内容寻址证据包。

        Args:
            session_id: 运行会话 ID。

        Returns:
            含 ``path`` / ``bundle_hash`` / ``file_count`` / ``total_bytes`` 的字典。

        Raises:
            ValueError: 会话没有任何 trace。
        """

        from smartaccess.station.evidence import export_session_bundle

        session = self.get_session(session_id)
        bundle = export_session_bundle(
            self.workspace_dir(),
            session_id,
            self.read_trace_records(session_id),
            mode=session.context.mode if session is not None else None,
        )
        return {
            "session_id": session_id,
            "path": str(bundle.path),
            "bundle_hash": bundle.bundle_hash,
            "file_count": bundle.file_count,
            "total_bytes": bundle.total_bytes,
        }
