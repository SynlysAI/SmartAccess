"""应用层与外部适配器之间的端口协议。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from smartaccess.shared.contracts.anchors import AnchorDefinition, PixelRegion
from smartaccess.shared.contracts.workflow import WorkflowContract


@dataclass(slots=True)
class GenerationResult:
    """实验计划生成结果。"""

    instructions: list[str]


@dataclass(slots=True)
class ProcessExecutionState:
    """下游过程主机的执行状态。"""

    status: str
    detail: str
    current_command: str


@dataclass(slots=True)
class WindowInfo:
    """发现到的目标软件窗口。"""

    title: str
    width: int = 0
    height: int = 0
    matched: bool = True
    hwnd: int | None = None


@dataclass(slots=True)
class OcrReading:
    """一次 OCR 或视觉读取结果。"""

    roi: str
    text: str
    confidence: float
    source_path: str | None = None
    detail: str = ""


@dataclass(slots=True)
class VisualCheckResult:
    """一次锚点执行前视觉校验结果。"""

    passed: bool
    image_score: float | None = None
    reference_text: str | None = None
    current_text: str | None = None
    detail: str = ""


@dataclass(slots=True)
class ActionOutcome:
    """自动化动作执行结果。"""

    ok: bool
    detail: str = ""
    screenshot_path: str | None = None


@dataclass(slots=True)
class Screenshot:
    """PNG 截图字节及尺寸。"""

    data: bytes
    width: int = 0
    height: int = 0


@dataclass(slots=True)
class CaptureOutcome:
    """一次窗口截图的结构化结果。

    Attributes:
        png: PNG 字节；失败或模拟模式为 None。
        metadata: 截图画布元数据（原点、窗口位置、尺寸）。
        error: 失败原因；成功时为空字符串。
        stub: 是否为模拟提供者返回的占位结果。
    """

    png: bytes | None = None
    metadata: dict[str, int] = field(default_factory=dict)
    error: str = ""
    stub: bool = False


class InstructionGenerator(Protocol):
    """把实验计划转换成本地执行指令。"""

    def generate(self, experiment_plan: str) -> GenerationResult:
        """生成执行指令。

        Args:
            experiment_plan: 实验计划文本。

        Returns:
            指令生成结果。
        """


class ProcessExecutorClient(Protocol):
    """驱动下游过程主机的客户端协议。"""

    def execute_process(self) -> Any:
        """执行下游过程。"""

    def read_execution_state(self) -> ProcessExecutionState:
        """读取下游过程状态。"""


class AutomationProvider(Protocol):
    """目标软件 UI 自动化提供者协议。"""

    # 是否为桩实现（不截图、不执行真实窗口操作），界面据此给出提示。
    is_stub: bool

    def window_present(self, title_contains: str | None) -> bool:
        """判断目标窗口是否存在。"""

    def discover_windows(self) -> list[WindowInfo]:
        """扫描可接入窗口。"""

    def locate_anchor(self, anchor_id: str) -> bool:
        """判断锚点是否可定位。"""

    def configure_profile(self, profile: Any | None) -> None:
        """配置当前锚点配置。"""

    def run_action(
        self,
        action: str,
        target: str | None,
        value: Any | None,
    ) -> ActionOutcome:
        """执行一个 UI 动作。"""

    def screenshot(self, label: str) -> bytes:
        """截取当前窗口或桌面图像。"""

    def capture_window(self, hwnd: int) -> bytes | None:
        """按窗口句柄截图。"""

    def capture_windows(self, hwnds: list[int]) -> bytes | None:
        """按多个窗口的屏幕联合区域截图。"""

    def capture_window_detailed(self, hwnd: int) -> CaptureOutcome:
        """按窗口句柄截图并返回结构化结果。"""

    def capture_windows_detailed(self, hwnds: list[int]) -> CaptureOutcome:
        """按多个窗口的屏幕联合区域截图并返回结构化结果。"""


class VisionProvider(Protocol):
    """截图视觉识别提供者协议。"""

    def read_text(self, roi: str) -> OcrReading:
        """读取指定 ROI 文本。"""

    def read_roi_text(
        self,
        *,
        screenshot: bytes | None,
        anchor: AnchorDefinition,
        roi: PixelRegion | None = None,
    ) -> OcrReading:
        """读取指定锚点 ROI 文本。"""

    def detect_presence(self, roi: str) -> bool:
        """检测指定 ROI 是否存在目标。"""

    def match_template(self, roi: str) -> OcrReading:
        """执行模板匹配。"""

    def sample_color(self, roi: str) -> OcrReading:
        """采样指定 ROI 颜色。"""

    def validate_anchor(
        self,
        *,
        screenshot: bytes | None,
        anchor: AnchorDefinition,
        profile_id: str,
        view_id: str,
    ) -> VisualCheckResult:
        """校验当前锚点区域是否与校准参考截图一致。"""


class PlatformClient(Protocol):
    """SpecLabOS 平台客户端协议。"""

    def health(self) -> bool:
        """检查平台是否可用。"""

    def fetch_task(self) -> dict[str, Any] | None:
        """拉取待执行任务。"""

    def fetch_template(
        self,
        template_id: str,
        template_version: str,
        source_device_id: str | None = None,
    ) -> dict[str, Any]:
        """拉取指定模板版本。"""

    def list_templates(
        self,
        *,
        device_id: str | None = None,
        source_device_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """列出云端模板。"""

    def publish_template(self, payload: dict[str, Any]) -> dict[str, Any]:
        """发布模板。"""

    def delete_template(
        self,
        template_id: str,
        template_version: str,
        source_device_id: str | None = None,
    ) -> bool:
        """删除模板版本。"""

    def upload_status(self, payload: dict[str, Any]) -> bool:
        """上传运行状态。"""

    def upload_logs(self, payload: dict[str, Any]) -> bool:
        """上传运行日志。"""

    def upload_run_event(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """上传 SmartAccess 运行事件。

        Args:
            run_id: SpecLabOS 运行 ID。
            payload: 事件载荷。

        Returns:
            平台响应。
        """

    def upload_results(self, payload: dict[str, Any]) -> bool:
        """上传运行结果。"""

    def report_heartbeat(self, payload: dict[str, Any]) -> bool:
        """上报执行端心跳,通知平台本节点在线。"""

    def register_node(self, payload: dict[str, Any]) -> dict[str, Any]:
        """注册并校验执行端节点身份。"""

    def upload_device_image(
        self,
        source_device_id: str,
        image_path: str,
    ) -> dict[str, Any]:
        """上传设备图片。

        Args:
            source_device_id: 仪器设备 ID。
            image_path: 本地设备图片路径。

        Returns:
            平台响应。
        """

    def upload_view_image(
        self,
        device_id: str,
        view_id: str,
        data: bytes,
        *,
        filename: str = "capture.png",
        anchors_revision: str = "",
    ) -> dict[str, Any]:
        """上传设备某个视图的校准截图。

        截图与锚点区域共用同一参考系，平台画布据此叠加显示锚点位置。

        Args:
            device_id: 仪器设备 ID。
            view_id: 视图 ID。
            data: PNG 截图字节。
            filename: 上传文件名。
            anchors_revision: 截图对应的锚点配置版本号。

        Returns:
            平台响应。
        """

    def sync_device(self, payload: dict[str, Any]) -> dict[str, Any]:
        """把仪器档案同步到 SpecLabOS。

        Args:
            payload: 包含 device_id、node_id、name、window_title，以及可选的 anchors_revision 与 anchors（锚点配置全量）。

        Returns:
            平台响应。
        """

    def list_devices(self) -> list[dict[str, Any]]:
        """列出平台上已接入的全部仪器档案。

        Returns:
            设备档案字典列表；平台上没有设备时为空列表。
        """


class ArtifactStore(Protocol):
    """运行产物存储协议。"""

    def save_screenshot(self, session_id: str, name: str, data: bytes) -> str:
        """保存截图。"""

    def save_text(self, session_id: str, name: str, text: str) -> str:
        """保存文本。"""

    def append_jsonl(self, session_id: str, name: str, line: str) -> str:
        """追加 JSONL 行。"""


class WorkflowDraftGenerator(Protocol):
    """自然语言工作流草稿生成器协议。"""

    def draft_from_prompt(self, prompt: str, context: dict[str, Any]) -> Any:
        """生成工作流草稿。"""


class InstrumentProfileDraftGenerator(Protocol):
    """仪器锚点配置草稿生成器协议。"""

    def draft_from_prompt(self, prompt: str, context: dict[str, Any]) -> Any:
        """生成仪器锚点配置草稿。"""


class TemplateVersionMissing(Exception):
    """请求的模板版本不存在。"""

    def __init__(self, template_id: str, template_version: str) -> None:
        """初始化异常。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。
        """

        self.template_id = template_id
        self.template_version = template_version
        super().__init__(f"模板版本不存在: {template_id}@{template_version}")


class TemplateVersionExists(Exception):
    """云端已有同身份的模板版本，且不是本站发布的，不能用发布覆盖。"""

    def __init__(self, template_id: str, template_version: str) -> None:
        """初始化异常。

        Args:
            template_id: 模板 ID。
            template_version: 模板版本。
        """

        self.template_id = template_id
        self.template_version = template_version
        super().__init__(f"模板版本在云端已存在: {template_id}@{template_version}")


class PlatformOffline(Exception):
    """平台不可达异常。"""

    def __init__(self, detail: str = "platform offline") -> None:
        """初始化异常。

        Args:
            detail: 异常详情。
        """

        self.detail = detail
        super().__init__(detail)


class PlatformUnauthorized(Exception):
    """平台以 401 拒绝认证：登录 token 过期或无效，或请求没有带认证信息。

    与 PlatformOffline 分开：401 说明平台是通的，只是凭据不被接受，需要（重新）登录。
    """

    def __init__(
        self,
        detail: str = "platform unauthorized",
        *,
        authenticated: bool = True,
        newly_detected: bool = True,
    ) -> None:
        """初始化异常。

        Args:
            detail: 异常详情（平台返回的原始信息）。
            authenticated: 请求是否带了认证信息；False 表示压根没带令牌。
            newly_detected: 这次 401 是否是本进程首次发现平台拒绝认证。
        """

        self.detail = detail
        self.authenticated = authenticated
        self.newly_detected = newly_detected
        super().__init__(detail)


@dataclass(slots=True)
class WorkflowListEntry:
    """工作流列表 UI 投影。"""

    workflow: WorkflowContract
    source_kind: str
    storage_ref: str
    display_label: str


@dataclass(slots=True)
class InstrumentReferenceInfo:
    """删除仪器前的引用检查结果。"""

    device_id: str
    draft_count: int = 0
    local_template_count: int = 0
    active_session_count: int = 0
    referencing_workflow_ids: list[str] | None = None
    referencing_template_ids: list[str] | None = None
