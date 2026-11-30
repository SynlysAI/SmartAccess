"""M2-3：通用 CSV 光谱引擎。"""

from __future__ import annotations

import math

import pytest

from smartaccess.data_intelligence.parsers import ParseError, engine_for
from smartaccess.data_intelligence.parsers.spectrum_csv import (
    SCHEMA_REF,
    PeakConfig,
    SpectrumCsvConfig,
    SpectrumOutput,
    find_peaks,
    parse_spectrum_csv,
)
from smartaccess.shared.contracts import compute_revision

TYPICAL = (
    "# Sample: S-20261130-03\n"
    "# Laser = 532 nm\n"
    "# ignored comment without separator\n"
    "Raman Shift,Intensity\n"
    "100.0,10\n"
    "200.0,50\n"
    "300.0,500\n"
    "400.0,60\n"
    "500.0,12\n"
).encode("utf-8")


def test_parses_metadata_header_and_points() -> None:
    output = parse_spectrum_csv(TYPICAL, SpectrumCsvConfig(x_unit="cm-1", y_unit="counts"))
    assert output["schema_ref"] == SCHEMA_REF
    assert output["kind"] == "spectrum"
    assert output["n_points"] == 5
    assert output["metadata"] == {"Sample": "S-20261130-03", "Laser": "532 nm"}
    assert output["x"] == {"name": "Raman Shift", "unit": "cm-1", "min": 100.0, "max": 500.0}
    assert output["y"]["name"] == "Intensity"
    assert output["y"]["mean"] == pytest.approx((10 + 50 + 500 + 60 + 12) / 5)
    assert output["x_values"] == [100.0, 200.0, 300.0, 400.0, 500.0]
    assert output["y_values"] == [10.0, 50.0, 500.0, 60.0, 12.0]
    assert [column["name"] for column in output["columns"]] == ["Raman Shift", "Intensity"]
    assert output["peaks"] == [
        # 突出度 = 峰高 − max(左侧最低 10, 右侧最低 12)
        {"index": 2, "x": 300.0, "y": 500.0, "prominence": pytest.approx(488.0)}
    ]
    # 引擎输出补上 parser / config_hash 后必须过输出模型校验
    SpectrumOutput.model_validate({**output, "parser": "spectrum.csv@1.0.0", "config_hash": "sha256:" + "0" * 64})


def test_column_names_units_and_decimal_comma() -> None:
    data = "shift;counts\n100,5;1,5\n200;2\n".encode("utf-8")
    config = SpectrumCsvConfig(delimiter=";", decimal=",", x_column="SHIFT", y_column="Counts")
    output = parse_spectrum_csv(data, config)
    assert output["x_values"] == [100.5, 200.0]
    assert output["y_values"] == [1.5, 2.0]
    assert output["x"]["name"] == "shift" and output["y"]["name"] == "counts"


def test_headerless_and_preamble_skip() -> None:
    headerless = parse_spectrum_csv(b"1,2\n3,4\n", SpectrumCsvConfig(has_header=False))
    assert headerless["x"]["name"] == "x" and headerless["y"]["name"] == "y"
    assert headerless["x_values"] == [1.0, 3.0]
    preamble = parse_spectrum_csv(
        b"instrument,renishaw\noperator,zhang\nshift,intensity\n1,2\n", SpectrumCsvConfig(header_line=2)
    )
    assert preamble["x"]["name"] == "shift"
    assert preamble["n_points"] == 1


@pytest.mark.parametrize(
    ("data", "code", "detail"),
    [
        (b"wavelength,intensity\n1,2\n", "missing_column", "available"),
        (b"shift,intensity\n1,abc\n", "invalid_number", "value"),
        (b"shift,intensity\n1,nan\n", "invalid_number", "value"),
        (b"shift,intensity\n1,inf\n", "invalid_number", "value"),
        (b"shift,intensity\n1\n", "invalid_number", "cells"),
        (b"# only metadata\n", "empty_dataset", None),
        (b"\xff\xfe\x00", "invalid_encoding", "encoding"),
    ],
)
def test_hard_errors_are_structured(data: bytes, code: str, detail: str | None) -> None:
    with pytest.raises(ParseError) as excinfo:
        parse_spectrum_csv(data, SpectrumCsvConfig(x_column="shift", y_column="intensity"))
    assert excinfo.value.code == code
    if detail is not None:
        assert detail in excinfo.value.details
    if code == "invalid_number" and "value" in excinfo.value.details:
        assert excinfo.value.details["line"] == 2
        assert excinfo.value.details["column"] == "intensity"


def test_same_column_for_x_and_y_is_rejected() -> None:
    with pytest.raises(ParseError) as excinfo:
        parse_spectrum_csv(b"a,b\n1,2\n", SpectrumCsvConfig(x_column="a", y_column="a"))
    assert excinfo.value.code == "missing_column"


def test_output_is_deterministic_and_config_hash_stable() -> None:
    first = parse_spectrum_csv(TYPICAL, SpectrumCsvConfig())
    second = parse_spectrum_csv(TYPICAL, SpectrumCsvConfig())
    assert first == second
    assert compute_revision(first, domain="data_output") == compute_revision(second, domain="data_output")
    engine = engine_for("spectrum_csv")
    assert engine.config_model is SpectrumCsvConfig


def test_peak_detection_on_synthetic_gaussian() -> None:
    xs = [float(i) for i in range(0, 1001)]
    ys = [100.0 * math.exp(-((x - 520.0) ** 2) / (2 * 15.0**2)) + 10.0 for x in xs]
    peaks = find_peaks(xs, ys, PeakConfig(min_prominence=0.05, min_height=0.1))
    assert len(peaks) == 1
    assert peaks[0].index == 520
    assert peaks[0].prominence == pytest.approx(100.0, rel=1e-6)
    assert find_peaks(xs, ys, PeakConfig(enabled=False)) == []
    assert find_peaks([1.0, 2.0, 3.0], [5.0, 5.0, 5.0], PeakConfig()) == []
    assert find_peaks([1.0, 2.0], [1.0, 2.0], PeakConfig()) == []
