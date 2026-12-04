"""Parser 提案评测器：用 golden 集离线重算，逐字段比对基线 / 候选。

数据集 = 基线版本目录下的全部 golden（工作区安装目录优先，内置版本回落仓库样例目录；见
``data_intelligence/golden.py``）。每条 golden 是一份样例 + 钉住的输出字段：基线 / 候选各自用同一份
字节解析，输出字段与 QC 状态全部对上才算通过。样例哈希与 golden 记录不符 → 双方 ``evidence_ok=False``，
由引擎的 ``evidence_complete`` 安全门判 FAIL。

解析失败（``ParseError``）记为该方不通过，不让一条坏样例炸掉整次评测；golden 文件本身损坏则整次评测以
``PARSER_GOLDEN_INVALID`` 失败——不静默少评。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from smartaccess.data_intelligence.golden import GoldenError, load_goldens
from smartaccess.data_intelligence.parser_registry import (
    ParserError,
    ParserSpec,
    parse_hint,
)
from smartaccess.data_intelligence.parsers.base import ParseError
from smartaccess.data_intelligence.service import compute_parse
from smartaccess.shared.contracts.evolution import ImprovementProposal

from ..proposals import ArtifactSnapshot
from .engine import CaseMeasure, CaseSpec, EvaluatorUnavailable

PARSER_GOLDEN_INVALID = "PARSER_GOLDEN_INVALID"


class ParserCaseEvaluator:
    """``artifact_type = parser`` 的评测器。"""

    artifact_type = "parser"

    def __init__(self, *, registry: Any, workspace_dir: Path | None = None) -> None:
        self._registry = registry
        self._workspace_dir = Path(workspace_dir) if workspace_dir else None

    # ------------------------------------------------------------------ dataset
    def cases(self, proposal: ImprovementProposal, workspace_dir: Path) -> list[CaseSpec]:
        spec = self._baseline_spec(proposal)
        try:
            goldens = load_goldens(spec, workspace_dir=self._workspace_dir or workspace_dir)
        except GoldenError as exc:
            raise EvaluatorUnavailable(PARSER_GOLDEN_INVALID, str(exc)) from exc
        return [
            CaseSpec(golden.case_id, "gate", "golden", proposal.artifact_id, "")
            for golden in goldens
        ]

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
        spec = self._baseline_spec(proposal)
        goldens = load_goldens(spec, workspace_dir=self._workspace_dir or workspace_dir)
        golden = next((item for item in goldens if item.case_id == case.case_id), None)
        if golden is None:
            raise ValueError(f"golden '{case.case_id}' is no longer available")
        data = golden.sample.read_bytes()
        intact = golden.sample_intact(data)
        return (
            self._parse_and_measure(data, baseline, golden, intact),
            self._parse_and_measure(data, candidate, golden, intact),
        )

    # ------------------------------------------------------------------ helpers
    def _baseline_spec(self, proposal: ImprovementProposal) -> ParserSpec:
        try:
            parser_id, version = parse_hint(proposal.artifact_id)
        except ParserError as exc:
            raise EvaluatorUnavailable("PARSER_NOT_FOUND", str(exc)) from exc
        spec = self._registry.get(parser_id, version)
        if spec is None:
            raise EvaluatorUnavailable(
                "PARSER_NOT_FOUND", f"parser {proposal.artifact_id} is not registered"
            )
        return spec

    @staticmethod
    def _parse_and_measure(
        data: bytes,
        document: Mapping[str, Any],
        golden: Any,
        intact: bool,
    ) -> CaseMeasure:
        try:
            output, qc, _ = compute_parse(data, ParserSpec.model_validate(document))
            failed = golden.mismatches(output, qc.status)
        except (ParseError, ValueError) as exc:
            return CaseMeasure(
                passed=False,
                detail=f"parse error: {exc}",
                evidence_ok=intact,
            )
        passed = intact and not failed
        detail = "golden matched" if passed else "; ".join(failed) or "sample hash mismatch"
        return CaseMeasure(passed=passed, detail=detail, evidence_ok=intact)
