"""通用两列光谱 CSV 引擎（``kind: spectrum_csv``）。

适用于拉曼位移 / 波长 / 电压 对 强度 的两列文本导出，仪器只是元数据：

```text
# Sample: S-20261130-03
# Laser: 532 nm
Raman Shift,Intensity
100.12,1234.5
...
```

规则：

- ``#`` 开头的行是元数据（``key: value`` 或 ``key = value``），不参与数值解析；
- 第一条非注释行是表头（``has_header: false`` 时按位置取前两列）；
- 列按名字（大小写不敏感）或位置选择；缺列、非数值、非有限值、空数据集都是硬错误；
- 峰检测是确定性的严格局部极大 + 相对突出度阈值，同一输入永远得到同一结果。

输出是列式 JSON（``x_values`` / ``y_values``），摘要与峰另存；所有浮点保留文件原值，不做四舍五入。
"""

from __future__ import annotations

import csv
import io
import math
from typing import Any, Literal

from pydantic import Field, model_validator

from smartaccess.shared.contracts.base import FlexibleContractModel

from .base import Engine, ParseError, QcCheck

KIND = "spectrum_csv"
SCHEMA_REF = "data://schemas/spectrum.v1.json"


class PeakConfig(FlexibleContractModel):
    """峰检测参数；阈值都是相对于 y 范围的比例。"""

    enabled: bool = True
    min_prominence: float = Field(default=0.05, ge=0, le=1)
    min_height: float = Field(default=0.1, ge=0, le=1)
    max_peaks: int = Field(default=20, ge=1, le=1000)


class QcConfig(FlexibleContractModel):
    """该 parser 自带的数据质量规则；QC 闸门据此判定。"""

    min_points: int = Field(default=2, ge=1)
    y_range: list[float] | None = Field(default=None, min_length=2, max_length=2)
    x_monotonic: Literal["pass", "warn", "fail"] = "warn"
    require_peaks: Literal["pass", "warn", "fail"] = "warn"

    @model_validator(mode="after")
    def _range_order(self) -> "QcConfig":
        if self.y_range is not None and self.y_range[0] > self.y_range[1]:
            raise ValueError("qc.y_range min must not exceed max")
        return self


class SpectrumCsvConfig(FlexibleContractModel):
    """``spectrum_csv`` 的全部参数。"""

    delimiter: str = Field(default=",", min_length=1, max_length=1)
    encoding: str = "utf-8"
    comment_prefix: str | None = "#"
    has_header: bool = True
    # 表头行在「非注释、非空行」里的序号；之前的行视为前言跳过。None 表示第一条。
    header_line: int | None = Field(default=None, ge=0)
    x_column: str | None = None
    y_column: str | None = None
    x_unit: str | None = None
    y_unit: str | None = None
    decimal: Literal[".", ","] = "."
    peaks: PeakConfig = Field(default_factory=PeakConfig)
    qc: QcConfig = Field(default_factory=QcConfig)

    @model_validator(mode="after")
    def _columns_pair(self) -> "SpectrumCsvConfig":
        """列名要么都给（按名取），要么都不给（按位置取前两列）。"""

        if (self.x_column is None) != (self.y_column is None):
            raise ValueError("x_column and y_column must be given together")
        if not self.has_header and self.header_line is not None:
            raise ValueError("header_line is only meaningful with has_header=true")
        return self


class ColumnSpec(FlexibleContractModel):
    """输出列描述。"""

    name: str
    unit: str | None = None
    dtype: Literal["float64"] = "float64"


class AxisStats(FlexibleContractModel):
    """一列数值的摘要。"""

    name: str
    unit: str | None = None
    min: float
    max: float


class YAxisStats(AxisStats):
    """强度列多一个均值。"""

    mean: float


class Peak(FlexibleContractModel):
    """一个检测到的峰。"""

    index: int = Field(ge=0)
    x: float
    y: float
    prominence: float


class SpectrumOutput(FlexibleContractModel):
    """``spectrum_csv`` 的输出结构；它的 JSON Schema 发布到 ``data://schemas/spectrum.v1.json``。"""

    schema_ref: str
    kind: Literal["spectrum"]
    n_points: int = Field(ge=0)
    x: AxisStats
    y: YAxisStats
    columns: list[ColumnSpec]
    x_values: list[float]
    y_values: list[float]
    peaks: list[Peak]
    metadata: dict[str, str]
    parser: str
    config_hash: str

    @model_validator(mode="after")
    def _shape(self) -> "SpectrumOutput":
        if len(self.x_values) != self.n_points or len(self.y_values) != self.n_points:
            raise ValueError("x_values / y_values length must equal n_points")
        return self


def _number(raw: str, *, decimal: str, line: int, column: str) -> float:
    text = raw.strip()
    if decimal == "," and "." not in text:
        text = text.replace(",", ".")
    try:
        value = float(text)
    except ValueError as exc:
        raise ParseError(
            "invalid_number",
            f"line {line}: column {column!r} is not a number: {raw!r}",
            {"line": line, "column": column, "value": raw},
        ) from exc
    if not math.isfinite(value):
        raise ParseError(
            "invalid_number",
            f"line {line}: column {column!r} is not finite: {raw!r}",
            {"line": line, "column": column, "value": raw},
        )
    return value


def _column_index(header: list[str] | None, name: str | None, position: int, label: str) -> int:
    if name is None:
        if header is not None and position >= len(header):
            raise ParseError(
                "missing_column",
                f"expected at least {position + 1} columns, got {len(header)}",
                {"column": label, "available": header},
            )
        return position
    if header is None:
        raise ParseError("missing_column", "file has no header row to match column names")
    for index, candidate in enumerate(header):
        if candidate.strip().lower() == name.strip().lower():
            return index
    raise ParseError(
        "missing_column",
        f"column {name!r} not found",
        {"column": name, "available": header},
    )


def _prominence(ys: list[float], index: int) -> float:
    """标准突出度：向两侧走到出现更高点为止，取两侧最低点的较高者。"""

    height = ys[index]
    left_min = height
    cursor = index - 1
    while cursor >= 0 and ys[cursor] <= height:
        left_min = min(left_min, ys[cursor])
        cursor -= 1
    right_min = height
    cursor = index + 1
    while cursor < len(ys) and ys[cursor] <= height:
        right_min = min(right_min, ys[cursor])
        cursor += 1
    return height - max(left_min, right_min)


def find_peaks(xs: list[float], ys: list[float], config: PeakConfig) -> list[Peak]:
    """确定性峰检测：严格局部极大、相对高度与突出度阈值、按强度截取。"""

    count = len(ys)
    if not config.enabled or count < 3:
        return []
    low, high = min(ys), max(ys)
    span = high - low
    if span <= 0:
        return []
    candidates: list[tuple[int, float]] = []
    for index in range(1, count - 1):
        value = ys[index]
        if not (value > ys[index - 1] and value >= ys[index + 1]):
            continue
        if value < low + config.min_height * span:
            continue
        prominence = _prominence(ys, index)
        if prominence >= config.min_prominence * span:
            candidates.append((index, prominence))
    candidates.sort(key=lambda item: (-ys[item[0]], item[0]))
    chosen = sorted(candidates[: config.max_peaks])
    return [
        Peak(index=index, x=xs[index], y=ys[index], prominence=prominence)
        for index, prominence in chosen
    ]


def qc_rules(config: SpectrumCsvConfig, output: SpectrumOutput) -> list[QcCheck]:
    """光谱的业务规则：有限值、点数、强度范围、x 单调、峰存在性。"""

    rules = config.qc
    checks: list[QcCheck] = []

    non_finite = sum(
        1 for value in (*output.x_values, *output.y_values) if not math.isfinite(value)
    )
    checks.append(
        QcCheck(
            "finite_values",
            "pass" if non_finite == 0 else "fail",
            "all values are finite" if non_finite == 0 else f"{non_finite} non-finite values",
            {"non_finite": non_finite},
        )
    )

    checks.append(
        QcCheck(
            "min_points",
            "pass" if output.n_points >= rules.min_points else "fail",
            f"{output.n_points} points (min {rules.min_points})",
            {"n_points": output.n_points, "min_points": rules.min_points},
        )
    )

    if rules.y_range is not None:
        low, high = rules.y_range
        in_range = output.y.min >= low and output.y.max <= high
        checks.append(
            QcCheck(
                "y_range",
                "pass" if in_range else "fail",
                f"intensity within [{low}, {high}]"
                if in_range
                else f"intensity [{output.y.min}, {output.y.max}] outside [{low}, {high}]",
                {"min": output.y.min, "max": output.y.max, "allowed": [low, high]},
            )
        )

    steps = [right - left for left, right in zip(output.x_values, output.x_values[1:])]
    monotonic = bool(steps) and (all(step > 0 for step in steps) or all(step < 0 for step in steps))
    checks.append(
        QcCheck(
            "x_monotonic",
            "pass" if monotonic else rules.x_monotonic,
            "x is strictly monotonic" if monotonic else "x is not strictly monotonic",
            {"non_increasing_steps": sum(1 for step in steps if step <= 0)},
        )
    )

    if config.peaks.enabled:
        checks.append(
            QcCheck(
                "peaks",
                "pass" if output.peaks else rules.require_peaks,
                f"{len(output.peaks)} peak(s) detected" if output.peaks else "no peak detected",
                {"peaks": len(output.peaks)},
            )
        )
    return checks


def parse_spectrum_csv(data: bytes, config: SpectrumCsvConfig) -> dict[str, Any]:
    """把 CSV 字节解析成列式光谱输出（不含 ``parser`` / ``config_hash``，由调用方补）。"""

    try:
        text = data.decode(config.encoding)
    except (LookupError, UnicodeDecodeError) as exc:
        raise ParseError(
            "invalid_encoding", f"cannot decode bytes as {config.encoding}", {"encoding": config.encoding}
        ) from exc

    metadata: dict[str, str] = {}
    header: list[str] | None = None
    header_names: list[str] = []
    rows: list[tuple[int, list[str]]] = []
    non_comment_index = 0
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=config.delimiter)
    for physical_line, row in enumerate(reader, start=1):
        if not row or all(not cell.strip() for cell in row):
            continue
        first = row[0].strip()
        if config.comment_prefix and first.startswith(config.comment_prefix):
            body = first[len(config.comment_prefix) :].strip()
            for separator in (":", "="):
                if separator in body:
                    key, value = body.split(separator, 1)
                    metadata[key.strip()] = value.strip()
                    break
            continue
        if header is None and config.has_header:
            if config.header_line is None or non_comment_index == config.header_line:
                header_names = [cell.strip() for cell in row]
                header = header_names
            non_comment_index += 1
            continue
        rows.append((physical_line, row))

    if not rows:
        raise ParseError("empty_dataset", "file contains no data rows")

    x_index = _column_index(header, config.x_column, 0, config.x_column or "x")
    y_index = _column_index(header, config.y_column, 1, config.y_column or "y")
    if x_index == y_index:
        raise ParseError("missing_column", "x and y resolve to the same column")

    x_name = header_names[x_index] if header_names else (config.x_column or "x")
    y_name = header_names[y_index] if header_names else (config.y_column or "y")
    xs: list[float] = []
    ys: list[float] = []
    for physical_line, row in rows:
        if max(x_index, y_index) >= len(row):
            raise ParseError(
                "invalid_number",
                f"line {physical_line}: expected at least {max(x_index, y_index) + 1} cells, got {len(row)}",
                {"line": physical_line, "cells": len(row)},
            )
        xs.append(_number(row[x_index], decimal=config.decimal, line=physical_line, column=x_name))
        ys.append(_number(row[y_index], decimal=config.decimal, line=physical_line, column=y_name))

    return {
        "schema_ref": SCHEMA_REF,
        "kind": "spectrum",
        "n_points": len(xs),
        "x": {
            "name": x_name,
            "unit": config.x_unit,
            "min": min(xs),
            "max": max(xs),
        },
        "y": {
            "name": y_name,
            "unit": config.y_unit,
            "min": min(ys),
            "max": max(ys),
            "mean": math.fsum(ys) / len(ys),
        },
        "columns": [
            ColumnSpec(name=x_name, unit=config.x_unit).model_dump(),
            ColumnSpec(name=y_name, unit=config.y_unit).model_dump(),
        ],
        "x_values": xs,
        "y_values": ys,
        "peaks": [peak.model_dump() for peak in find_peaks(xs, ys, config.peaks)],
        "metadata": metadata,
    }


engine = Engine(
    kind=KIND,
    config_model=SpectrumCsvConfig,
    output_model=SpectrumOutput,
    schema_ref=SCHEMA_REF,
    parse=parse_spectrum_csv,
    qc_rules=qc_rules,
)
