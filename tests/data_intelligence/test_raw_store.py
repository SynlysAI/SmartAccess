"""M2-1：内容寻址只读原始库。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from smartaccess.data_intelligence.raw_store import (
    RawStore,
    RawStoreError,
    digest_bytes,
    relative_path_for,
)


def test_put_uses_content_addressed_path(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    obj = store.put(b"raman,shift\n100,1.5\n")
    digest = digest_bytes(b"raman,shift\n100,1.5\n")
    assert obj.created is True
    assert obj.sha256 == digest
    assert obj.relative_path == f"data_assets/sha256/{digest[:2]}/{digest}"
    assert obj.path == tmp_path / "data_assets" / "sha256" / digest[:2] / digest
    assert obj.path.read_bytes() == b"raman,shift\n100,1.5\n"
    assert obj.bytes == len(b"raman,shift\n100,1.5\n")
    assert relative_path_for(digest) == obj.relative_path


def test_put_is_idempotent_and_deduplicates(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    first = store.put(b"same bytes")
    second = store.put(b"same bytes")
    other = store.put(b"other bytes")
    assert second.created is False
    assert second.path == first.path
    assert other.path != first.path
    assert list(store.iter_digests()) == sorted([first.sha256, other.sha256])
    assert all(item.ok for item in store.verify_all())


def test_objects_are_written_read_only(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    obj = store.put(b"immutable")
    assert not os.access(obj.path, os.W_OK)


def test_read_verifies_digest_and_rejects_tampering(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    obj = store.put(b"original")
    assert store.read(obj.sha256) == b"original"

    obj.path.chmod(0o644)
    obj.path.write_bytes(b"tampered")
    verification = store.verify(obj.sha256)
    assert verification.ok is False
    assert "digest mismatch" in verification.errors[0]
    with pytest.raises(RawStoreError) as excinfo:
        store.read(obj.sha256)
    assert excinfo.value.code == "digest_mismatch"
    with pytest.raises(RawStoreError) as excinfo:
        store.put(b"original")
    assert excinfo.value.code == "object_corrupted"


def test_read_missing_and_invalid_digest(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    digest = digest_bytes(b"never stored")
    with pytest.raises(RawStoreError) as excinfo:
        store.read(digest)
    assert excinfo.value.code == "object_missing"
    with pytest.raises(RawStoreError) as excinfo:
        store.read("not-a-digest")
    assert excinfo.value.code == "invalid_digest"
    with pytest.raises(RawStoreError):
        store.put("text")  # type: ignore[arg-type]


def test_verify_all_reports_every_stored_object(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    first = store.put(b"a")
    second = store.put(b"b")
    second.path.chmod(0o644)
    second.path.write_bytes(b"c")
    results = {item.sha256: item for item in store.verify_all()}
    assert results[first.sha256].ok is True
    assert results[second.sha256].ok is False
