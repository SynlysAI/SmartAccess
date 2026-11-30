"""M2-1…M2-4：入库 → 解析 → QC → 回写 manifest 的端到端服务。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from smartaccess.data_intelligence.manifest import DataAssetError, run_artifact_asset_id
from smartaccess.data_intelligence.parser_registry import ParserError, ParserRegistry, ParserSpec
from smartaccess.data_intelligence.service import DataIntelligenceService
from smartaccess.shared.contracts import compute_revision

from samples import SPECTRUM_CSV


def test_ingest_requires_file_and_instrument(
    service: DataIntelligenceService, spectrum_file: Path
) -> None:
    with pytest.raises(DataAssetError) as excinfo:
        service.ingest_file(spectrum_file / "missing.csv", instrument_id="inst")
    assert excinfo.value.code == "file_not_found"
    with pytest.raises(DataAssetError) as excinfo:
        service.ingest_file(spectrum_file, instrument_id="  ")
    assert excinfo.value.code == "instrument_required"
    assert service.list_manifests() == []


def test_ingest_writes_manifest_and_is_idempotent(
    service: DataIntelligenceService, spectrum_file: Path, tmp_path: Path
) -> None:
    first = service.ingest_file(
        spectrum_file,
        instrument_id="inst-01",
        run_session_id="run_20261130_0007",
        relative_path="data/spectrum.csv",
        sample_id="S-20261130-03",
        experiment_id="exp-7",
    )
    assert first.created is True
    manifest = first.manifest
    assert manifest.asset_id == run_artifact_asset_id("run_20261130_0007", "data/spectrum.csv")
    assert manifest.format == "csv"
    assert manifest.raw.original_name == "spectrum.csv"
    assert manifest.raw.bytes == len(SPECTRUM_CSV)
    assert (tmp_path / manifest.raw.path).is_file()
    assert manifest.source is not None and manifest.source.run_session_id == "run_20261130_0007"
    assert manifest.worst_qc() is None
    stored = service.get_manifest(manifest.asset_id)
    assert stored == manifest
    assert service.list_manifests("inst-01") == [manifest]
    assert service.list_manifests("other") == []

    # 同内容、同确定性 ID：从别的路径再入库也不产生新资产
    copy = spectrum_file.with_name("copy.csv")
    copy.write_bytes(SPECTRUM_CSV)
    again = service.ingest_file(
        copy, instrument_id="inst-01", run_session_id="run_20261130_0007", relative_path="data/spectrum.csv"
    )
    assert again.created is False and again.manifest == manifest


def test_same_asset_id_with_different_content_is_a_conflict(
    service: DataIntelligenceService, tmp_path: Path
) -> None:
    path = tmp_path / "a.csv"
    path.write_bytes(b"x,y\n1,2\n")
    service.ingest_file(path, instrument_id="inst", asset_id="asset_0000000000000001")
    path.write_bytes(b"x,y\n3,4\n")
    with pytest.raises(DataAssetError) as excinfo:
        service.ingest_file(path, instrument_id="inst", asset_id="asset_0000000000000001")
    assert excinfo.value.code == "asset_conflict"


def test_parse_end_to_end_and_cached_reparse(
    service: DataIntelligenceService, spectrum_file: Path, tmp_path: Path
) -> None:
    ingested = service.ingest_file(
        spectrum_file,
        instrument_id="inst-01",
        run_session_id="run_20261130_0007",
        relative_path="data/spectrum.csv",
    )
    asset_id = ingested.manifest.asset_id
    result = service.parse(asset_id)
    assert result.ok is True and result.created is True
    assert result.parser == "spectrum.csv@1.0.0"
    assert result.schema_ref == "data://schemas/spectrum.v1.json"
    assert result.qc is not None and result.qc.status == "pass"
    assert result.output is not None and result.output["n_points"] == 5
    assert result.output["metadata"]["Sample"] == "S-20261130-03"
    assert result.output_hash == compute_revision(result.output, domain="data_output")

    assert result.output_path is not None and result.output_path.name == "output.json"
    qc_path = result.output_path.parent / "qc.json"
    assert json.loads(qc_path.read_text("utf-8"))["status"] == "pass"

    manifest = service.get_manifest(asset_id)
    assert manifest is not None and len(manifest.derived) == 1
    derived = manifest.derived[0]
    assert derived.parser == "spectrum.csv@1.0.0"
    assert derived.output_hash == result.output_hash
    assert derived.qc.status == "pass"
    assert (tmp_path / derived.output_path) == result.output_path
    assert manifest.worst_qc() == "pass"
    assert all(item.ok for item in service.verify_raw())

    cached = service.parse(asset_id)
    assert cached.ok is True and cached.created is False
    assert cached.output_hash == result.output_hash
    assert len(service.get_manifest(asset_id).derived) == 1

    # 有人改了输出文件：哈希对不上就重算，结果仍可复现
    result.output_path.write_text("{}\n", "utf-8")
    rebuilt = service.parse(asset_id)
    assert rebuilt.created is True and rebuilt.output_hash == result.output_hash


def test_parse_errors_are_structured_and_do_not_block_the_asset(
    service: DataIntelligenceService, tmp_path: Path
) -> None:
    bad = tmp_path / "bad.csv"
    bad.write_text("wavelength,intensity\n1,abc\n", "utf-8")
    ingested = service.ingest_file(bad, instrument_id="inst", asset_id="asset_0000000000000002")
    result = service.parse(ingested.manifest.asset_id)
    assert result.ok is False
    assert result.error["code"] == "invalid_number"
    assert result.error["details"] == {"line": 2, "column": "intensity", "value": "abc"}
    assert result.parser == "spectrum.csv@1.0.0"
    manifest = service.get_manifest(ingested.manifest.asset_id)
    assert manifest is not None and manifest.derived == []
    assert [item.asset_id for item in service.list_manifests()] == [ingested.manifest.asset_id]

    # 显式列名的 parser 版本：缺列是结构化错误，资产照样留在账本里
    registry = ParserRegistry.builtin()
    base = registry.require("spectrum.csv").model_dump(mode="json", exclude_none=True)
    registry.register(
        ParserSpec.model_validate(
            {
                **base,
                "id": "lab.csv",
                "config": {**base["config"], "x_column": "Raman Shift", "y_column": "Intensity"},
            }
        )
    )
    tuned = DataIntelligenceService(tmp_path, registry=registry)
    missing = tuned.parse(ingested.manifest.asset_id, parser_id="lab.csv")
    assert missing.ok is False and missing.error["code"] == "missing_column"
    assert missing.error["details"]["available"] == ["wavelength", "intensity"]

    with pytest.raises(DataAssetError) as excinfo:
        service.parse("asset_0000000000000099")
    assert excinfo.value.code == "asset_not_found"
    with pytest.raises(ParserError) as excinfo:
        service.parse(ingested.manifest.asset_id, parser_id="raman.spc")
    assert excinfo.value.code == "unknown_parser"


def test_unsupported_format_needs_explicit_parser(
    service: DataIntelligenceService, tmp_path: Path
) -> None:
    image = tmp_path / "shot.png"
    image.write_bytes(b"\x89PNG\r\n")
    ingested = service.ingest_file(image, instrument_id="inst")
    with pytest.raises(ParserError) as excinfo:
        service.parse(ingested.manifest.asset_id)
    assert excinfo.value.code == "no_parser_for_format"


def test_tampered_raw_object_is_reported(
    service: DataIntelligenceService, spectrum_file: Path, tmp_path: Path
) -> None:
    ingested = service.ingest_file(spectrum_file, instrument_id="inst")
    obj = tmp_path / ingested.manifest.raw.path
    obj.chmod(0o644)
    obj.write_bytes(b"tampered")
    result = service.parse(ingested.manifest.asset_id)
    assert result.ok is False and result.error["code"] == "digest_mismatch"
    broken = [item for item in service.verify_raw() if not item.ok]
    assert len(broken) == 1 and broken[0].sha256 == ingested.manifest.raw.sha256


def test_publish_schemas_is_idempotent(service: DataIntelligenceService, tmp_path: Path) -> None:
    published = service.publish_schemas()
    assert [path.name for path in published] == ["spectrum.v1.json"]
    document = json.loads((tmp_path / "data_assets" / "schemas" / "spectrum.v1.json").read_text("utf-8"))
    assert document["$id"] == "data://schemas/spectrum.v1.json"
    assert document["properties"]["peaks"]["type"] == "array"
    assert service.publish_schemas() == []


def test_workspace_installed_parser_versions_are_visible(
    tmp_path: Path, spectrum_file: Path
) -> None:
    registry = ParserRegistry.builtin()
    spec = ParserSpec.model_validate(
        {
            **registry.require("spectrum.csv").model_dump(mode="json", exclude_none=True),
            "id": "raman.csv",
            "version": "0.1.0",
            "config": {
                **registry.require("spectrum.csv").config,
                "x_column": "Raman Shift",
                "y_column": "Intensity",
                "x_unit": "cm-1",
            },
        }
    )
    registry.install(tmp_path / "parsers", spec)
    service = DataIntelligenceService(tmp_path)
    ingested = service.ingest_file(spectrum_file, instrument_id="inst")
    with pytest.raises(ParserError) as excinfo:
        service.parse(ingested.manifest.asset_id)
    assert excinfo.value.code == "ambiguous_parser"
    result = service.parse(ingested.manifest.asset_id, parser_id="raman.csv", version="0.1.0")
    assert result.ok is True and result.output["x"]["unit"] == "cm-1"
