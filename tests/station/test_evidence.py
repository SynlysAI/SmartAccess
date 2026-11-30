"""M0-3：evidence bundle 打包与校验。"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from smartaccess.shared.contracts import RunTraceRecord, TraceRevisions
from smartaccess.station.evidence import (
    MANIFEST_NAME,
    TRACE_NAME,
    collect_session_artifacts,
    pack_evidence_bundle,
    read_bundle_manifest,
    verify_evidence_bundle,
)

PNG = b"\x89PNG\r\n\x1a\nfake"
SESSION = "run_20261130_0007"


def _trace(session_id: str = SESSION, step_id: str = "s1", **overrides) -> RunTraceRecord:
    payload = {
        "timestamp": "2026-11-30T09:30:12+08:00",
        "session_id": session_id,
        "workflow_id": "wf_x",
        "step_id": step_id,
        "anchor_id": "start_run",
        "action": {"type": "click", "value": None},
        "wait_strategy": {"type": "fixed_wait", "wait_seconds": 1.0},
        "status": "success",
        "revisions": {
            "anchors": "sha256:aaa",
            "workflow": "sha256:bbb",
            "parser": "eis.csv@1.2.0",
        },
        "mode": "live",
    }
    payload.update(overrides)
    return RunTraceRecord.model_validate(payload)


def _pack(tmp_path: Path, **overrides):
    params = dict(
        session_id=SESSION,
        trace=[_trace(), _trace(step_id="s2")],
        artifacts={
            "screenshots/s1.png": PNG,
            "screenshots/s2.png": PNG + b"2",
            "ocr/s1.json": b'{"text":"Running"}',
        },
        output_dir=tmp_path / "bundles",
    )
    params.update(overrides)
    return pack_evidence_bundle(**params)


def test_pack_creates_expected_layout(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)

    assert bundle.path.is_dir()
    assert bundle.path.name == bundle.bundle_hash.removeprefix("sha256:")
    assert (bundle.path / MANIFEST_NAME).is_file()
    assert (bundle.path / TRACE_NAME).is_file()
    assert (bundle.path / "screenshots/s1.png").read_bytes() == PNG
    assert (bundle.path / "screenshots/s2.png").read_bytes() == PNG + b"2"
    assert (bundle.path / "ocr/s1.json").is_file()
    assert bundle.file_count == 4
    assert bundle.total_bytes == sum(
        entry["bytes"] for entry in bundle.manifest["files"]
    )
    assert bundle.manifest["trace"]["records"] == 2


def test_trace_file_is_jsonl_of_records(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)
    lines = (bundle.path / TRACE_NAME).read_text("utf-8").splitlines()

    assert len(lines) == 2
    assert json.loads(lines[0])["step_id"] == "s1"
    assert json.loads(lines[1])["step_id"] == "s2"


def test_identical_content_produces_identical_hash(tmp_path: Path) -> None:
    first = _pack(tmp_path)
    second = _pack(tmp_path)

    assert first.bundle_hash == second.bundle_hash
    assert first.path == second.path


def test_created_at_does_not_affect_hash(tmp_path: Path) -> None:
    first = _pack(tmp_path, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    second = _pack(tmp_path, created_at=datetime(2026, 12, 31, tzinfo=timezone.utc))

    assert first.bundle_hash == second.bundle_hash
    assert first.manifest["created_at"] != second.manifest["created_at"]


def test_content_change_produces_different_hash(tmp_path: Path) -> None:
    base = _pack(tmp_path)
    changed = _pack(
        tmp_path,
        artifacts={
            "screenshots/s1.png": PNG + b"changed",
            "screenshots/s2.png": PNG + b"2",
            "ocr/s1.json": b'{"text":"Running"}',
        },
    )

    assert base.bundle_hash != changed.bundle_hash


def test_trace_change_produces_different_hash(tmp_path: Path) -> None:
    base = _pack(tmp_path)
    changed = _pack(
        tmp_path,
        trace=[_trace(actual_text="Status: Running", matched=True)],
    )

    assert base.bundle_hash != changed.bundle_hash


def test_verify_ok_for_fresh_bundle(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)
    result = verify_evidence_bundle(bundle.path)

    assert result.ok
    assert result.bundle_hash == bundle.bundle_hash
    assert result.errors == ()
    assert set(result.files) == {
        TRACE_NAME,
        "screenshots/s1.png",
        "screenshots/s2.png",
        "ocr/s1.json",
    }


def test_verify_detects_tampered_file(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)
    (bundle.path / "screenshots/s1.png").write_bytes(PNG + b"tampered")

    result = verify_evidence_bundle(bundle.path)

    assert not result.ok
    assert any("digest mismatch: screenshots/s1.png" in e for e in result.errors)


def test_verify_detects_tampered_manifest(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)
    manifest = read_bundle_manifest(bundle.path)
    manifest["files"][1]["sha256"] = "0" * 64
    (bundle.path / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")

    result = verify_evidence_bundle(bundle.path)

    assert not result.ok
    assert any("bundle_hash mismatch" in e for e in result.errors)


def test_verify_detects_missing_file(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)
    (bundle.path / "ocr/s1.json").unlink()

    result = verify_evidence_bundle(bundle.path)

    assert not result.ok
    assert any("missing file: ocr/s1.json" in e for e in result.errors)


def test_verify_detects_unexpected_file(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)
    (bundle.path / "screenshots/evil.png").write_bytes(b"nope")

    result = verify_evidence_bundle(bundle.path)

    assert not result.ok
    assert any("unexpected file: screenshots/evil.png" in e for e in result.errors)


def test_verify_reports_missing_manifest(tmp_path: Path) -> None:
    result = verify_evidence_bundle(tmp_path / "nope")

    assert not result.ok
    assert result.bundle_hash is None


@pytest.mark.parametrize("key", ["../evil.png", "/abs.png", "screenshots\\a.png", "./a.png"])
def test_rejects_unsafe_artifact_keys(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError):
        _pack(tmp_path, artifacts={key: b"x"})


@pytest.mark.parametrize("key", [MANIFEST_NAME, TRACE_NAME])
def test_rejects_reserved_artifact_keys(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError):
        _pack(tmp_path, artifacts={key: b"x"})


def test_rejects_trace_from_another_session(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _pack(tmp_path, trace=[_trace(session_id="other_run")])


def test_rejects_duplicate_artifact_keys(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _pack(tmp_path, artifacts={"screenshots/a.png": b"1", "screenshots/./a.png": b"2"})


def test_infers_revisions_and_mode_from_trace(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)

    assert bundle.manifest["mode"] == "live"
    assert bundle.manifest["revisions"] == {
        "anchors": "sha256:aaa",
        "workflow": "sha256:bbb",
        "parser": "eis.csv@1.2.0",
    }


def test_explicit_revisions_and_mode_override_trace(tmp_path: Path) -> None:
    bundle = _pack(
        tmp_path,
        revisions=TraceRevisions(anchors="sha256:zzz"),
        mode="shadow_replay",
    )

    assert bundle.manifest["mode"] == "shadow_replay"
    assert bundle.manifest["revisions"] == {"anchors": "sha256:zzz"}


def test_bundle_hash_is_a_revision(tmp_path: Path) -> None:
    bundle = _pack(tmp_path)

    assert bundle.bundle_hash.startswith("sha256:")
    assert len(bundle.bundle_hash) == len("sha256:") + 64


def test_collect_session_artifacts(tmp_path: Path) -> None:
    session_dir = tmp_path / "runs" / SESSION
    (session_dir / "screenshots").mkdir(parents=True)
    (session_dir / "screenshots" / "a.png").write_bytes(PNG)
    (session_dir / "run_trace.jsonl").write_text("{}\n", encoding="utf-8")
    (session_dir / "notes.txt").write_text("hi", encoding="utf-8")

    artifacts = collect_session_artifacts(tmp_path, SESSION)

    assert set(artifacts) == {"screenshots/a.png", "notes.txt"}
    assert artifacts["screenshots/a.png"] == PNG


def test_collect_session_artifacts_returns_empty_for_unknown_session(tmp_path: Path) -> None:
    assert collect_session_artifacts(tmp_path, "missing") == {}
