"""M2-3：版本化 parser 注册表。"""

from __future__ import annotations

import copy
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from smartaccess.data_intelligence.parser_registry import (
    ParserError,
    ParserRegistry,
    ParserSpec,
    installed_writable_files,
    parse_hint,
    schema_document,
)
from smartaccess.shared.contracts import load_yaml_contract

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "docs/contracts/examples/parsers/spectrum.csv/1.0.0/parser.yaml"


def spec_payload(**overrides) -> dict:
    base = ParserRegistry.builtin().require("spectrum.csv").model_dump(mode="json", exclude_none=True)
    base.update(overrides)
    return base


def test_builtin_registry_and_latest_version_selection() -> None:
    registry = ParserRegistry.builtin()
    assert len(registry) == 1
    spec = registry.get("spectrum.csv")
    assert spec is not None and spec.key == "spectrum.csv@1.0.0"
    assert registry.get("spectrum.csv", "1.0.0") is spec
    assert registry.get("spectrum.csv", "9.9.9") is None
    assert registry.get("raman.spc") is None
    with pytest.raises(ParserError) as excinfo:
        registry.require("raman.spc")
    assert excinfo.value.code == "unknown_parser"
    assert "spectrum.csv@1.0.0" in excinfo.value.details["available"]

    newer = ParserSpec.model_validate(spec_payload(version="1.1.0"))
    registry.register(newer)
    assert registry.get("spectrum.csv").key == "spectrum.csv@1.1.0"
    assert [item.key for item in registry.list_specs()] == ["spectrum.csv@1.0.0", "spectrum.csv@1.1.0"]


def test_config_hash_is_content_based() -> None:
    payload = spec_payload()
    reordered = copy.deepcopy(payload)
    reordered["config"] = dict(reversed(list(reordered["config"].items())))
    first = ParserSpec.model_validate(payload)
    second = ParserSpec.model_validate(reordered)
    assert first.config_hash == second.config_hash
    changed = ParserSpec.model_validate(spec_payload(config={**payload["config"], "delimiter": ";"}))
    assert changed.config_hash != first.config_hash
    assert first.public_dict()["key"] == "spectrum.csv@1.0.0"


def test_register_rejects_conflicting_version_but_is_idempotent() -> None:
    registry = ParserRegistry.builtin()
    spec = registry.require("spectrum.csv")
    assert registry.register(spec) is spec
    conflicting = ParserSpec.model_validate(spec_payload(config={**spec.config, "delimiter": ";"}))
    with pytest.raises(ParserError) as excinfo:
        registry.register(conflicting)
    assert excinfo.value.code == "duplicate_parser"


def test_resolve_by_extension_explicit_id_and_ambiguity() -> None:
    registry = ParserRegistry.builtin()
    assert registry.resolve(filename="run1/data/Spectrum.CSV").key == "spectrum.csv@1.0.0"
    assert registry.resolve(parser_id="spectrum.csv", filename="a.png").key == "spectrum.csv@1.0.0"
    with pytest.raises(ParserError) as excinfo:
        registry.resolve(filename="screenshot.png")
    assert excinfo.value.code == "no_parser_for_format"
    with pytest.raises(ParserError) as excinfo:
        registry.resolve(filename="noext")
    assert excinfo.value.code == "no_parser_for_format"
    with pytest.raises(ParserError):
        registry.resolve(version="1.0.0")

    registry.register(ParserSpec.model_validate(spec_payload(id="raman.csv", formats=["csv"])))
    with pytest.raises(ParserError) as excinfo:
        registry.resolve(filename="a.csv")
    assert excinfo.value.code == "ambiguous_parser"
    assert excinfo.value.details["candidates"] == ["raman.csv", "spectrum.csv"]
    assert registry.resolve(parser_id="raman.csv", filename="a.csv").id == "raman.csv"


def test_parse_hint_shapes() -> None:
    assert parse_hint("spectrum.csv@1.0.0") == ("spectrum.csv", "1.0.0")
    assert parse_hint(" spectrum.csv ") == ("spectrum.csv", None)
    for bad in ("", "Spectrum.csv", "spectrum.csv@1", "a/b"):
        with pytest.raises(ParserError) as excinfo:
            parse_hint(bad)
        assert excinfo.value.code == "invalid_parser_hint"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p.update(kind="unknown_kind"),
        lambda p: p.update(schema_ref="data://schemas/other.v1.json"),
        lambda p: p.update(id="Spectrum.csv"),
        lambda p: p.update(version="1.0"),
        lambda p: p.update(formats=["csv", ".png"]),
        lambda p: p["config"].update(peaks={"enabled": True, "min_prominence": 2}),
        lambda p: p["config"].update(x_column="shift"),
        lambda p: p["config"].update(delimiter=";;"),
    ],
)
def test_spec_is_validated_against_engine(mutate) -> None:
    payload = spec_payload()
    mutate(payload)
    with pytest.raises(ValidationError):
        ParserSpec.model_validate(payload)


def test_example_spec_file_matches_builtin() -> None:
    from_disk = load_yaml_contract(EXAMPLE, ParserSpec)
    assert from_disk == ParserRegistry.builtin().require("spectrum.csv", "1.0.0")
    document = schema_document(from_disk)
    assert document["properties"]["x_values"]["type"] == "array"
    assert document["properties"]["kind"]["const"] == "spectrum"


def test_install_load_and_readonly_version_dirs(tmp_path: Path) -> None:
    registry = ParserRegistry.builtin()
    spec = registry.require("spectrum.csv")
    root = tmp_path / "parsers"
    installed = registry.install(root, spec)
    assert installed == root / "spectrum.csv" / "1.0.0" / "parser.yaml"
    assert not os.access(installed, os.W_OK)
    assert installed_writable_files(root) == []
    assert registry.install(root, spec) == installed  # 幂等

    fresh = ParserRegistry()
    assert fresh.load_installed(root) == [spec]
    assert fresh.get("spectrum.csv").key == "spectrum.csv@1.0.0"
    assert fresh.load_installed(root) == []
    assert ParserRegistry().load_installed(tmp_path / "missing") == []

    conflicting = ParserSpec.model_validate(spec_payload(config={**spec.config, "delimiter": ";"}))
    with pytest.raises(ParserError) as excinfo:
        registry.install(root, conflicting)
    assert excinfo.value.code == "version_exists"

    installed.chmod(0o644)
    assert installed_writable_files(root) == [installed]


def test_installed_spec_directory_must_match_declared_id_and_version(tmp_path: Path) -> None:
    registry = ParserRegistry.builtin()
    spec = registry.require("spectrum.csv")
    root = tmp_path / "parsers"
    installed = registry.install(root, spec)
    installed.chmod(0o644)
    wrong = root / "spectrum.csv" / "2.0.0"
    wrong.mkdir()
    installed.replace(wrong / "parser.yaml")
    with pytest.raises(ParserError) as excinfo:
        ParserRegistry().load_installed(root)
    assert excinfo.value.code == "invalid_installed_spec"
    (wrong / "parser.yaml").write_text("kind: nope\n", "utf-8")
    with pytest.raises(ParserError):
        ParserRegistry().load_installed(root)


def test_retired_versions_are_skipped_on_load_and_patch_numbers_move_past_them(tmp_path: Path) -> None:
    """M3-8 灰度回滚：目录留作审计，RETIRED 标记让它不再被注册；下一个 patch 号不能撞上退役目录。"""
    registry = ParserRegistry.builtin()
    root = tmp_path / "parsers"
    patch = ParserSpec.model_validate(spec_payload(version="1.0.1", config={**spec_payload()["config"], "delimiter": ";"}))
    registry.install(root, patch)
    registry.register(patch)
    assert registry.next_patch_version("spectrum.csv", root=root) == "1.0.2"
    assert registry.get("spectrum.csv").key == "spectrum.csv@1.0.1"

    removed = registry.unregister("spectrum.csv@1.0.1")
    assert removed is not None and removed.key == "spectrum.csv@1.0.1"
    assert registry.unregister("spectrum.csv@9.9.9") is None
    marker = registry.mark_retired(root, "spectrum.csv", "1.0.1", {"reason": "golden mismatch"})
    assert marker == root / "spectrum.csv" / "1.0.1" / "RETIRED"
    assert registry.get("spectrum.csv").key == "spectrum.csv@1.0.0"

    fresh = ParserRegistry()
    assert fresh.load_installed(root) == []  # 退役目录不再注册
    assert fresh.get("spectrum.csv") is None
    # 磁盘上仍有 1.0.1 目录（哪怕已不在注册表），下一个号也要跳过它
    assert registry.next_patch_version("spectrum.csv", root=root) == "1.0.2"
