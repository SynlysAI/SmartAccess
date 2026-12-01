"""M0-5：eval harness 可执行化。

全部 case（按 cases 目录实际数量）都通过 run_all_cases 跑一遍；另有两类元测试：
- harness 本身在遇到未知标准或加载失败时会判失败（不是假绿）；
- 单个 case 失败不影响其他 case。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from smartaccess.eval import run_all_cases, run_case
from smartaccess.eval.criteria import CRITERIA
from smartaccess.eval.runner import REPO_ROOT, iter_case_paths


@pytest.fixture(scope="module")
def all_results():
    return run_all_cases()


def _case_names() -> list[str]:
    return [path.stem for path in iter_case_paths()]


def test_final_step_expected_text_observed_reads_the_case_declaration(tmp_path: Path) -> None:
    source = next(path for path in iter_case_paths() if "feishu" in path.name)
    raw = yaml.safe_load(source.read_text(encoding="utf-8"))

    missing = dict(raw)
    missing["inputs"] = {k: v for k, v in raw["inputs"].items() if k != "expected_final_text"}
    missing_path = tmp_path / "missing.yaml"
    missing_path.write_text(yaml.safe_dump(missing, allow_unicode=True), encoding="utf-8")
    result = run_case(missing_path, repo_root=REPO_ROOT)
    check = next(c for c in result.checks if c.name == "final_step_expected_text_observed")
    assert check.passed is False and "未声明" in check.detail

    drifted = dict(raw)
    drifted["inputs"] = {**raw["inputs"], "expected_final_text": "XYZ"}
    drifted_path = tmp_path / "drifted.yaml"
    drifted_path.write_text(yaml.safe_dump(drifted, allow_unicode=True), encoding="utf-8")
    result = run_case(drifted_path, repo_root=REPO_ROOT)
    check = next(c for c in result.checks if c.name == "final_step_expected_text_observed")
    assert check.passed is False and "expected_text='RSI'" in check.detail


def test_every_case_file_is_executed(all_results) -> None:
    assert len(all_results) == len(_case_names())


def test_every_case_has_at_least_one_check(all_results) -> None:
    assert all(result.checks for result in all_results)


@pytest.mark.parametrize("index", range(len(_case_names())), ids=_case_names())
def test_case_passes(all_results, index: int) -> None:
    # run_all_cases 与 iter_case_paths 都按文件名排序，索引一一对应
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
