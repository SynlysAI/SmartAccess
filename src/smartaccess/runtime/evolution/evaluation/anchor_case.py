"""锚点提案评测器：候选与基线在录制截图上按各自的观测区重放，看 OCR 读到的是不是期望文本。

数据集 = 工作区里 ``instrument_id == artifact_id`` 且带录制截图的 ``rsi_case``（M3-8 起 ``freeze-case``
会把截图复制进用例目录）。每条 case 用**用例自带的 workflow**，分别在基线 anchors 与候选 anchors 下以
``run_workflow_replay`` 重放：截图是固化的帧，OCR 走站端 ``VisionProvider``、按锚点自己的观测区裁剪——
所以候选改了观测区，读到的文字就会不同。

度量与工作流评测器同一口径（``task_success`` / ``step_first_pass``）；站端只有 stub OCR 时如实失败
``ANCHOR_OCR_UNAVAILABLE``，不伪造结论。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from smartaccess.eval.runner import replay_frames_from_directory, run_workflow_replay
from smartaccess.shared.contracts import AnchorsContract
from smartaccess.shared.contracts.evolution import ImprovementProposal

from ..cases import case_directory, load_case, load_cases
from ..proposals import ArtifactSnapshot
from ._measure import measure_run
from .engine import CaseMeasure, CaseSpec, EvaluatorUnavailable

ANCHOR_OCR_UNAVAILABLE = "ANCHOR_OCR_UNAVAILABLE"


class AnchorCaseEvaluator:
    """``artifact_type = anchor`` 的评测器。"""

    artifact_type = "anchor"

    def __init__(self, *, vision: Any) -> None:
        self._vision = vision

    # ------------------------------------------------------------------ dataset
    def cases(self, proposal: ImprovementProposal, workspace_dir: Path) -> list[CaseSpec]:
        _require_ocr(self._vision)
        specs: list[CaseSpec] = []
        for frozen in load_cases(workspace_dir):
            contract = frozen.contract
            if contract.instrument_id == proposal.artifact_id and frozen.replayable:
                specs.append(
                    CaseSpec(
                        contract.case_id,
                        contract.split,
                        "rsi_case",
                        contract.instrument_id,
                        contract.workflow_id,
                    )
                )
        return specs

    # ------------------------------------------------------------------ measure
    def measure(
        self,
        case: CaseSpec,
        proposal: ImprovementProposal,
        *,
        baseline: Mapping[str, Any],
        candidate: Mapping[str, Any],
        snapshot: ArtifactSnapshot,
        workspace_dir: Path,
    ) -> tuple[CaseMeasure, CaseMeasure]:
        _require_ocr(self._vision)
        frozen = load_case(case_directory(workspace_dir, case.case_id))
        frames = replay_frames_from_directory(
            frozen.directory,
            frozen.contract.seed.frames,
            (step.id for step in frozen.workflow.steps),
        )
        expected = frozen.contract.expected
        base_run = run_workflow_replay(
            AnchorsContract.model_validate(baseline),
            frozen.workflow,
            frames,
            vision=self._vision,
            case_id=case.case_id,
        )
        cand_run = run_workflow_replay(
            AnchorsContract.model_validate(candidate),
            frozen.workflow,
            frames,
            vision=self._vision,
            case_id=case.case_id,
        )
        return measure_run(base_run, expected), measure_run(cand_run, expected)


def _require_ocr(vision: Any) -> None:
    if vision is None or getattr(vision, "placeholder_ocr", False):
        raise EvaluatorUnavailable(
            ANCHOR_OCR_UNAVAILABLE,
            "anchor replay needs a real VisionProvider (ocr_mode=local or api); "
            "stub OCR only returns placeholder text",
        )
