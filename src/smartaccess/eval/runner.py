"""eval case 运行器。

把 ``ai/harness/evals/cases/*.yaml`` 从文档场景变成可重复执行的检查：

1. 解析 ``inputs.anchors`` / ``inputs.workflow`` 并加载契约；
2. 若两者都存在，做标准化校验；
3. 若提供 ``inputs.ocr_script``，用脚本化 OCR 真跑一遍工作流，收集 trace；
4. 逐条评估 ``pass_criteria``，输出 ``EvalResult``。

设计类场景（01-05）只做结构检查；能力类场景（06-07）带 ``ocr_script``，
会真实走一遍编排器，但 OCR 结果由脚本给定，不依赖真机。

另提供两个离线底座供 Edge Evaluation 使用（M3-5 / M3-8）：

- ``run_workflow_offline``：``shadow_dry_run`` + 脚本化 OCR，评测工作流提案；
- ``run_workflow_replay``：``shadow_replay`` + 录制截图 + 真实 ``VisionProvider``，评测锚点提案——
  候选改的是观测区，只有真的按区域裁剪并 OCR 才能看出差别。

两者都不产生真实输入：自动化 provider 强制为 stub / replay，非 ``live`` 模式跳过执行器。
"""

from __future__ import annotations

import io
import tempfile
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from smartaccess.shared.contracts import (
    AnchorsContract,
    EvalCaseContract,
    RunTraceRecord,
    WorkflowContract,
    load_yaml_contract,
    validate_workflow_against_anchors,
)

from .criteria import CRITERIA, EvalContext

REPO_ROOT = Path(__file__).resolve().parents[3]
CASES_DIR = REPO_ROOT / "ai/harness/evals/cases"

__all__ = [
    "CASES_DIR",
    "REPO_ROOT",
    "CriterionResult",
    "EvalResult",
    "OfflineRun",
    "ReplayAutomationProvider",
    "ReplayFrames",
    "ReplayVision",
    "replay_frames_from_directory",
    "run_workflow_offline",
    "run_workflow_replay",
]


@dataclass(frozen=True, slots=True)
class CriterionResult:
    """单条通过标准的结果。"""

    name: str
    passed: bool
    detail: str


@dataclass(frozen=True, slots=True)
class EvalResult:
    """一个 eval case 的完整结果。"""

    scenario_id: str
    title: str
    passed: bool
    checks: tuple[CriterionResult, ...]
    metrics: dict[str, Any] = field(default_factory=dict)
    duration_seconds: float = 0.0
    error: str | None = None

    @property
    def failed_checks(self) -> tuple[str, ...]:
        """未通过的通过标准名称。"""

        return tuple(check.name for check in self.checks if not check.passed)

    def to_dict(self) -> dict[str, Any]:
        """转成可 JSON 序列化的字典。"""

        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "passed": self.passed,
            "checks": [
                {"name": c.name, "passed": c.passed, "detail": c.detail}
                for c in self.checks
            ],
            "metrics": dict(self.metrics),
            "duration_seconds": self.duration_seconds,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class OfflineRun:
    """一次离线工作流运行的事实：会话、trace、事件名序列。"""

    session: Any
    trace: list[RunTraceRecord]
    events: tuple[str, ...]
    duration_seconds: float = 0.0

    @property
    def run_status(self) -> str:
        """会话终态（``completed`` / ``failed`` / …）。"""

        return str(getattr(self.session.status, "value", self.session.status))


@dataclass(frozen=True, slots=True)
class ReplayFrames:
    """按步骤索引的录制截图：精确命中优先，否则取工作流顺序上最近的一帧。"""

    frames: Mapping[str, bytes]
    order: tuple[str, ...]

    def frame_for(self, step_id: str) -> bytes | None:
        """某一步应使用的截图字节；一帧都没有返回 ``None``。"""

        if step_id in self.frames:
            return self.frames[step_id]
        if step_id in self.order:
            index = self.order.index(step_id)
            for candidate in reversed(self.order[:index]):
                if candidate in self.frames:
                    return self.frames[candidate]
        for candidate in reversed(self.order):
            if candidate in self.frames:
                return self.frames[candidate]
        return None

    def size(self) -> tuple[int, int]:
        """帧尺寸（窗口签名口径）；无法解码时退回 stub 窗口尺寸。"""

        for data in self.frames.values():
            size = _png_size(data)
            if size is not None:
                return size
        return (1280, 860)


class ReplayVision:
    """把录制截图喂给真实 ``VisionProvider``，但不改写它的截图缓存。

    ``read_roi_text`` 只用传入的 ``screenshot`` 字节；``configure_screenshot`` 若落到共享的
    provider 实例上，会污染同进程里正在进行的真实运行。
    """

    def __init__(self, vision: Any) -> None:
        self._vision = vision

    def configure_screenshot(self, data: bytes | None) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._vision, name)


def replay_frames_from_directory(
    directory: Path,
    frames: Mapping[str, str],
    order: Iterable[str],
) -> ReplayFrames:
    """从用例目录加载 ``seed.frames`` 指向的截图；丢失的帧跳过。"""

    root = Path(directory)
    loaded: dict[str, bytes] = {}
    for step_id, relative in frames.items():
        path = root / relative
        if path.is_file():
            loaded[step_id] = path.read_bytes()
    return ReplayFrames(frames=loaded, order=tuple(order))


class ReplayAutomationProvider:
    """影子重放的自动化提供者：只回答「窗口在哪」和「这一步的截图是什么」。

    任何动作方法都不会被编排器调用（非 ``live`` 模式跳过执行器）；万一被调用，记进 ``actions``
    让测试能断言出来。
    """

    def __init__(self, frames: ReplayFrames, *, window_title: str) -> None:
        self._frames = frames
        self._window_title = window_title
        self._profile: Any = None
        self.actions: list[tuple[str, str | None, Any]] = []

    def configure_profile(self, profile: Any | None) -> None:
        self._profile = profile

    def configure_view(self, view: Any | None) -> None:
        return None

    def window_present(self, title_contains: str | None) -> bool:
        return True

    def discover_windows(self) -> list[Any]:
        from smartaccess.runtime.application.ports import WindowInfo

        width, height = self._frames.size()
        return [WindowInfo(title=self._window_title, width=width, height=height, matched=True)]

    def locate_anchor(self, anchor_id: str) -> bool:
        return True

    def screenshot(self, label: str) -> bytes:
        return self._frames.frame_for(label) or b""

    def capture_window(self, hwnd: int) -> bytes | None:
        return self._frames.frame_for("") or b""

    def capture_windows(self, hwnds: list[int]) -> bytes | None:
        return self.capture_window(hwnds[0] if hwnds else 0)

    def run_action(self, action: Any, anchor_id: str | None, value: Any) -> Any:
        from smartaccess.runtime.application.ports import ActionOutcome

        self.actions.append((str(action), anchor_id, value))
        return ActionOutcome(ok=False, detail="replay never executes actions")


def _stub_station(workspace: Path, anchors: AnchorsContract | None) -> Any:
    """临时 stub 站点：显式 stub 自动化 + stub OCR，避免初始化外部依赖或触碰桌面。"""

    from smartaccess.bootstrap import build_runtime_facade
    from smartaccess.shared.config.settings import AppSettings

    facade = build_runtime_facade(
        AppSettings(
            workspace_dir=Path(workspace),
            ocr_mode="stub",
            automation_provider="stub",
        )
    )
    if anchors is not None:
        facade.save_instrument(anchors)
        automation = facade.providers().get("automation")
        title = anchors.window_signature.title_contains
        if automation is not None and hasattr(automation, "_window_title") and title:
            automation._window_title = title
    return facade


def _png_size(data: bytes) -> tuple[int, int] | None:
    """解码 PNG 取尺寸；非图片字节（stub 截图）返回 ``None``。"""

    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            return image.size
    except Exception:  # noqa: BLE001 - 非 PNG 字节按默认尺寸处理
        return None


def _finish_offline(
    facade: Any,
    workflow: WorkflowContract,
    *,
    mode: str,
    case_id: str | None,
    events: list[str],
    started: float,
) -> OfflineRun:
    from smartaccess.runtime.domain.run_session import RunContext

    saved = facade.save_workflow(workflow)
    session = facade.start_run(
        workflow=saved,
        background=False,
        context=RunContext(mode=mode, case_id=case_id),  # type: ignore[arg-type]
    )
    trace = list(facade.get_trace(session.session_id))
    return OfflineRun(
        session=session,
        trace=trace,
        events=tuple(events),
        duration_seconds=round(time.monotonic() - started, 3),
    )


def run_workflow_offline(
    anchors: AnchorsContract,
    workflow: WorkflowContract,
    ocr_script: Mapping[str, str],
    *,
    case_id: str | None = None,
) -> OfflineRun:
    """在临时 stub 站点上以 ``shadow_dry_run`` 跑一遍工作流，OCR 由脚本给定。

    这里是离线评测与 Edge Evaluation 的共同底座：任何环境下都不会产生真实输入——
    自动化 provider 强制 ``stub``，运行模式强制 ``shadow_dry_run``（非 wait/ocr 步骤跳过执行器），
    OCR 观测按 ``ocr_script[anchor_id]`` 返回。临时工作区随会话销毁。

    Args:
        anchors: 设备锚点配置。
        workflow: 工作流。
        ocr_script: ``anchor_id → 文本``；缺省的锚点返回空串。
        case_id: 写进 trace 的用例 ID。

    Returns:
        运行事实。
    """

    from smartaccess.runtime.application.ports import OcrReading

    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        def read_roi_text(*args, screenshot, anchor, roi=None):
            text = ocr_script.get(anchor.id, "")
            return OcrReading(
                roi=anchor.id,
                text=text,
                confidence=0.95 if text else 0.0,
            )

        facade = _stub_station(Path(tmp), anchors)
        facade._orchestrator._observer._vision.read_roi_text = read_roi_text

        events: list[str] = []
        facade.subscribe(lambda event: events.append(event.name.value))
        return _finish_offline(
            facade, workflow, mode="shadow_dry_run", case_id=case_id, events=events, started=started
        )


def run_workflow_replay(
    anchors: AnchorsContract,
    workflow: WorkflowContract,
    frames: ReplayFrames,
    *,
    vision: Any,
    case_id: str | None = None,
) -> OfflineRun:
    """在临时站点上以 ``shadow_replay`` 重放工作流：截图来自录制帧，OCR 走真实 ``vision``。

    与 ``run_workflow_offline`` 一样零真实输入：自动化 provider 只提供窗口信息与录制截图，
    非 ``live`` 模式跳过执行器与人工确认栅栏。差别只在 OCR——候选锚点改了观测区，
    必须真的按区域裁剪录制截图再识别，才能看出基线与候选的不同。

    Args:
        anchors: 设备锚点配置（基线或候选）。
        workflow: 工作流。
        frames: 按步骤索引的录制截图。
        vision: 站端 ``VisionProvider``；stub 返回占位文本，调用方应事先拒绝。
        case_id: 写进 trace 的用例 ID。

    Returns:
        运行事实。
    """

    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        facade = _stub_station(Path(tmp), anchors)
        title = anchors.window_signature.title_contains or "replay"
        replay = ReplayAutomationProvider(frames, window_title=title)
        facade._orchestrator._executor._automation = replay
        facade._orchestrator._observer._vision = ReplayVision(vision)

        events: list[str] = []
        facade.subscribe(lambda event: events.append(event.name.value))
        run = _finish_offline(
            facade, workflow, mode="shadow_replay", case_id=case_id, events=events, started=started
        )
        if replay.actions:
            raise RuntimeError(f"shadow_replay executed actions: {replay.actions}")
        return run


_DOC_EXAMPLES = {
    "anchors.yaml": ("anchors", "docs/contracts/examples/anchors.yaml"),
    "workflow.yaml": ("workflow", "docs/contracts/examples/workflow.yaml"),
}


def _resolve_doc_inputs(ctx: EvalContext, inputs: dict) -> dict:
    """把 ``required_docs`` 里的裸文件名解析成仓库样例路径。

    早期 case 只写了 ``required_docs: [anchors.yaml]``，没有显式 ``inputs.anchors``。
    这里按约定补上，避免为了跑评测去改历史 case。
    """

    resolved = dict(inputs)
    required = [str(item) for item in (inputs.get("required_docs") or [])]
    for doc in required:
        entry = _DOC_EXAMPLES.get(doc)
        if entry and not resolved.get(entry[0]):
            resolved[entry[0]] = entry[1]
    return resolved


def _load_inputs(ctx: EvalContext) -> None:
    inputs = _resolve_doc_inputs(ctx, ctx.case.inputs or {})
    anchors_rel = inputs.get("anchors")
    workflow_rel = inputs.get("workflow")
    if anchors_rel:
        ctx.anchors = load_yaml_contract(ctx.repo_root / str(anchors_rel), AnchorsContract)
    if workflow_rel:
        ctx.workflow = load_yaml_contract(ctx.repo_root / str(workflow_rel), WorkflowContract)
    if ctx.anchors is not None and ctx.workflow is not None:
        ctx.issues = validate_workflow_against_anchors(ctx.workflow, ctx.anchors)


def _run_workflow(ctx: EvalContext, ocr_script: Mapping[str, str]) -> None:
    """用脚本化 OCR 真跑一遍工作流，收集 trace 与事件。"""

    run = run_workflow_offline(ctx.anchors, ctx.workflow, ocr_script, case_id=ctx.case.scenario.id)
    ctx.session = run.session
    ctx.events = list(run.events)
    ctx.trace = run.trace
    ctx.metrics["run_status"] = run.run_status
    ctx.metrics["trace_records"] = len(run.trace)


def _prepare(ctx: EvalContext) -> None:
    _load_inputs(ctx)
    ocr_script = (ctx.case.inputs or {}).get("ocr_script")
    if ocr_script and ctx.anchors is not None and ctx.workflow is not None:
        _run_workflow(ctx, ocr_script)


def run_case(
    case_path: str | Path,
    *,
    repo_root: str | Path | None = None,
) -> EvalResult:
    """运行单个 eval case。

    Args:
        case_path: case YAML 路径。
        repo_root: 仓库根目录，用于解析 ``inputs`` 里的相对路径。

    Returns:
        评测结果。
    """

    started = time.monotonic()
    path = Path(case_path)
    root = Path(repo_root) if repo_root else REPO_ROOT
    case = load_yaml_contract(path, EvalCaseContract)
    ctx = EvalContext(case=case, case_path=path, repo_root=root)

    error: str | None = None
    try:
        _prepare(ctx)
    except Exception as exc:  # noqa: BLE001 - 单个 case 失败不应中断整套
        error = f"{type(exc).__name__}: {exc}"

    checks: list[CriterionResult] = []
    for name in case.pass_criteria:
        func = CRITERIA.get(name)
        if func is None:
            checks.append(CriterionResult(name, False, "未注册的通过标准"))
            continue
        try:
            passed, detail = func(ctx)
        except Exception as exc:  # noqa: BLE001
            passed, detail = False, f"{type(exc).__name__}: {exc}"
        checks.append(CriterionResult(name, passed, detail))

    return EvalResult(
        scenario_id=case.scenario.id,
        title=case.scenario.title or case.scenario.id,
        passed=error is None and all(check.passed for check in checks),
        checks=tuple(checks),
        metrics=dict(ctx.metrics),
        duration_seconds=round(time.monotonic() - started, 3),
        error=error,
    )


def run_all_cases(
    cases_dir: str | Path | None = None,
    *,
    repo_root: str | Path | None = None,
) -> list[EvalResult]:
    """运行目录下全部 eval case。

    Args:
        cases_dir: case 目录，默认 ``ai/harness/evals/cases``。
        repo_root: 仓库根目录。

    Returns:
        按文件名排序的结果列表。
    """

    directory = Path(cases_dir) if cases_dir else CASES_DIR
    return [run_case(path, repo_root=repo_root) for path in sorted(directory.glob("*.yaml"))]


def iter_case_paths(cases_dir: str | Path | None = None) -> Iterable[Path]:
    """返回全部 case 路径，供 pytest 参数化使用。"""

    directory = Path(cases_dir) if cases_dir else CASES_DIR
    return sorted(directory.glob("*.yaml"))
