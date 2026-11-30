"""M0-5：eval harness 可执行化。

7 个 case 全部通过 run_all_cases 跑一遍；另有两类元测试：
- harness 本身在遇到未知标准或加载失败时会判失败（不是假绿）；
- 单个 case 失败不影响其他 case。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from smartaccess.eval import run_all_cases, run_case
from smartaccess.eval.criteria import CRITERIA
from smartaccess.eval.runner import iter_case_paths


@pytest.fixture(scope="module")
def all_results():
    return run_all_cases()


def test_all_seven_cases_are_executed(all_results) -> None:
    assert len(all_results) == 7


def test_every_case_has_at_least_one_check(all_results) -> None:
    assert all(result.checks for result in all_results)


@pytest.mark.parametrize("index", range(7), ids=lambda i: f"case_{i + 1:02d}")
def test_case_passes(all_results, index) -> None:
    result = all_results[index]

    assert result.error is None, result.error
    assert result.passed, "\n".join(
        f"- {check.name}: {check.detail}" for check in result.checks if not check.passed
    )


def test_all_referenced_criteria_are_registered() -> None:
    unknown: list[str] = []
    for path in iter_case_paths():
        case = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name in case.get("pass_criteria") or []:
            if name not in CRITERIA:
                unknown.append(f"{path.name}:{name}")
    assert not unknown, f"未注册的通过标准: {unknown}"


def test_unknown_criterion_fails_loudly(tmp_path: Path) -> None:
    case_path = tmp_path / "bad.yaml"
    case_path.write_text(
        yaml.safe_dump(
            {
                "scenario": {"id": "bad_case"},
                "inputs": {},
                "pass_criteria": ["this_criterion_does_not_exist"],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    result = run_case(case_path)

    assert not result.passed
    assert result.failed_checks == ("this_criterion_does_not_exist",)


def test_broken_input_reports_error_instead_of_crashing(tmp_path: Path) -> None:
    case_path = tmp_path / "broken.yaml"
    case_path.write_text(
        yaml.safe_dump(
            {
                "scenario": {"id": "broken_case"},
                "inputs": {"anchors": "docs/contracts/examples/does_not_exist.yaml"},
                "pass_criteria": ["anchors_contains_window_signature"],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    result = run_case(case_path)

    assert not result.passed
    assert result.error is not None
    assert "does_not_exist" in result.error or result.error


def test_runtime_cases_produce_trace(all_results) -> None:
    runtime_cases = {"serial_udp_debug_assistant", "windows_calculator_ocr"}

    for result in all_results:
        if result.scenario_id in runtime_cases:
            assert result.metrics.get("trace_records", 0) > 0, result.scenario_id
            assert result.metrics.get("run_status") == "completed", result.scenario_id
