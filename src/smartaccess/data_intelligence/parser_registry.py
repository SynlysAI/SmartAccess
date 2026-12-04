"""版本化 parser 注册表（M2-3）。

一个 parser 版本 = 一份 ``parser.yaml``（``ParserSpec``），按 ``<id>@<version>`` 注册：

- ``id`` 是数据格式键（``spectrum.csv``），不是仪器名；
- ``config_hash`` 是 ``config`` 的内容哈希，解析结果靠 ``(parser, config_hash)`` 寻址，
  所以同一份原始文件、同一版本、同一配置 → 同一 ``output_hash``；
- 安装到工作区的版本目录（``<workspace>/parsers/<id>/<version>/``）写后只读，
  内置版本在代码里，不在工作区落盘。
- 灰度回滚（M3-8）不删目录：写一个 ``RETIRED`` 标记把版本下线，``load_installed`` 跳过带标记的目录，
  目录本身留作审计。

注册表只认声明式 spec；引擎是代码，不会从工作区加载可执行内容。
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Iterable
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError, field_validator, model_validator

from smartaccess.data_intelligence.parsers import engine_for
from smartaccess.shared.contracts.base import ContractModel, NonEmptyStr
from smartaccess.shared.contracts.io import dump_yaml_contract, load_yaml_contract
from smartaccess.shared.contracts.revision import compute_revision

PARSERS_DIR = "parsers"
SPEC_FILENAME = "parser.yaml"
SPEC_SUFFIX = ".yaml"
RETIRED_FILE = "RETIRED"
_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
_FORMAT = re.compile(r"^[a-z0-9]{1,16}$")
_SCHEMA_REF = re.compile(r"^data://schemas/[A-Za-z0-9._-]+\.json$")


class ParserError(ValueError):
    """注册表错误；``code`` 是稳定的机器可读原因。"""

    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})


def _semver(version: str) -> tuple[int, int, int]:
    return tuple(int(part) for part in version.split("."))  # type: ignore[return-value]


class ParserSpec(ContractModel):
    """``parser.yaml`` 契约。"""

    schema_version: int = Field(default=1, ge=1)
    id: NonEmptyStr
    version: NonEmptyStr
    kind: NonEmptyStr
    description: str | None = None
    formats: list[NonEmptyStr] = Field(min_length=1)
    schema_ref: NonEmptyStr
    config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id")
    @classmethod
    def _id_shape(cls, value: str) -> str:
        if not _ID.match(value):
            raise ValueError(f"parser id must be a lowercase format key like 'spectrum.csv': {value!r}")
        return value

    @field_validator("version")
    @classmethod
    def _version_shape(cls, value: str) -> str:
        if not _VERSION.match(value):
            raise ValueError(f"parser version must be semver (1.0.0): {value!r}")
        return value

    @field_validator("formats")
    @classmethod
    def _formats_shape(cls, value: list[str]) -> list[str]:
        for item in value:
            if not _FORMAT.match(item):
                raise ValueError(f"format must be a lowercase extension without dot: {item!r}")
        return value

    @field_validator("schema_ref")
    @classmethod
    def _schema_shape(cls, value: str) -> str:
        if not _SCHEMA_REF.match(value):
            raise ValueError(f"schema_ref must look like data://schemas/<name>.json: {value!r}")
        return value

    @model_validator(mode="after")
    def _engine_accepts_config(self) -> "ParserSpec":
        """kind 必须有引擎，config 必须过引擎的配置模型，schema_ref 必须与引擎一致。"""

        try:
            engine = engine_for(self.kind)
        except KeyError as exc:
            raise ValueError(str(exc)) from exc
        try:
            engine.config_model.model_validate(self.config)
        except ValidationError as exc:
            raise ValueError(
                f"config rejected by engine {self.kind}: {exc.error_count()} error(s)"
            ) from exc
        if engine.schema_ref != self.schema_ref:
            raise ValueError(
                f"schema_ref {self.schema_ref!r} does not match engine {self.kind} "
                f"({engine.schema_ref!r})"
            )
        return self

    @property
    def key(self) -> str:
        """``<id>@<version>``。"""

        return f"{self.id}@{self.version}"

    @property
    def config_hash(self) -> str:
        """``config`` 的内容哈希（与键序、空白无关）。"""

        return compute_revision(self.config, domain="parser_config")

    def public_dict(self) -> dict[str, Any]:
        """返回给 MCP / CLI 的投影。"""

        return {
            **self.model_dump(mode="json", exclude_none=True),
            "key": self.key,
            "config_hash": self.config_hash,
        }


def parse_hint(hint: str) -> tuple[str, str | None]:
    """拆解 ``id@version`` 或 ``id``；形状不对抛 ``ParserError``。"""

    text = (hint or "").strip()
    if not text:
        raise ParserError("invalid_parser_hint", "parser hint is empty", {"hint": hint})
    if "@" in text:
        parser_id, _, version = text.partition("@")
        if not _ID.match(parser_id) or not _VERSION.match(version):
            raise ParserError(
                "invalid_parser_hint",
                "parser hint must look like <id>@<semver>",
                {"hint": hint},
            )
        return parser_id, version
    if not _ID.match(text):
        raise ParserError(
            "invalid_parser_hint",
            "parser hint must look like <id> or <id>@<semver>",
            {"hint": hint},
        )
    return text, None


BUILTIN_SPECS: tuple[dict[str, Any], ...] = (
    {
        "schema_version": 1,
        "id": "spectrum.csv",
        "version": "1.0.0",
        "kind": "spectrum_csv",
        "description": "通用两列光谱 CSV（拉曼 / 荧光 / 紫外可见等）：表头可配置，缺省取前两列",
        "formats": ["csv", "txt"],
        "schema_ref": "data://schemas/spectrum.v1.json",
        "config": {
            "delimiter": ",",
            "encoding": "utf-8",
            "comment_prefix": "#",
            "has_header": True,
            "header_line": None,
            "x_column": None,
            "y_column": None,
            "x_unit": None,
            "y_unit": None,
            "decimal": ".",
            "peaks": {"enabled": True, "min_prominence": 0.05, "min_height": 0.1, "max_peaks": 20},
            "qc": {"min_points": 2, "y_range": None, "x_monotonic": "warn", "require_peaks": "warn"},
        },
    },
)


class ParserRegistry:
    """按 ``id@version`` 注册的 parser 版本表。"""

    def __init__(self, specs: Iterable[ParserSpec] = ()) -> None:
        self._specs: dict[str, ParserSpec] = {}
        for spec in specs:
            self.register(spec)

    @classmethod
    def builtin(cls) -> "ParserRegistry":
        """内置版本表。"""

        registry = cls()
        for raw in BUILTIN_SPECS:
            registry.register(ParserSpec.model_validate(raw))
        return registry

    def __len__(self) -> int:
        return len(self._specs)

    def __contains__(self, key: object) -> bool:
        return key in self._specs

    def register(self, spec: ParserSpec) -> ParserSpec:
        """注册一个版本；同键重复抛 ``ParserError``。"""

        if not isinstance(spec, ParserSpec):
            raise ParserError("invalid_spec", "spec must be a ParserSpec")
        if spec.key in self._specs:
            existing = self._specs[spec.key]
            if existing.config_hash == spec.config_hash and existing.kind == spec.kind:
                return existing
            raise ParserError(
                "duplicate_parser",
                f"parser {spec.key} is already registered with a different config",
                {"parser": spec.key, "existing_config_hash": existing.config_hash},
            )
        self._specs[spec.key] = spec
        return spec

    def unregister(self, key: str) -> ParserSpec | None:
        """下线一个版本（灰度回滚用）；返回被移除的 spec，不存在返回 ``None``。

        只动内存里的版本表，不删磁盘目录——目录由 ``mark_retired`` 打标记遮蔽，留作审计。
        """

        return self._specs.pop(key, None)

    def next_patch_version(self, parser_id: str, *, root: Path | None = None) -> str | None:
        """给激活候选分配下一个 patch 版本号：已注册版本与磁盘上已安装目录（含已退役）取最大再 +1。"""

        versions = {spec.version for spec in self._specs.values() if spec.id == parser_id}
        if root is not None:
            base = Path(root) / parser_id
            if base.is_dir():
                versions.update(entry.name for entry in base.iterdir() if entry.is_dir())
        known = [version for version in versions if _VERSION.match(version)]
        if not known:
            return None
        major, minor, patch = max(_semver(version) for version in known)
        return f"{major}.{minor}.{patch + 1}"

    def list_specs(self) -> list[ParserSpec]:
        """按 (id, version) 排序返回全部版本。"""

        return sorted(self._specs.values(), key=lambda spec: (spec.id, _semver(spec.version)))

    def get(self, parser_id: str, version: str | None = None) -> ParserSpec | None:
        """取版本；``version`` 为空时取该 id 的最高版本。"""

        if version is not None:
            return self._specs.get(f"{parser_id}@{version}")
        candidates = [spec for spec in self._specs.values() if spec.id == parser_id]
        if not candidates:
            return None
        return max(candidates, key=lambda spec: _semver(spec.version))

    def require(self, parser_id: str, version: str | None = None) -> ParserSpec:
        """取版本；不存在抛 ``ParserError``。"""

        spec = self.get(parser_id, version)
        if spec is None:
            raise ParserError(
                "unknown_parser",
                f"parser {parser_id}@{version or '*'} is not registered",
                {"parser_id": parser_id, "version": version, "available": list(self._specs)},
            )
        return spec

    def resolve(
        self,
        *,
        parser_id: str | None = None,
        version: str | None = None,
        filename: str | None = None,
    ) -> ParserSpec:
        """选择 parser：显式指定优先；否则按文件扩展名匹配唯一的格式 id。"""

        if parser_id is not None:
            return self.require(parser_id, version)
        if version is not None:
            raise ParserError("invalid_parser_hint", "version given without parser_id")
        suffix = Path(filename or "").suffix.lower().lstrip(".")
        if not suffix:
            raise ParserError(
                "no_parser_for_format",
                "asset has no file extension; pass parser_id explicitly",
                {"filename": filename, "available": list(self._specs)},
            )
        candidates = [spec for spec in self._specs.values() if suffix in spec.formats]
        ids = sorted({spec.id for spec in candidates})
        if not ids:
            raise ParserError(
                "no_parser_for_format",
                f"no parser registered for format {suffix!r}",
                {"format": suffix, "available": list(self._specs)},
            )
        if len(ids) > 1:
            raise ParserError(
                "ambiguous_parser",
                f"several parsers accept format {suffix!r}; pass parser_id explicitly",
                {"format": suffix, "candidates": ids},
            )
        return self.require(ids[0], None)

    # ------------------------------------------------------------ persistence
    def install(self, root: Path, spec: ParserSpec) -> Path:
        """把版本安装到 ``<root>/<id>/<version>/parser.yaml``，写后只读；已存在则必须内容一致。"""

        directory = Path(root) / spec.id / spec.version
        target = directory / SPEC_FILENAME
        if target.exists():
            try:
                existing = load_yaml_contract(target, ParserSpec)
            except ValueError as exc:
                raise ParserError(
                    "invalid_installed_spec",
                    f"installed spec {target} is invalid: {exc}",
                    {"path": str(target)},
                ) from exc
            if existing.config_hash != spec.config_hash:
                raise ParserError(
                    "version_exists",
                    f"parser {spec.key} is already installed with a different config; "
                    "bump the version instead of editing it",
                    {"path": str(target), "existing_config_hash": existing.config_hash},
                )
            return target
        directory.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f".{SPEC_FILENAME}.{uuid.uuid4().hex}.tmp")
        try:
            dump_yaml_contract(spec, temp)
            os.replace(temp, target)
        finally:
            if temp.exists():
                temp.unlink()
        try:
            target.chmod(0o444)
        except OSError:
            pass
        return target

    def load_installed(self, root: Path) -> list[ParserSpec]:
        """加载工作区里安装的全部版本并注册；带 ``RETIRED`` 标记的目录跳过。返回新注册的版本。"""

        base = Path(root)
        if not base.is_dir():
            return []
        loaded: list[ParserSpec] = []
        for path in sorted(base.glob(f"*/*/{SPEC_FILENAME}")):
            if (path.parent / RETIRED_FILE).exists():
                continue
            try:
                spec = load_yaml_contract(path, ParserSpec)
            except ValueError as exc:
                raise ParserError(
                    "invalid_installed_spec",
                    f"installed spec {path} failed validation: {exc}",
                    {"path": str(path)},
                ) from exc
            if spec.id != path.parents[1].name or spec.version != path.parent.name:
                raise ParserError(
                    "invalid_installed_spec",
                    f"installed spec {path} must declare id {path.parents[1].name!r} "
                    f"and version {path.parent.name!r}",
                    {"path": str(path), "id": spec.id, "version": spec.version},
                )
            before = self._specs.get(spec.key)
            self.register(spec)
            if before is None:
                loaded.append(spec)
        return loaded

    def mark_retired(
        self,
        root: Path,
        parser_id: str,
        version: str,
        payload: Mapping[str, Any],
    ) -> Path:
        """把一个已安装的版本标记为退役：写 ``<root>/<id>/<version>/RETIRED``（原子写，内容为审计信息）。"""

        directory = Path(root) / parser_id / version
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / RETIRED_FILE
        temp = target.with_name(f".{RETIRED_FILE}.{uuid.uuid4().hex}.tmp")
        try:
            temp.write_text(
                json.dumps(
                    {"spec": f"{parser_id}@{version}", **payload}, ensure_ascii=False, indent=2
                )
                + "\n",
                encoding="utf-8",
            )
            os.replace(temp, target)
        finally:
            if temp.exists():
                temp.unlink()
        return target


def installed_writable_files(root: Path) -> list[Path]:
    """返回版本目录里仍可写的文件；只读是版本不可篡改的第一道门。"""

    base = Path(root)
    if not base.is_dir():
        return []
    return [path for path in sorted(base.glob(f"*/*/{SPEC_FILENAME}")) if os.access(path, os.W_OK)]


def schema_document(spec: ParserSpec) -> dict[str, Any]:
    """返回 parser 输出的 JSON Schema 文档（发布到 ``data://schemas/<name>.json``）。"""

    return engine_for(spec.kind).output_model.model_json_schema()
