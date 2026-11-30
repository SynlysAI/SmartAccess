"""M2 端到端：运行产物 → list_data_assets → parse_data_asset（自动入库）→ QC → 复用。

走的是真实编排器 + stub 自动化，CSV 像仪器上位机那样落在运行目录里。
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.domain.run_session import RunSessionStatus
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import AnchorsContract, ExecutionGrant, load_yaml_contract
from smartaccess.station.grant import issue_grant
from smartaccess.station.mcp_tools import StationToolError, StationToolset

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "docs/contracts/examples"
SECRET = "unit-test-grant-secret"
CALC = "通用-演示环境-Windows计算器-01"
NOW = datetime(2026, 11, 30, 9, 30, tzinfo=timezone(timedelta(hours=8)))

SPECTRUM_CSV = (
    "# Sample: S-20261130-03\n"
    "Raman Shift,Intensity\n"
    "100.0,10\n"
    "300.0,500\n"
    "500.0,12\n"
).encode("utf-8")


class Station:
    def __init__(self, tmp_path: Path, *, with_lab_parser: bool = False) -> None:
        self.tmp_path = tmp_path
        if with_lab_parser:
            _install_lab_parser(tmp_path)
        self.facade = build_runtime_facade(
            AppSettings(workspace_dir=tmp_path, ocr_mode="stub")
        )
        base = EXAMPLES / "windows_calculator"
        anchors = load_yaml_contract(base / "anchors.yaml", AnchorsContract)
        self.facade.save_instrument(anchors)
        cap_dir = tmp_path / "anchors" / anchors.profile_id
        cap_dir.mkdir(parents=True, exist_ok=True)
        (cap_dir / "instrument_capability.yaml").write_bytes(
            (base / "instrument_capability.yaml").read_bytes()
        )
        self.facade.providers()["automation"]._window_title = "Calculator"
        self.tools = StationToolset(facade=self.facade, grant_secret=SECRET, clock=lambda: NOW)

    def run(self) -> str:
        raw = yaml.safe_load((EXAMPLES / "windows_calculator" / "workflow.yaml").read_text("utf-8"))
        from smartaccess.shared.contracts import WorkflowContract

        workflow = WorkflowContract.model_validate(raw)
        grant = ExecutionGrant.model_validate(
            {
                "grant_id": "grant_data_1",
                "subject": "user:zhangsan",
                "instrument_id": CALC,
                "workflow_revision": workflow.content_revision,
                "parameters": {},
                "scope": ["execute"],
                "issued_at": (NOW - timedelta(minutes=10)).isoformat(),
                "expires_at": (NOW + timedelta(hours=2)).isoformat(),
                "approver": "user:lisi",
            }
        )
        prepared = self.tools.prepare_run(issue_grant(grant, secret=SECRET).model_dump(mode="json"), raw)
        session_id = self.tools.execute_approved_workflow(prepared["run_id"])["session_id"]
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            session = self.facade.get_session(session_id)
            if session is not None and session.status in {
                RunSessionStatus.COMPLETED,
                RunSessionStatus.FAILED,
                RunSessionStatus.CANCELLED,
            }:
                return session_id
            time.sleep(0.05)
        raise AssertionError("session did not finish")


@pytest.fixture
def station(tmp_path: Path) -> Station:
    return Station(tmp_path)


def _entry(listing: dict, relative_path: str) -> dict:
    return next(item for item in listing["assets"] if item["relative_path"] == relative_path)


def test_run_artifact_auto_ingests_parses_and_caches(station: Station, tmp_path: Path) -> None:
    session_id = station.run()
    run_dir = tmp_path / "runs" / session_id
    (run_dir / "data").mkdir(exist_ok=True)
    (run_dir / "data" / "spectrum.csv").write_bytes(SPECTRUM_CSV)

    listing = station.tools.list_data_assets(CALC)
    entry = _entry(listing, "data/spectrum.csv")
    assert entry["ingested"] is False
    assert entry["instrument_id"] == CALC and entry["session_id"] == session_id
    asset_id = entry["asset_id"]

    parsed = station.tools.parse_data_asset(asset_id)
    assert parsed["instrument_id"] == CALC
    assert parsed["run_session_id"] == session_id
    assert parsed["parser"]["key"] == "spectrum.csv@1.0.0"
    assert parsed["parser"]["config_hash"].startswith("sha256:")
    assert parsed["schema_ref"] == "data://schemas/spectrum.v1.json"
    assert parsed["qc"]["status"] == "pass"
    assert parsed["output"]["n_points"] == 3
    assert parsed["output"]["metadata"] == {"Sample": "S-20261130-03"}
    assert [peak["x"] for peak in parsed["output"]["peaks"]] == [300.0]
    assert parsed["raw"]["sha256"] in parsed["provenance"]["raw_path"]
    assert parsed["provenance"]["cached"] is False

    raw_object = tmp_path / parsed["provenance"]["raw_path"]
    assert raw_object.read_bytes() == SPECTRUM_CSV
    assert not raw_object.stat().st_mode & 0o222
    assert Path(parsed["provenance"]["output_path"]).is_file()
    manifests = list((tmp_path / "data_assets" / "manifests").glob("*.yaml"))
    assert [path.stem for path in manifests] == [asset_id]

    listed_again = _entry(station.tools.list_data_assets(CALC), "data/spectrum.csv")
    assert listed_again["ingested"] is True
    assert listed_again["sha256"] == parsed["raw"]["sha256"]
    assert listed_again["qc"] == "pass"
    assert listed_again["derived"] == [
        {
            "parser": "spectrum.csv@1.0.0",
            "config_hash": parsed["parser"]["config_hash"],
            "output_hash": parsed["output_hash"],
            "qc": "pass",
        }
    ]

    cached = station.tools.parse_data_asset(asset_id, "spectrum.csv", "1.0.0")
    assert cached["provenance"]["cached"] is True
    assert cached["output_hash"] == parsed["output_hash"]


def test_parse_errors_through_the_tool_surface(station: Station, tmp_path: Path) -> None:
    session_id = station.run()
    run_dir = tmp_path / "runs" / session_id
    (run_dir / "data").mkdir(exist_ok=True)
    (run_dir / "data" / "broken.csv").write_text("a,b\n1,zzz\n", "utf-8")
    (run_dir / "data" / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    broken = _entry(station.tools.list_data_assets(CALC), "data/broken.csv")
    with pytest.raises(StationToolError) as excinfo:
        station.tools.parse_data_asset(broken["asset_id"])
    assert excinfo.value.code == "PRECONDITION_FAILED"
    assert excinfo.value.details["reason"] == "invalid_number"
    assert excinfo.value.details["value"] == "zzz"
    # 解析失败不阻塞入库：资产仍在账本里
    assert _entry(station.tools.list_data_assets(CALC), "data/broken.csv")["ingested"] is True

    image = _entry(station.tools.list_data_assets(CALC), "data/shot.png")
    with pytest.raises(StationToolError) as excinfo:
        station.tools.parse_data_asset(image["asset_id"])
    assert excinfo.value.code == "UNAVAILABLE"
    assert excinfo.value.details["reason"] == "no_parser_for_format"
    assert "spectrum.csv@1.0.0" in excinfo.value.details["available"]

    with pytest.raises(StationToolError) as excinfo:
        station.tools.parse_data_asset(broken["asset_id"], "spectrum.csv", "9.9.9")
    assert excinfo.value.code == "INVALID_ARGUMENT"
    assert excinfo.value.details["available"] == ["spectrum.csv@1.0.0"]
    with pytest.raises(StationToolError) as excinfo:
        station.tools.parse_data_asset(broken["asset_id"], "Spectrum.csv")
    assert excinfo.value.code == "INVALID_ARGUMENT"


def test_capability_data_product_selects_parser(tmp_path: Path) -> None:
    """能力描述里的 data_products[].parser 优先于按扩展名的默认选择。"""

    tmp_lab = Station(tmp_path, with_lab_parser=True)
    session_id = tmp_lab.run()
    run_dir = tmp_path / "runs" / session_id
    (run_dir / "data").mkdir(exist_ok=True)
    (run_dir / "data" / "spectrum.csv").write_bytes(SPECTRUM_CSV)

    capability_path = (
        tmp_path / "anchors" / CALC / "instrument_capability.yaml"
    )
    document = yaml.safe_load(capability_path.read_text("utf-8"))
    document["data_products"] = [
        {
            "id": "spectrum",
            "format": "csv",
            "produced_by": "read_display",
            "parser": "lab.csv@0.1.0",
            "schema_ref": "data://schemas/spectrum.v1.json",
        }
    ]
    capability_path.write_text(yaml.safe_dump(document, allow_unicode=True), "utf-8")
    tmp_lab.tools.reload_capabilities()
    assert tmp_lab.tools._capabilities.errors == {}

    entry = _entry(tmp_lab.tools.list_data_assets(CALC), "data/spectrum.csv")
    parsed = tmp_lab.tools.parse_data_asset(entry["asset_id"])
    assert parsed["parser"]["key"] == "lab.csv@0.1.0"
    assert parsed["output"]["x"]["unit"] == "cm-1"


def _install_lab_parser(tmp_path: Path) -> None:
    from smartaccess.data_intelligence.parser_registry import ParserRegistry, ParserSpec

    base = ParserRegistry.builtin().require("spectrum.csv").model_dump(mode="json", exclude_none=True)
    spec = ParserSpec.model_validate(
        {
            **base,
            "id": "lab.csv",
            "version": "0.1.0",
            "config": {**base["config"], "x_unit": "cm-1", "x_column": "Raman Shift", "y_column": "Intensity"},
        }
    )
    ParserRegistry.builtin().install(tmp_path / "parsers", spec)
