"""M3-8：parser golden 集加载——工作区目录遮蔽仓库样例、越界 / 缺样例拒绝、元数据不参与比对。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from smartaccess.data_intelligence.golden import GoldenError, load_goldens
from smartaccess.data_intelligence.parser_registry import ParserRegistry

SPEC = ParserRegistry.builtin().get("spectrum.csv", "1.0.0")
REPO_ROOT = Path(__file__).resolve().parents[2]


def _golden(version_dir: Path, name: str, **overrides) -> Path:
    sample = version_dir / "samples" / f"{name}.csv"
    sample.parent.mkdir(parents=True, exist_ok=True)
    sample.write_text("Raman Shift;Intensity\n200.0;1.0\n220.0;2.0\n", encoding="utf-8")
    payload = {
        "sample": f"samples/{name}.csv",
        "raw_sha256": hashlib.sha256(sample.read_bytes()).hexdigest(),
        "qc_status": "pass",
        "n_points": 2,
        "parser": "spectrum.csv@1.0.0",
        "config_hash": "sha256:whatever",
        "output_hash": "sha256:whatever",
    }
    payload.update(overrides)
    golden_dir = version_dir / "golden"
    golden_dir.mkdir(parents=True, exist_ok=True)
    path = golden_dir / f"{name}.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_workspace_version_shadows_the_bundled_golden(tmp_path: Path) -> None:
    assert [g.case_id for g in load_goldens(SPEC, workspace_dir=None)] == ["raman_shift_demo"]
    version_dir = tmp_path / "parsers" / SPEC.id / SPEC.version
    _golden(version_dir, "station_only")
    loaded = load_goldens(SPEC, workspace_dir=tmp_path)
    assert [g.case_id for g in loaded] == ["station_only"]
    assert loaded[0].sample_intact(loaded[0].sample.read_bytes())
    assert loaded[0].pinned == {"n_points": 2}


def test_golden_pointing_outside_the_version_dir_is_rejected(tmp_path: Path) -> None:
    version_dir = tmp_path / "parsers" / SPEC.id / SPEC.version
    _golden(version_dir, "escape", sample="../../../etc/passwd", raw_sha256="0" * 64)
    with pytest.raises(GoldenError, match="outside the version directory"):
        load_goldens(SPEC, workspace_dir=tmp_path)


def test_golden_with_missing_sample_or_fields_is_rejected(tmp_path: Path) -> None:
    version_dir = tmp_path / "parsers" / SPEC.id / SPEC.version
    _golden(version_dir, "ghost", raw_sha256="0" * 64)
    (version_dir / "samples" / "ghost.csv").unlink()
    with pytest.raises(GoldenError, match="sample is missing"):
        load_goldens(SPEC, workspace_dir=tmp_path)
    (version_dir / "golden" / "ghost.json").write_text(json.dumps({"sample": "x"}), encoding="utf-8")
    with pytest.raises(GoldenError, match="needs sample, raw_sha256 and qc_status"):
        load_goldens(SPEC, workspace_dir=tmp_path)


def test_mismatches_only_look_at_pinned_fields_and_qc_status(tmp_path: Path) -> None:
    version_dir = tmp_path / "parsers" / SPEC.id / SPEC.version
    _golden(version_dir, "pins", peaks=[{"index": 1, "x": 2.0, "y": 3.0}])
    golden = load_goldens(SPEC, workspace_dir=tmp_path)[0]
    output = {
        "n_points": 2,
        "peaks": [{"index": 1, "x": 2.0, "y": 3.0}],
        "parser": "spectrum.csv@1.0.1",  # 元数据：不比对
        "config_hash": "sha256:different",
        "output_hash": "sha256:different",
    }
    assert golden.mismatches(output, "pass") == []
    assert golden.mismatches({**output, "n_points": 3}, "pass") == [
        "n_points: 3 != 2"
    ]
    assert golden.mismatches(output, "warn") == ["qc_status: 'warn' != 'pass'"]
