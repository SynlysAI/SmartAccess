"""``smartaccess-data`` 命令行。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from smartaccess.cli.data import EXIT_FAIL, EXIT_OK, main

from samples import SPECTRUM_CSV


def test_parsers_list(tmp_path: Path, capsys) -> None:
    assert main(["--workspace", str(tmp_path), "parsers", "--json"]) == EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "parser_list"
    assert payload["parsers"][0]["key"] == "spectrum.csv@1.0.0"
    assert main(["--workspace", str(tmp_path), "parsers"]) == EXIT_OK
    assert "spectrum.csv@1.0.0" in capsys.readouterr().out


def test_ingest_list_parse_verify_round_trip(tmp_path: Path, capsys) -> None:
    source = tmp_path / "incoming" / "spectrum.csv"
    source.parent.mkdir()
    source.write_bytes(SPECTRUM_CSV)

    assert (
        main(
            [
                "--workspace",
                str(tmp_path),
                "ingest",
                str(source),
                "--instrument",
                "inst-01",
                "--sample",
                "S-1",
                "--json",
            ]
        )
        == EXIT_OK
    )
    ingested = json.loads(capsys.readouterr().out)
    assert ingested["ok"] is True and ingested["created"] is True
    asset_id = ingested["asset_id"]

    again = main(
        ["--workspace", str(tmp_path), "ingest", str(source), "--instrument", "inst-01", "--json"]
    )
    assert again == EXIT_OK
    assert json.loads(capsys.readouterr().out)["created"] is True  # 不同资产 ID（无会话路径）

    assert main(["--workspace", str(tmp_path), "list", "--instrument", "inst-01", "--json"]) == EXIT_OK
    listed = json.loads(capsys.readouterr().out)
    assert listed["total"] == 2

    assert main(["--workspace", str(tmp_path), "parse", asset_id, "--json"]) == EXIT_OK
    parsed = json.loads(capsys.readouterr().out)
    assert parsed["ok"] is True and parsed["qc"]["status"] == "pass"
    assert parsed["output"]["n_points"] == 5 and len(parsed["output"]["peaks"]) == 1

    assert main(["--workspace", str(tmp_path), "parse", asset_id, "--json", "--no-output"]) == EXIT_OK
    summary = json.loads(capsys.readouterr().out)
    assert "output" not in summary and summary["created"] is False

    assert main(["--workspace", str(tmp_path), "parse", asset_id]) == EXIT_OK
    assert "cached" in capsys.readouterr().out

    assert main(["--workspace", str(tmp_path), "verify", "--json"]) == EXIT_OK
    assert json.loads(capsys.readouterr().out)["ok"] is True

    # 原始对象在 data_assets/sha256/<ab>/<digest>
    tampered = tmp_path / "data_assets" / "sha256" / ingested["sha256"][:2] / ingested["sha256"]
    tampered.chmod(0o644)
    tampered.write_bytes(b"broken")
    assert main(["--workspace", str(tmp_path), "verify", "--json"]) == EXIT_FAIL
    broken = json.loads(capsys.readouterr().out)
    assert broken["ok"] is False and len(broken["broken"]) == 1
    assert main(["--workspace", str(tmp_path), "parse", asset_id, "--json"]) == EXIT_FAIL
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "digest_mismatch"


def test_cli_errors(tmp_path: Path, capsys) -> None:
    assert main(["--workspace", str(tmp_path), "parse", "asset_0000000000000099", "--json"]) == EXIT_FAIL
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "asset_not_found"
    assert main(["--workspace", str(tmp_path), "parse", "asset_0000000000000099"]) == EXIT_FAIL
    assert "asset_not_found" in capsys.readouterr().err
    with pytest.raises(SystemExit) as excinfo:
        main(["--workspace", str(tmp_path), "ingest", str(tmp_path / "x.csv")])
    assert excinfo.value.code == 2
