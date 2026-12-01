"""M0-6：smartaccess-eval 命令行。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from smartaccess.cli.eval import EXIT_FAIL, EXIT_OK, EXIT_USAGE, main
from smartaccess.eval.runner import iter_case_paths

CASE = next(path for path in iter_case_paths() if "windows-calculator" in path.name)


def test_list_prints_all_cases(capsys) -> None:
    assert main(["list"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "07-windows-calculator-ocr" in out


def test_list_json_is_parseable(capsys) -> None:
    assert main(["list", "--json"]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "eval_case_list"
    assert len(payload["cases"]) == len(list(iter_case_paths()))


def test_run_single_case_json(capsys) -> None:
    assert main(["run", str(CASE), "--json"]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "eval_run"
    assert payload["passed"] is True
    assert payload["results"][0]["scenario_id"] == "windows_calculator_ocr"


def test_scripted_ocr_case_runs_on_stub_without_vision_init_noise(caplog) -> None:
    """桌面端跑离线评测不该往应用日志打 PaddleOCR 缺失的 ERROR traceback。"""

    import logging

    from smartaccess.eval.runner import run_case

    with caplog.at_level(logging.WARNING, logger="smartaccess"):
        result = run_case(CASE)

    assert result.passed is True
    assert not any("本地视觉初始化失败" in record.getMessage() for record in caplog.records)


def test_run_reports_failure_with_nonzero_exit(tmp_path: Path, capsys) -> None:
    broken = tmp_path / "broken.yaml"
    broken.write_text(
        yaml.safe_dump(
            {
                "scenario": {"id": "broken"},
                "inputs": {},
                "pass_criteria": ["anchors_contains_window_signature"],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    assert main(["run", str(broken)]) == EXIT_FAIL


def test_run_without_cases_or_all_is_usage_error() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["run"])
    assert excinfo.value.code == EXIT_USAGE


def test_run_human_output_marks_pass(capsys) -> None:
    assert main(["run", str(CASE)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "PASS  windows_calculator_ocr" in out
    assert "1 passed, 0 failed" in out
