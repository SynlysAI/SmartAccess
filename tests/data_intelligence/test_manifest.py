"""M2-2：data_asset_manifest 契约与清单存储。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from smartaccess.data_intelligence.manifest import (
    DataAssetError,
    ManifestStore,
    new_asset_id,
    run_artifact_asset_id,
)
from smartaccess.data_intelligence.raw_store import RawStore, digest_bytes
from smartaccess.shared.contracts import DataAssetManifest, load_yaml_contract

TZ = timezone(timedelta(hours=8))


def manifest_payload(**overrides) -> dict:
    digest = digest_bytes(b"x,y\n1,2\n")
    payload = {
        "asset_id": run_artifact_asset_id("run_20261130_0007", "data/spectrum.csv"),
        "instrument_id": "氟基-2236实验室-元能极片电阻仪-01",
        "sample_id": "S-20261130-03",
        "run_session_id": "run_20261130_0007",
        "format": "csv",
        "raw": {
            "path": f"data_assets/sha256/{digest[:2]}/{digest}",
            "sha256": digest,
            "bytes": 7,
            "original_name": "spectrum.csv",
            "acquired_at": "2026-11-30T09:14:02+08:00",
        },
        "source": {
            "path": "runs/run_20261130_0007/data/spectrum.csv",
            "run_session_id": "run_20261130_0007",
            "relative_path": "data/spectrum.csv",
        },
        "ingested_at": "2026-11-30T09:14:03+08:00",
    }
    payload.update(overrides)
    return payload


def test_manifest_round_trip_through_yaml(tmp_path: Path) -> None:
    manifest = DataAssetManifest.model_validate(manifest_payload())
    assert manifest.schema_version == 1
    assert manifest.worst_qc() is None
    path = tmp_path / "m.yaml"
    from smartaccess.shared.contracts import dump_yaml_contract

    dump_yaml_contract(manifest, path)
    again = load_yaml_contract(path, DataAssetManifest)
    assert again == manifest
    assert again.raw.acquired_at.tzinfo is not None


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.pop("instrument_id"),
        lambda p: p["raw"].pop("sha256"),
        lambda p: p["raw"].update(path="data_assets/sha256/00/other"),
        lambda p: p["raw"].update(acquired_at="2026-11-30T09:14:02"),
        lambda p: p.update(ingested_at="2026-11-30T09:14:03"),
        lambda p: p.update(extra_field="nope"),
        lambda p: p["raw"].update(sha256="XYZ"),
    ],
)
def test_manifest_rejects_incomplete_or_inconsistent_fields(mutate) -> None:
    payload = manifest_payload()
    mutate(payload)
    with pytest.raises(ValidationError):
        DataAssetManifest.model_validate(payload)


def test_manifest_rejects_duplicate_derived_and_find_derived() -> None:
    derived = {
        "parser": "spectrum.csv@1.0.0",
        "config_hash": "sha256:" + "a" * 64,
        "output_hash": "sha256:" + "b" * 64,
        "schema_ref": "data://schemas/spectrum.v1.json",
        "qc": {"status": "pass"},
        "output_path": "data_assets/derived/a/b/1.0.0/aaa/output.json",
        "parsed_at": "2026-11-30T09:15:00+08:00",
    }
    with pytest.raises(ValidationError):
        DataAssetManifest.model_validate(manifest_payload(derived=[derived, dict(derived)]))
    manifest = DataAssetManifest.model_validate(manifest_payload(derived=[derived]))
    assert manifest.find_derived("spectrum.csv@1.0.0", derived["config_hash"]) is not None
    assert manifest.find_derived("spectrum.csv@1.0.0", "sha256:" + "c" * 64) is None
    assert manifest.worst_qc() == "pass"


def test_asset_ids_are_shaped_and_ordered() -> None:
    first = new_asset_id(datetime(2026, 11, 30, 9, 14, tzinfo=TZ))
    later = new_asset_id(datetime(2026, 11, 30, 9, 15, tzinfo=TZ))
    assert first.startswith("asset_") and len(first) == len("asset_") + 26
    assert first < later
    assert new_asset_id() != new_asset_id()
    artifact = run_artifact_asset_id("run_1", "data/a.csv")
    assert artifact == run_artifact_asset_id("run_1", "data/a.csv")
    assert artifact != run_artifact_asset_id("run_1", "data/b.csv")
    assert len(artifact) == len("asset_") + 16


def test_manifest_store_round_trip_and_listing(tmp_path: Path) -> None:
    store = ManifestStore(tmp_path)
    older = DataAssetManifest.model_validate(
        manifest_payload(
            asset_id="asset_0000000000000001",
            ingested_at="2026-11-30T09:14:03+08:00",
        )
    )
    newer = DataAssetManifest.model_validate(
        manifest_payload(
            asset_id="asset_0000000000000002",
            ingested_at="2026-11-30T09:20:03+08:00",
        )
    )
    assert store.get(older.asset_id) is None
    path = store.save(older)
    assert path == tmp_path / "data_assets" / "manifests" / "asset_0000000000000001.yaml"
    store.save(newer)
    assert store.get(older.asset_id) == older
    assert [item.asset_id for item in store.list_all()] == [newer.asset_id, older.asset_id]
    assert not list((tmp_path / "data_assets" / "manifests").glob(".*tmp"))


def test_manifest_store_rejects_bad_ids_and_broken_files(tmp_path: Path) -> None:
    store = ManifestStore(tmp_path)
    with pytest.raises(DataAssetError) as excinfo:
        store.path_for("../escape")
    assert excinfo.value.code == "invalid_asset_id"

    root = tmp_path / "data_assets" / "manifests"
    root.mkdir(parents=True)
    (root / "asset_0000000000000003.yaml").write_text("asset_id: asset_0000000000000009\n", "utf-8")
    with pytest.raises(DataAssetError) as excinfo:
        store.get("asset_0000000000000003")
    assert excinfo.value.code == "invalid_manifest"
    (root / "asset_0000000000000004.yaml").write_text("not: valid\n", "utf-8")
    with pytest.raises(DataAssetError):
        store.list_all()


def test_raw_store_and_manifests_share_the_data_assets_root(tmp_path: Path) -> None:
    raw = RawStore(tmp_path)
    obj = raw.put(b"x,y\n1,2\n")
    manifest = DataAssetManifest.model_validate(manifest_payload(asset_id="asset_0000000000000005"))
    assert manifest.raw.path == obj.relative_path
    ManifestStore(tmp_path).save(manifest)
    assert (tmp_path / "data_assets" / "manifests").is_dir()
    assert (tmp_path / "data_assets" / "sha256").is_dir()
