"""M2-5：reparse --all —— 全量重建并逐条比对。"""

from __future__ import annotations

import json
from pathlib import Path

from smartaccess.data_intelligence.parser_registry import ParserRegistry, ParserSpec
from smartaccess.data_intelligence.service import DataIntelligenceService

from samples import SPECTRUM_CSV


def _parsed_workspace(service: DataIntelligenceService, tmp_path: Path) -> tuple[str, Path]:
    source = tmp_path / "spectrum.csv"
    source.write_bytes(SPECTRUM_CSV)
    ingested = service.ingest_file(source, instrument_id="inst", asset_id="asset_0000000000000100")
    result = service.parse(ingested.manifest.asset_id)
    assert result.ok and result.output_path is not None
    return ingested.manifest.asset_id, result.output_path


def test_everything_matches_on_a_fresh_workspace(service: DataIntelligenceService, tmp_path: Path) -> None:
    _asset_id, _ = _parsed_workspace(service, tmp_path)
    untouched = tmp_path / "never_parsed.csv"
    untouched.write_bytes(b"x,y\n1,2\n")
    service.ingest_file(untouched, instrument_id="inst")

    report = service.reparse_all()
    assert report.ok is True
    assert len(report.items) == 1
    item = report.items[0]
    assert item.status == "match"
    assert item.expected_output_hash == item.actual_output_hash == item.stored_output_hash
    assert item.qc_status == "pass"
    assert report.skipped_assets == 1
    assert all(raw.ok for raw in report.raw_verification)
    payload = report.to_dict()
    assert payload["matched"] == 1 and payload["mismatched"] == 0 and payload["raw_broken"] == []
    assert service.reparse_all(verify_objects=False).raw_verification == ()


def test_tampered_output_file_is_a_mismatch_and_can_be_repaired(
    service: DataIntelligenceService, tmp_path: Path
) -> None:
    asset_id, output_path = _parsed_workspace(service, tmp_path)
    recorded = json.loads(output_path.read_text("utf-8"))
    tampered = {**recorded, "y_values": [1.0] * recorded["n_points"]}
    output_path.write_text(json.dumps(tampered), "utf-8")

    report = service.reparse_all()
    assert report.ok is False and len(report.mismatches) == 1
    item = report.mismatches[0]
    assert item.expected_output_hash == item.actual_output_hash != item.stored_output_hash
    assert item.detail == "rebuilt output differs from the recorded one"
    assert output_path.read_text("utf-8") != json.dumps(recorded)  # 未修复：只读比对不改文件

    repaired = service.reparse_all(repair=True)
    assert repaired.ok is True
    assert repaired.items[0].status == "repaired" and repaired.items[0].repaired is True
    assert json.loads(output_path.read_text("utf-8")) == recorded
    assert service.parse(asset_id).created is False  # 修复后缓存再次命中


def test_manifest_hash_drift_is_detected_without_touching_files(
    service: DataIntelligenceService, tmp_path: Path
) -> None:
    _asset_id, output_path = _parsed_workspace(service, tmp_path)
    fake = "sha256:" + "f" * 64
    manifest = service.get_manifest("asset_0000000000000100")
    assert manifest is not None
    service.manifests.save(manifest.model_copy(update={"derived": [
        manifest.derived[0].model_copy(update={"output_hash": fake})
    ]}))
    before = output_path.read_text("utf-8")

    report = service.reparse_all()
    assert report.ok is False
    item = report.mismatches[0]
    assert item.expected_output_hash == fake
    assert item.actual_output_hash == item.stored_output_hash
    assert output_path.read_text("utf-8") == before


def test_raw_corruption_and_unknown_parser_are_errors(
    service: DataIntelligenceService, tmp_path: Path
) -> None:
    asset_id, _ = _parsed_workspace(service, tmp_path)
    manifest = service.get_manifest(asset_id)
    assert manifest is not None
    obj = tmp_path / manifest.raw.path
    obj.chmod(0o644)
    obj.write_bytes(b"corrupted")
    report = service.reparse_all()
    assert report.ok is False
    assert report.errors[0].status == "error"
    assert "raw object unreadable" in report.errors[0].detail
    assert len(report.broken_raw) == 1

    obj.chmod(0o644)
    obj.write_bytes(SPECTRUM_CSV)
    empty_registry = ParserRegistry()
    stripped = DataIntelligenceService(tmp_path, registry=empty_registry)
    report = stripped.reparse_all()
    assert report.errors[0].detail == "parser spectrum.csv@1.0.0 is not registered"

    drifted = ParserRegistry()
    base = ParserRegistry.builtin().require("spectrum.csv").model_dump(mode="json", exclude_none=True)
    drifted.register(
        ParserSpec.model_validate(
            {**base, "config": {**base["config"], "x_unit": "cm-1"}}
        )
    )
    # 注册表里同版本配置变了（install 会拒绝这种落盘，这里直接构造内存注册表）
    report = DataIntelligenceService(tmp_path, registry=drifted).reparse_all()
    assert "config changed" in report.errors[0].detail
