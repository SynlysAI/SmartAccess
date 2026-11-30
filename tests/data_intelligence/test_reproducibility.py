"""可复现性基线：样例光谱的 output_hash 跨平台 / 跨版本必须恒定。

这是 ``smartaccess-data reparse --all --verify`` 作为 CI 步骤的「金标准」：
任何让哈希变化的改动（浮点格式、峰算法、JSON 序列化）都会在这里被拦住，
必须同步升 parser 版本并更新 golden，而不是悄悄改掉 1.0.0 的语义。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from smartaccess.cli.data import EXIT_FAIL, EXIT_OK, main
from smartaccess.data_intelligence.service import DataIntelligenceService

REPO_ROOT = Path(__file__).resolve().parents[2]
PARSER_DIR = REPO_ROOT / "docs/contracts/examples/parsers/spectrum.csv/1.0.0"
SAMPLE = PARSER_DIR / "samples" / "raman_shift_demo.csv"
GOLDEN = PARSER_DIR / "golden" / "raman_shift_demo.json"


def test_sample_output_hash_matches_the_golden_file(tmp_path: Path) -> None:
    golden = json.loads(GOLDEN.read_text("utf-8"))
    assert hashlib.sha256(SAMPLE.read_bytes()).hexdigest() == golden["raw_sha256"]
    service = DataIntelligenceService(tmp_path)
    ingested = service.ingest_file(SAMPLE, instrument_id="demo", asset_id="asset_00000000000000d3")
    result = service.parse(ingested.manifest.asset_id)
    assert result.ok, result.error
    assert result.parser == golden["parser"]
    assert result.config_hash == golden["config_hash"]
    assert result.schema_ref == golden["schema_ref"]
    assert result.output_hash == golden["output_hash"]
    assert result.qc is not None and result.qc.status == golden["qc_status"]
    assert result.output is not None and result.output["n_points"] == golden["n_points"]
    assert [
        {"index": peak["index"], "x": peak["x"], "y": peak["y"]}
        for peak in result.output["peaks"]
    ] == golden["peaks"]
    assert result.output["metadata"]["Sample"] == "S-20261130-03"
    assert service.reparse_all().ok


def test_cli_reparse_all_verify_as_a_ci_step(tmp_path: Path, capsys) -> None:
    def run(*args: str) -> tuple[int, dict]:
        code = main(["--workspace", str(tmp_path), *args, "--json"])
        return code, json.loads(capsys.readouterr().out)

    code, ingested = run("ingest", str(SAMPLE), "--instrument", "demo")
    assert code == EXIT_OK
    code, _ = run("parse", ingested["asset_id"])
    assert code == EXIT_OK

    code, report = run("reparse", "--all", "--verify")
    assert code == EXIT_OK
    assert report["ok"] is True and report["matched"] == 1 and report["raw_broken"] == []
    golden = json.loads(GOLDEN.read_text("utf-8"))
    assert report["items"][0]["actual_output_hash"] == golden["output_hash"]

    output = tmp_path / "data_assets" / "derived" / ingested["asset_id"]
    (next(output.rglob("output.json"))).write_text("{}\n", "utf-8")
    code, report = run("reparse", "--all", "--verify")
    assert code == EXIT_FAIL and report["mismatched"] == 1

    code, report = run("reparse", "--all", "--verify", "--repair")
    assert code == EXIT_OK and report["repaired"] == 1
    code, _ = run("reparse", "--all", "--verify")
    assert code == EXIT_OK

    with pytest.raises(SystemExit) as excinfo:
        main(["--workspace", str(tmp_path), "reparse"])
    assert excinfo.value.code == 2
