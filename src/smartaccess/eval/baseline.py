"""基线采集：把 eval case 重复跑 N 次，产出可复现性报告。

基线是 M3 RSI 的参照系。它回答两个问题：

1. 这台设备在当前配置下**能做到什么程度**（pass_rate、trace 规模）；
2. 这个测量**本身稳不稳**（同一 case 重复跑，关键指标是否漂移）。

如果基线自己都不稳定，RSI 的「改进」就无从判断——所以 ``stable`` 是硬门槛。

**基线按设备分组。** 一个 case 属于哪台设备由它的 ``inputs.anchors`` 决定；
跨设备的 case 不会混进同一份报告，否则参照系会串。
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from smartaccess.shared.contracts import (
    AnchorsContract,
    WorkflowContract,
    load_yaml_contract,
)

from .runner import REPO_ROOT, EvalResult, run_case

BASELINE_SCHEMA_VERSION = 1
#: 这些指标天然有噪声（墙钟时间），不参与稳定性判定。
NOISE_METRICS = frozenset({"duration_seconds"})
#: 关键指标的变异系数上限，超过即判基线不稳定。
MAX_CV = 0.05

_DOC_EXAMPLES = {
    "anchors.yaml": "docs/contracts/examples/anchors.yaml",
    "workflow.yaml": "docs/contracts/examples/workflow.yaml",
}


@dataclass(frozen=True, slots=True)
class BaselineCaseReport:
    """单个 case 的基线统计。"""

    scenario_id: str
    title: str
    iterations: int
    pass_rate: float
    metrics: dict[str, dict[str, float]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "title": self.title,
            "iterations": self.iterations,
            "pass_rate": self.pass_rate,
            "metrics": {key: dict(value) for key, value in self.metrics.items()},
        }


@dataclass(frozen=True, slots=True)
class BaselineReport:
    """一台设备的一份基线。"""

    instrument_id: str
    created_at: str
    repeat: int
    revisions: dict[str, str]
    cases: dict[str, BaselineCaseReport]
    stable: bool
    path: Path | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": BASELINE_SCHEMA_VERSION,
            "kind": "eval_baseline",
            "instrument_id": self.instrument_id,
            "created_at": self.created_at,
            "repeat": self.repeat,
            "revisions": dict(self.revisions),
            "cases": {key: value.to_dict() for key, value in self.cases.items()},
            "stable": self.stable,
        }


@dataclass(frozen=True, slots=True)
class BaselineCollection:
    """一次采集得到的多台设备基线。"""

    reports: dict[str, BaselineReport]

    @property
    def stable(self) -> bool:
        """全部设备基线都稳定。"""

        return all(report.stable for report in self.reports.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": BASELINE_SCHEMA_VERSION,
            "kind": "eval_baseline_collection",
            "stable": self.stable,
            "baselines": [report.to_dict() for report in self.reports.values()],
        }


def _stats(values: Sequence[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "stdev": 0.0, "min": 0.0, "max": 0.0, "cv": 0.0}
    mean = statistics.fmean(values)
    stdev = statistics.stdev(values) if len(values) > 1 else 0.0
    return {
        "mean": round(mean, 6),
        "stdev": round(stdev, 6),
        "min": round(min(values), 6),
        "max": round(max(values), 6),
        "cv": round(stdev / mean, 6) if mean else 0.0,
    }


def _aggregate(results: Sequence[EvalResult]) -> BaselineCaseReport:
    first = results[0]
    passed = sum(1 for result in results if result.passed)
    metric_names = sorted({key for result in results for key in result.metrics})
    metrics: dict[str, dict[str, float]] = {}
    for name in metric_names:
        values = [
            float(result.metrics[name])
            for result in results
            if isinstance(result.metrics.get(name), (int, float))
        ]
        if values:
            metrics[name] = _stats(values)
    metrics["duration_seconds"] = _stats([result.duration_seconds for result in results])
    return BaselineCaseReport(
        scenario_id=first.scenario_id,
        title=first.title,
        iterations=len(results),
        pass_rate=round(passed / len(results), 6),
        metrics=metrics,
    )


def _is_stable(report: BaselineCaseReport) -> bool:
    if report.pass_rate < 1.0:
        return False
    for name, stats in report.metrics.items():
        if name in NOISE_METRICS:
            continue
        if stats["cv"] > MAX_CV:
            return False
    return True


def _doc_path(inputs: dict, doc: str) -> str | None:
    if doc in (inputs.get("required_docs") or []):
        return _DOC_EXAMPLES.get(doc)
    return None


def resolve_case_instrument(case_path: str | Path, repo_root: str | Path) -> tuple[str, dict[str, str]]:
    """返回单个 case 所属设备与配置版本。

    Returns:
        ``(instrument_id, revisions)``；无法解析时设备为 ``unknown-instrument``。
    """

    root = Path(repo_root)
    case = yaml.safe_load(Path(case_path).read_text(encoding="utf-8")) or {}
    inputs = case.get("inputs") or {}
    anchors_rel = inputs.get("anchors") or _doc_path(inputs, "anchors.yaml")
    workflow_rel = inputs.get("workflow") or _doc_path(inputs, "workflow.yaml")
    revisions: dict[str, str] = {}
    instrument_id = ""
    if anchors_rel:
        anchors = load_yaml_contract(root / str(anchors_rel), AnchorsContract)
        instrument_id = anchors.profile_id
        revisions["anchors"] = anchors.content_revision
    if workflow_rel:
        workflow = load_yaml_contract(root / str(workflow_rel), WorkflowContract)
        revisions["workflow"] = workflow.content_revision
    return instrument_id or "unknown-instrument", revisions


def collect_baseline(
    case_paths: Iterable[str | Path],
    *,
    repeat: int = 5,
    output_dir: str | Path | None = None,
    instrument_id: str | None = None,
    repo_root: str | Path | None = None,
) -> BaselineCollection:
    """重复运行 case 并按设备聚合基线。

    Args:
        case_paths: 要采集的 case 路径。
        repeat: 每个 case 重复次数，必须 >= 1。
        output_dir: 基线输出根目录，每台设备一个子目录。
        instrument_id: 强制指定设备 ID；为空时按 case 的 anchors 推导。
        repo_root: 仓库根目录。

    Returns:
        按设备分组的基线集合。

    Raises:
        ValueError: ``repeat`` 小于 1 或未提供 case。
    """

    if repeat < 1:
        raise ValueError("repeat must be >= 1")
    paths = [Path(path) for path in case_paths]
    if not paths:
        raise ValueError("at least one case path is required")
    root = Path(repo_root) if repo_root else REPO_ROOT

    groups: dict[str, list[Path]] = {}
    revisions_by_instrument: dict[str, dict[str, str]] = {}
    for path in paths:
        resolved, revisions = resolve_case_instrument(path, root)
        if instrument_id:
            resolved = instrument_id
        groups.setdefault(resolved, []).append(path)
        revisions_by_instrument.setdefault(resolved, {}).update(revisions)

    reports: dict[str, BaselineReport] = {}
    for device, group in groups.items():
        cases: dict[str, BaselineCaseReport] = {}
        for path in group:
            results = [run_case(path, repo_root=root) for _ in range(repeat)]
            cases[results[0].scenario_id] = _aggregate(results)
        reports[device] = BaselineReport(
            instrument_id=device,
            created_at=datetime.now(timezone.utc).isoformat(),
            repeat=repeat,
            revisions=revisions_by_instrument.get(device, {}),
            cases=cases,
            stable=all(_is_stable(case) for case in cases.values()),
        )

    if output_dir:
        for device, report in reports.items():
            target = Path(output_dir) / device
            target.mkdir(parents=True, exist_ok=True)
            path = target / "baseline.json"
            path.write_text(
                json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            reports[device] = BaselineReport(
                instrument_id=report.instrument_id,
                created_at=report.created_at,
                repeat=report.repeat,
                revisions=report.revisions,
                cases=report.cases,
                stable=report.stable,
                path=path,
            )

    return BaselineCollection(reports=reports)


def load_baseline(path: str | Path) -> dict[str, Any]:
    """读取基线文件。"""

    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("baseline must be a JSON object")
    return payload
