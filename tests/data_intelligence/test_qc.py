"""M2-4：QC 闸门。"""

from __future__ import annotations

import copy

import pytest

from smartaccess.data_intelligence.parser_registry import ParserRegistry, ParserSpec
from smartaccess.data_intelligence.parsers.spectrum_csv import SpectrumCsvConfig, parse_spectrum_csv
from smartaccess.data_intelligence.qc import run_qc, worst_status

from samples import SPECTRUM_CSV


def spec_with_qc(**qc) -> ParserSpec:
    base = ParserRegistry.builtin().require("spectrum.csv").model_dump(mode="json", exclude_none=True)
    base["config"]["qc"].update(qc)
    return ParserSpec.model_validate(base)


def output_for(data: bytes = SPECTRUM_CSV) -> dict:
    return {
        **parse_spectrum_csv(data, SpectrumCsvConfig()),
        "parser": "spectrum.csv@1.0.0",
        "config_hash": "sha256:" + "0" * 64,
    }


def test_clean_output_passes_with_expected_checks() -> None:
    report = run_qc(output_for(), spec=ParserRegistry.builtin().require("spectrum.csv"))
    assert report.status == "pass"
    assert [check.id for check in report.checks] == [
        "schema",
        "finite_values",
        "min_points",
        "x_monotonic",
        "peaks",
    ]
    assert report.warnings == [] and report.failures == []
    payload = report.to_dict()
    assert payload["status"] == "pass" and len(payload["checks"]) == 5


def test_missing_column_fails_schema_and_short_circuits() -> None:
    output = output_for()
    del output["x_values"]
    report = run_qc(output, spec=ParserRegistry.builtin().require("spectrum.csv"))
    assert report.status == "fail"
    assert [check.id for check in report.checks] == ["schema"]
    assert "x_values" in report.failures[0] or "x_values" in report.checks[0].details["errors"][0]


def test_type_error_fails_schema() -> None:
    output = output_for()
    output["n_points"] = "many"
    report = run_qc(output, spec=ParserRegistry.builtin().require("spectrum.csv"))
    assert report.status == "fail"
    assert report.checks[0].id == "schema"
    assert any("n_points" in error for error in report.checks[0].details["errors"])


def test_out_of_range_intensity_fails_business_rule() -> None:
    output = output_for()
    report = run_qc(output, spec=spec_with_qc(y_range=[0, 100]))
    assert report.status == "fail"
    check = next(item for item in report.checks if item.id == "y_range")
    assert check.status == "fail"
    assert check.details["allowed"] == [0, 100]
    assert run_qc(output, spec=spec_with_qc(y_range=[0, 1000])).status == "pass"


def test_non_monotonic_x_severity_is_configurable() -> None:
    data = b"shift,intensity\n100,1\n300,2\n200,3\n"
    output = output_for(data)
    assert run_qc(output, spec=spec_with_qc(require_peaks="pass")).status == "warn"
    assert run_qc(output, spec=spec_with_qc(require_peaks="pass", x_monotonic="fail")).status == "fail"
    assert run_qc(output, spec=spec_with_qc(require_peaks="pass", x_monotonic="pass")).status == "pass"


def test_missing_peaks_and_min_points() -> None:
    flat = output_for(b"shift,intensity\n1,5\n2,5\n3,5\n")
    assert run_qc(flat, spec=spec_with_qc()).status == "warn"
    assert run_qc(flat, spec=spec_with_qc(require_peaks="fail")).status == "fail"
    assert run_qc(flat, spec=spec_with_qc(require_peaks="pass")).status == "pass"
    assert run_qc(flat, spec=spec_with_qc(min_points=10)).status == "fail"


def test_non_finite_values_fail_even_if_schema_accepts_them() -> None:
    output = output_for()
    output["y_values"][2] = float("nan")
    report = run_qc(output, spec=ParserRegistry.builtin().require("spectrum.csv"))
    check = next(item for item in report.checks if item.id == "finite_values")
    assert check.status == "fail" and check.details["non_finite"] == 1


def test_qc_does_not_mutate_output() -> None:
    output = output_for()
    frozen = copy.deepcopy(output)
    run_qc(output, spec=ParserRegistry.builtin().require("spectrum.csv"))
    assert output == frozen
    assert worst_status([]) == "pass"
    assert worst_status(["pass", "warn", "pass"]) == "warn"
    with pytest.raises(KeyError):
        worst_status(["bogus"])
