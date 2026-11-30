"""采集监听器 → 数据资产自动入库。"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

from smartaccess.data_collection.models import FileAssetRecord
from smartaccess.data_intelligence.collector_sink import CollectionAssetIngester
from smartaccess.data_intelligence.manifest import collected_asset_id
from smartaccess.data_intelligence.service import DataIntelligenceService

from samples import SPECTRUM_CSV


def record_for(path: Path, *, device_id: str = "inst-01", run_id: str = "", **overrides) -> FileAssetRecord:
    payload = {
        "collector_id": "pc-collector",
        "device_id": device_id,
        "watcher_name": "results",
        "watcher_type": "file",
        "data_type": "result_data",
        "asset_kind": "file",
        "asset_group_id": path.name,
        "root_name": path.name,
        "relative_path": f"2026-11-30/{path.name}",
        "file_path": path,
        "filename": path.name,
        "content_type": "text/csv",
        "file_size": path.stat().st_size if path.exists() else 0,
        "file_hash": hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "0" * 64,
        "metadata": {"source_path": str(path), **({"device_run_id": run_id} if run_id else {})},
    }
    payload.update(overrides)
    return FileAssetRecord(**payload, created_at=datetime(2026, 11, 30, 9, 30, tzinfo=timezone.utc))


def test_record_becomes_an_asset_with_collector_provenance(
    service: DataIntelligenceService, spectrum_file: Path
) -> None:
    sink = CollectionAssetIngester(service)
    record = record_for(spectrum_file, run_id="sa_run_target_001")
    first = sink.ingest_record(record)
    assert first is not None and first.created is True
    manifest = first.manifest
    assert manifest.asset_id == collected_asset_id(
        "pc-collector", "results", "2026-11-30/spectrum.csv", record.file_hash
    )
    assert manifest.instrument_id == "inst-01"
    assert manifest.experiment_id == "sa_run_target_001"
    assert manifest.run_session_id is None
    assert manifest.format == "csv" and manifest.raw.original_name == "spectrum.csv"
    assert manifest.source is not None
    assert manifest.source.collector_id == "pc-collector"
    assert manifest.source.watcher_name == "results"
    assert manifest.source.data_type == "result_data"
    assert manifest.source.relative_path == "2026-11-30/spectrum.csv"
    assert sink.stats == {"created": 1, "reused": 0, "failed": 0, "last_error": None}

    # 再扫一遍（同路径同内容）：幂等，不产生新资产
    again = sink(record)
    assert again is not None and again.created is False
    assert len(service.list_manifests("inst-01")) == 1
    assert sink.stats["reused"] == 1

    # 文件内容变了：新资产，旧资产原样保留
    spectrum_file.write_bytes(SPECTRUM_CSV + b"600.0,9\n")
    changed = record_for(spectrum_file)
    third = sink.ingest_record(changed)
    assert third is not None and third.created is True
    assert third.manifest.asset_id != manifest.asset_id
    assert len(service.list_manifests("inst-01")) == 2
    assert service.get_manifest(manifest.asset_id) == manifest

    # 入账后照常可解析
    parsed = service.parse(third.manifest.asset_id)
    assert parsed.ok and parsed.output is not None and parsed.output["n_points"] == 6


def test_failures_are_counted_and_never_raised(
    service: DataIntelligenceService, tmp_path: Path
) -> None:
    sink = CollectionAssetIngester(service)
    missing = record_for(tmp_path / "gone.csv")
    assert sink.ingest_record(missing) is None
    assert sink.stats["failed"] == 1 and "file_not_found" in sink.stats["last_error"]

    present = tmp_path / "present.csv"
    present.write_bytes(b"a,b\n1,2\n")
    assert sink.ingest_record(record_for(present, device_id="")) is None
    assert sink.stats["failed"] == 2 and "instrument_required" in sink.stats["last_error"]
    assert service.list_manifests() == []
