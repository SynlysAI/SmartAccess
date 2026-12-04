"""Evaluation Case 固化与加载：把一次真实运行变成可重放的 ``rsi_case``。

固化只读 trace 与当前产物，复制到 ``<workspace>/evolution/cases/<case_id>/``：

- ``anchors.yaml`` / ``workflow.yaml``：运行所依赖的两份产物的副本（固化那一刻的版本）；
- ``ocr_script``：trace 里每个锚点**最后一次** ``actual_text``——离线重放时按锚点原样返回；
- ``expected``：最后一个 OCR 观测步的 ``step_id / expected_text / match_mode``。
- ``frames/``：trace 里每个观测步的截图文件副本（``seed.frames`` 记 ``step_id → 相对路径``），
   供 M3-8 anchor 影子重放；会话目录被清理后用例仍可重放。会话没有落盘截图（内存 artifact store）时不写。

没有模型调用、网络或设备 I/O。``dataset_revision`` 以 ``compute_revision(case_ids + split)`` 计算，
与用例内容无关，只标识"这一批评的是哪些 case、怎么切分"。
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from smartaccess.shared.contracts import (
    AnchorsContract,
    RsiCaseContract,
    WorkflowContract,
    dump_yaml_contract,
    load_yaml_contract,
)
from smartaccess.shared.contracts.revision import compute_revision
from smartaccess.shared.contracts.rsi_case import CaseExpectation, CaseSeed

CASES_DIRNAME = "evolution/cases"
CASE_FILE = "case.yaml"
ANCHORS_FILE = "anchors.yaml"
WORKFLOW_FILE = "workflow.yaml"
FRAMES_DIRNAME = "frames"

_CASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")


class CaseError(Exception):
    """用例固化 / 加载错误。"""


@dataclass(frozen=True, slots=True)
class _HistoricalSession:
    """进程重启后的会话投影：只保留固化所需字段，事实全部来自磁盘 trace。"""

    session_id: str
    workflow_id: str
    device_id: str | None = None
    workflow_name: str | None = None


@dataclass(frozen=True, slots=True)
class FrozenCase:
    """一条已固化的用例：契约 + 自带的 anchors / workflow 副本。"""

    contract: RsiCaseContract
    directory: Path
    anchors: AnchorsContract
    workflow: WorkflowContract

    @property
    def replayable(self) -> bool:
        """是否带录制截图（anchor 影子重放的必要条件）。"""

        return bool(self.contract.seed.frames)

    def frame_path(self, step_id: str) -> Path | None:
        """某一步的录制截图路径；未录制或文件已丢失返回 ``None``。"""

        relative = self.contract.seed.frames.get(step_id)
        if not relative:
            return None
        path = self.directory / relative
        return path if path.is_file() else None


def cases_root(workspace_dir: str | Path) -> Path:
    """返回用例根目录 ``<workspace>/evolution/cases``。"""

    return Path(workspace_dir) / CASES_DIRNAME


def case_directory(workspace_dir: str | Path, case_id: str) -> Path:
    """返回用例目录；ID 形状不合法直接拒绝，杜绝路径穿越。"""

    if not _CASE_ID.match(case_id or ""):
        raise CaseError(f"invalid case_id: {case_id!r}")
    return cases_root(workspace_dir) / case_id


def default_case_id(session_id: str) -> str:
    """由会话 ID 推导合法用例 ID（非法字符折叠为下划线）。"""

    candidate = "case_" + _UNSAFE.sub("_", session_id).strip("_")
    return candidate[:128]


def _last_ocr_step(records: Iterable[Any]) -> Any | None:
    last = None
    for record in records:
        if str(getattr(getattr(record, "action", None), "type", "")) == "ocr":
            last = record
    return last


def freeze_case_from_session(
    facade: Any,
    session_id: str,
    *,
    split: str = "gate",
    case_id: str | None = None,
    title: str | None = None,
    clock: Callable[[], datetime] | None = None,
) -> FrozenCase:
    """把一次运行固化为 ``rsi_case``。

    Args:
        facade: 运行时门面（读取会话、trace 与当前产物）。
        session_id: 运行会话 ID。
        split: ``gate`` 或 ``test``。
        case_id: 可选用例 ID；缺省由会话 ID 推导。
        title: 可选标题；缺省用工作流名。
        clock: 可注入的当前时间（测试用）。

    Returns:
        固化结果。

    Raises:
        CaseError: 会话不存在、没有 OCR 观测步、依赖产物缺失或目录已存在。
    """

    records = list(facade.read_trace_records(session_id) or [])
    if not records:
        raise CaseError(f"session '{session_id}' does not exist or has no trace records")
    now = clock or (lambda: datetime.now(UTC))
    session = facade.get_session(session_id) or _HistoricalSession(
        session_id=session_id,
        workflow_id=str(records[0].workflow_id),
    )
    workflow = facade.get_workflow(session.workflow_id)
    if workflow is None:
        raise CaseError(f"workflow '{session.workflow_id}' does not exist anymore")
    profile_id = workflow.metadata.anchor_profile or session.device_id
    anchors = facade.get_instrument(profile_id) if profile_id else None
    if anchors is None:
        raise CaseError(f"anchors profile for workflow '{session.workflow_id}' do not exist")

    ocr_step = _last_ocr_step(records)
    if ocr_step is None or ocr_step.expected_text is None:
        raise CaseError("trace has no OCR observation step with expected_text to freeze")

    ocr_script: dict[str, str] = {}
    for record in records:
        anchor_id = getattr(record, "anchor_id", None)
        actual = getattr(record, "actual_text", None)
        if anchor_id and actual is not None:
            ocr_script[str(anchor_id)] = str(actual)

    resolved_id = case_id or default_case_id(session_id)
    directory = case_directory(facade.workspace_dir(), resolved_id)
    if directory.exists():
        raise CaseError(f"case '{resolved_id}' already exists at {directory}")
    frame_sources: dict[str, Path] = {}
    for record in records:
        screenshot = getattr(record, "screenshot_path", None)
        step_id = str(getattr(record, "step_id", "") or "")
        if not screenshot or not step_id:
            continue
        source = Path(str(screenshot))
        if source.is_file():
            frame_sources[step_id] = source
    contract = RsiCaseContract.model_validate(
        {
            "schema_version": 1,
            "case_id": resolved_id,
            "title": title or session.workflow_name or workflow.metadata.workflow_id,
            "instrument_id": anchors.profile_id,
            "workflow_id": workflow.metadata.workflow_id,
            "split": split,
            "seed": CaseSeed(
                anchors_revision=anchors.content_revision,
                workflow_revision=workflow.content_revision,
                trace_bundle=None,
                screenshots=[
                    record.screenshot_path
                    for record in records
                    if getattr(record, "screenshot_path", None)
                ],
                frames={
                    step_id: f"{FRAMES_DIRNAME}/{_frame_name(step_id)}" for step_id in frame_sources
                },
            ).model_dump(mode="json"),
            "ocr_script": ocr_script,
            "expected": CaseExpectation(
                step_id=ocr_step.step_id,
                expected_text=ocr_step.expected_text,
                match_mode=ocr_step.match_mode or "contains",
            ).model_dump(mode="json"),
            "scorecard_ref": "station_v1",
            "created_from": session_id,
            "created_at": now().isoformat(),
        }
    )

    try:
        directory.mkdir(parents=True, exist_ok=False)
        dump_yaml_contract(contract, directory / CASE_FILE)
        dump_yaml_contract(anchors, directory / ANCHORS_FILE)
        dump_yaml_contract(workflow, directory / WORKFLOW_FILE)
        for step_id, source in frame_sources.items():
            target = directory / FRAMES_DIRNAME / _frame_name(step_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    except OSError as exc:
        raise CaseError(f"cannot persist case '{resolved_id}': {exc}") from exc
    return FrozenCase(contract=contract, directory=directory, anchors=anchors, workflow=workflow)


def _frame_name(step_id: str) -> str:
    """帧文件名：步骤 ID 折叠非法字符，杜绝路径穿越。"""

    return _UNSAFE.sub("_", step_id).strip("_")[:120] + ".png"


def load_case(directory: str | Path) -> FrozenCase:
    """加载一条用例（契约 + 两份副本）；文件缺失或损坏抛 ``CaseError``。"""

    root = Path(directory)
    try:
        contract = load_yaml_contract(root / CASE_FILE, RsiCaseContract)
        anchors = load_yaml_contract(root / ANCHORS_FILE, AnchorsContract)
        workflow = load_yaml_contract(root / WORKFLOW_FILE, WorkflowContract)
    except (OSError, ValueError) as exc:
        raise CaseError(f"case at {root} is unreadable: {exc}") from exc
    return FrozenCase(contract=contract, directory=root, anchors=anchors, workflow=workflow)


def iter_case_dirs(workspace_dir: str | Path) -> list[Path]:
    """列出工作区里全部用例目录（按 ID 排序；非目录与非法 ID 跳过）。"""

    root = cases_root(workspace_dir)
    if not root.is_dir():
        return []
    return sorted(entry for entry in root.iterdir() if entry.is_dir() and _CASE_ID.match(entry.name))


def load_cases(workspace_dir: str | Path) -> list[FrozenCase]:
    """加载全部可读用例；损坏的用例跳过（不让一条坏文件拖垮评测）。"""

    items: list[FrozenCase] = []
    for directory in iter_case_dirs(workspace_dir):
        try:
            items.append(load_case(directory))
        except CaseError:
            continue
    return items


def dataset_revision(cases: Iterable[RsiCaseContract]) -> str:
    """``compute_revision(case_ids + split)``：同一批用例与切分 → 同一指纹。"""

    ordered = sorted(cases, key=lambda case: (case.case_id, case.split))
    return compute_revision(
        {"cases": [{"case_id": case.case_id, "split": case.split} for case in ordered]},
        domain="evaluation_dataset",
    )
