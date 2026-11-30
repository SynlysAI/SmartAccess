"""M0-7：基线采集与稳定性判定。"""

from __future__ import annotations

from pathlib import Path

import pytest

from smartaccess.eval.baseline import (
    MAX_CV,
    BaselineCaseReport,
    _aggregate,
    _is_stable,
    collect_baseline,
    load_baseline,
)
from smartaccess.eval.runner import EvalResult, iter_case_paths

CASE = next(path for path in iter_case_paths() if "windows-calculator" in path.name)


def _result(passed: bool = True, records: int = 7, duration: float = 1.0) -> EvalResult:
    from smartaccess.eval.runner import CriterionResult

    return EvalResult(
        scenario_id="demo",
        title="demo",
        passed=passed,
        checks=(CriterionResult("c", passed, ""),),
        metrics={"trace_records": records},
        duration_seconds=duration,
    )


def test_collect_baseline_writes_report_per_instrument(tmp_path: Path) -> None:
    collection = collect_baseline([CASE], repeat=1, output_dir=tmp_path)

    assert collection.stable is True
    assert set(collection.reports) == {"通用-演示环境-Windows计算器-01"}
    report = collection.reports["通用-演示环境-Windows计算器-01"]
    assert report.path is not None
    payload = load_baseline(report.path)
    assert payload["kind"] == "eval_baseline"
    assert payload["instrument_id"] == "通用-演示环境-Windows计算器-01"
    assert payload["revisions"]["anchors"].startswith("sha256:")
    assert payload["cases"]["windows_calculator_ocr"]["pass_rate"] == 1.0


def test_cases_from_different_instruments_are_not_merged(tmp_path: Path) -> None:
    serial = next(path for path in iter_case_paths() if "serial-udp" in path.name)
    calculator = next(path for path in iter_case_paths() if "calculator" in path.name)

    collection = collect_baseline([serial, calculator], repeat=1, output_dir=tmp_path)

    assert set(collection.reports) == {
        "serial_debug_assistant_udp",
        "通用-演示环境-Windows计算器-01",
    }
    for report in collection.reports.values():
        assert len(report.cases) == 1


def test_collect_baseline_rejects_bad_repeat(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        collect_baseline([CASE], repeat=0, output_dir=tmp_path)


def test_collect_baseline_rejects_empty_cases(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        collect_baseline([], repeat=1, output_dir=tmp_path)


def test_aggregate_computes_stats() -> None:
    report = _aggregate([_result(records=7), _result(records=7), _result(records=7)])

    assert report.iterations == 3
    assert report.pass_rate == 1.0
    assert report.metrics["trace_records"]["cv"] == 0.0
    assert report.metrics["trace_records"]["mean"] == 7.0


def test_unstable_metrics_fail_the_gate() -> None:
    stable = BaselineCaseReport("demo", "demo", 3, 1.0, {"trace_records": {"mean": 7.0, "cv": 0.0}})
    noisy = BaselineCaseReport("demo", "demo", 3, 1.0, {"trace_records": {"mean": 7.0, "cv": MAX_CV + 0.01}})
    failing = BaselineCaseReport("demo", "demo", 3, 0.6, {"trace_records": {"mean": 7.0, "cv": 0.0}})

    assert _is_stable(stable) is True
    assert _is_stable(noisy) is False
    assert _is_stable(failing) is False


def test_duration_is_excluded_from_stability() -> None:
    # 墙钟时间天然有噪声，不应让基线判为不稳定
    report = BaselineCaseReport(
        "demo",
        "demo",
        2,
        1.0,
        {"trace_records": {"mean": 7.0, "cv": 0.0}, "duration_seconds": {"mean": 1.0, "cv": 9.9}},
    )

    assert _is_stable(report) is True
