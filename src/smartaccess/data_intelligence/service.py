"""数据智能服务：入库 → 解析 → QC → 落盘 → 回写 manifest。

```text
文件 ──ingest_file──► data_assets/sha256/<ab>/<digest>  +  manifests/<asset_id>.yaml
                                        │
                    parse(asset_id)    ▼
          raw.read(校验摘要) ──► engine ──► run_qc ──► data_assets/derived/<asset>/<parser>/<ver>/<cfg>/output.json
                                        │                              └─ qc.json
                                        └────────── derived[] 回写 manifest ◄──┘
```

原则：原始数据只读；解析结果可复现（``output_hash`` 由 ``raw + parser + config`` 决定，
与时间、路径、机器无关）；科学解释必须能回到原始字节。
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from smartaccess.data_intelligence.manifest import (
    DataAssetError,
    ManifestStore,
    new_asset_id,
    run_artifact_asset_id,
)
from smartaccess.data_intelligence.parser_registry import (
    PARSERS_DIR,
    ParserRegistry,
    ParserSpec,
    schema_document,
)
from smartaccess.data_intelligence.parsers import ParseError, engine_for
from smartaccess.data_intelligence.qc import QcReport, run_qc
from smartaccess.data_intelligence.raw_store import (
    RawStore,
    RawStoreError,
    RawVerification,
)
from smartaccess.shared.contracts import (
    DataAssetManifest,
    DataAssetSource,
    DerivedRef,
    QcSummary,
    RawObjectRef,
)
from smartaccess.shared.contracts.revision import compute_revision

SCHEMAS_DIR = "data_assets/schemas"
DERIVED_DIR = "data_assets/derived"
OUTPUT_FILENAME = "output.json"
QC_FILENAME = "qc.json"


@dataclass(frozen=True, slots=True)
class ReparseItem:
    """一条解析记录的全量重建比对结果。"""

    asset_id: str
    parser: str
    expected_output_hash: str | None
    actual_output_hash: str | None
    stored_output_hash: str | None
    qc_status: str | None
    # match：三处哈希一致；mismatch：不一致；error：原始对象 / parser / 文件本身出错
    status: str
    detail: str = ""
    repaired: bool = False

    @property
    def ok(self) -> bool:
        return self.status in {"match", "repaired"}

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "parser": self.parser,
            "expected_output_hash": self.expected_output_hash,
            "actual_output_hash": self.actual_output_hash,
            "stored_output_hash": self.stored_output_hash,
            "qc_status": self.qc_status,
            "status": self.status,
            "detail": self.detail,
            "repaired": self.repaired,
        }


@dataclass(frozen=True, slots=True)
class ReparseReport:
    """``reparse --all`` 的汇总。"""

    items: tuple[ReparseItem, ...]
    skipped_assets: int
    raw_verification: tuple[RawVerification, ...] = ()

    @property
    def mismatches(self) -> list[ReparseItem]:
        return [item for item in self.items if item.status == "mismatch"]

    @property
    def errors(self) -> list[ReparseItem]:
        return [item for item in self.items if item.status == "error"]

    @property
    def broken_raw(self) -> list[RawVerification]:
        return [item for item in self.raw_verification if not item.ok]

    @property
    def ok(self) -> bool:
        """全部记录可重建且哈希一致、原始对象完好。"""

        return not self.mismatches and not self.errors and not self.broken_raw

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checked": len(self.items),
            "matched": sum(1 for item in self.items if item.status == "match"),
            "repaired": sum(1 for item in self.items if item.repaired),
            "mismatched": len(self.mismatches),
            "errors": len(self.errors),
            "skipped_assets": self.skipped_assets,
            "raw_checked": len(self.raw_verification),
            "raw_broken": [
                {"sha256": item.sha256, "path": str(item.path), "errors": list(item.errors)}
                for item in self.broken_raw
            ],
            "items": [item.to_dict() for item in self.items],
        }


@dataclass(frozen=True, slots=True)
class IngestResult:
    """入库结果。"""

    manifest: DataAssetManifest
    created: bool


@dataclass(frozen=True, slots=True)
class ParseResult:
    """解析结果；``ok`` 为 False 时 ``error`` 给出结构化原因。"""

    ok: bool
    asset_id: str
    parser: str | None = None
    parser_id: str | None = None
    version: str | None = None
    config_hash: str | None = None
    output_hash: str | None = None
    schema_ref: str | None = None
    output: dict[str, Any] | None = None
    qc: QcReport | None = None
    error: dict[str, Any] | None = None
    output_path: Path | None = None
    created: bool = False

    def to_dict(self) -> dict[str, Any]:
        """返回 JSON 安全的投影（不含 output，体积大，由调用方按需附带）。"""

        return {
            "ok": self.ok,
            "asset_id": self.asset_id,
            "parser": self.parser,
            "parser_id": self.parser_id,
            "version": self.version,
            "config_hash": self.config_hash,
            "output_hash": self.output_hash,
            "schema_ref": self.schema_ref,
            "qc": self.qc.to_dict() if self.qc is not None else None,
            "error": self.error,
            "output_path": str(self.output_path) if self.output_path else None,
            "created": self.created,
        }


class DataIntelligenceService:
    """把原始库、清单、parser 注册表与 QC 串成一条可复现的流水线。"""

    def __init__(
        self,
        workspace_dir: Path,
        *,
        registry: ParserRegistry | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化服务。

        Args:
            workspace_dir: 工作区目录。
            registry: 自定义注册表；为空时用内置版本 + 工作区已安装版本。
            clock: 可注入的当前时间（测试用）。
        """

        self._workspace = Path(workspace_dir)
        self._now = clock or (lambda: datetime.now(timezone.utc))
        self.raw = RawStore(self._workspace)
        self.manifests = ManifestStore(self._workspace)
        self.registry = registry if registry is not None else ParserRegistry.builtin()
        if registry is None:
            self.registry.load_installed(self._workspace / PARSERS_DIR)

    @property
    def workspace_dir(self) -> Path:
        return self._workspace

    # ------------------------------------------------------------- ingest
    def ingest_file(
        self,
        path: Path,
        *,
        instrument_id: str,
        run_session_id: str | None = None,
        sample_id: str | None = None,
        experiment_id: str | None = None,
        workflow_id: str | None = None,
        relative_path: str | None = None,
        data_product: str | None = None,
        acquired_at: datetime | None = None,
        asset_id: str | None = None,
        collector_id: str | None = None,
        watcher_name: str | None = None,
        data_type: str | None = None,
    ) -> IngestResult:
        """把一个文件入库并写 manifest。

        Args:
            path: 原始文件路径。
            instrument_id: 产出该文件的仪器；必填，缺了就拒绝入库。
            run_session_id: 产出它的运行会话；与 ``relative_path`` 一起给出时资产 ID 确定性生成。
            sample_id: 样品 ID。
            experiment_id: 实验 ID。
            workflow_id: 工作流 ID。
            relative_path: 在运行目录内的相对路径。
            data_product: 对应能力描述里的 ``data_products[].id``。
            acquired_at: 文件采集时间；缺省取文件 mtime。
            asset_id: 显式资产 ID。
            collector_id: 数据采集监听器身份（自动入库的资产才有）。
            watcher_name: 产生它的监听器名。
            data_type: SmartDataHub 数据分类。

        Returns:
            入库结果；同 ID 同内容重复入库返回 ``created=False``。

        Raises:
            DataAssetError: 文件不存在、缺仪器、同 ID 不同内容（``asset_conflict``）。
        """

        source_path = Path(path)
        if not source_path.is_file():
            raise DataAssetError(
                "file_not_found", f"no such file: {source_path}", {"path": str(source_path)}
            )
        if not instrument_id or not instrument_id.strip():
            raise DataAssetError(
                "instrument_required", "instrument_id is required to ingest a data asset"
            )
        payload = source_path.read_bytes()
        obj = self.raw.put(payload)
        stat = source_path.stat()
        resolved_asset_id = asset_id or (
            run_artifact_asset_id(run_session_id, relative_path)
            if run_session_id and relative_path
            else new_asset_id(self._now())
        )
        existing = self.manifests.get(resolved_asset_id)
        if existing is not None:
            if existing.raw.sha256 == obj.sha256:
                return IngestResult(existing, created=False)
            raise DataAssetError(
                "asset_conflict",
                f"asset {resolved_asset_id} already exists with different content; "
                "ingest with a new asset_id",
                {"asset_id": resolved_asset_id, "existing_sha256": existing.raw.sha256},
            )
        moment = acquired_at or datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        suffix = source_path.suffix.lower().lstrip(".") or "bin"
        manifest = DataAssetManifest(
            asset_id=resolved_asset_id,
            instrument_id=instrument_id,
            sample_id=sample_id,
            experiment_id=experiment_id,
            run_session_id=run_session_id,
            data_product=data_product,
            format=suffix,
            raw=RawObjectRef(
                path=obj.relative_path,
                sha256=obj.sha256,
                bytes=obj.bytes,
                original_name=source_path.name,
                acquired_at=moment,
            ),
            source=DataAssetSource(
                path=str(source_path.resolve()),
                run_session_id=run_session_id,
                relative_path=relative_path,
                workflow_id=workflow_id,
                experiment_id=experiment_id,
                collector_id=collector_id,
                watcher_name=watcher_name,
                data_type=data_type,
            ),
            ingested_at=self._now(),
        )
        self.manifests.save(manifest)
        return IngestResult(manifest, created=True)

    def get_manifest(self, asset_id: str) -> DataAssetManifest | None:
        """按 ID 读 manifest。"""

        return self.manifests.get(asset_id)

    def list_manifests(self, instrument_id: str | None = None) -> list[DataAssetManifest]:
        """列出 manifest，可按仪器过滤。"""

        manifests = self.manifests.list_all()
        if instrument_id is None:
            return manifests
        return [item for item in manifests if item.instrument_id == instrument_id]

    # -------------------------------------------------------------- parse
    def derived_dir(self, asset_id: str, spec: ParserSpec) -> Path:
        """返回某 parser 版本对某资产的输出目录。"""

        return self._workspace.joinpath(
            *self._derived_relative_dir(asset_id, spec).split("/")
        )

    def _derived_relative_dir(self, asset_id: str, spec: ParserSpec) -> str:
        return (
            f"{DERIVED_DIR}/{asset_id}/{spec.id}/{spec.version}/"
            f"{spec.config_hash.removeprefix('sha256:')}"
        )

    def parse(
        self,
        asset_id: str,
        *,
        parser_id: str | None = None,
        version: str | None = None,
        force: bool = False,
    ) -> ParseResult:
        """解析一个已入库的资产。

        parser 的选择顺序：显式 ``parser_id`` / ``version`` → 按文件扩展名匹配唯一格式。
        同一 ``(raw, parser, config)`` 已有结果且哈希一致时直接复用（``created=False``）。
        ``force=True`` 跳过缓存从头重算并重新落盘（UI 的「重新解析」）。

        Raises:
            DataAssetError: 资产不存在。
            ParserError: 没有合适的 parser / 显式指定的 parser 不存在。
        """

        manifest = self.manifests.get(asset_id)
        if manifest is None:
            raise DataAssetError("asset_not_found", f"no data asset {asset_id!r}")
        spec = self.registry.resolve(
            parser_id=parser_id, version=version, filename=manifest.raw.original_name
        )
        failed = ParseResult(
            ok=False,
            asset_id=asset_id,
            parser=spec.key,
            parser_id=spec.id,
            version=spec.version,
            config_hash=spec.config_hash,
            schema_ref=spec.schema_ref,
        )
        try:
            data = self.raw.read(manifest.raw.sha256)
        except RawStoreError as exc:
            return replace(failed, error=_error(exc.code, str(exc), exc.details))
        try:
            output, qc, output_hash = self._compute(data, spec)
        except ParseError as exc:
            return replace(failed, error=_error(exc.code, str(exc), exc.details))

        output_dir = self.derived_dir(asset_id, spec)
        output_path = output_dir / OUTPUT_FILENAME
        existing = manifest.find_derived(spec.key, spec.config_hash)
        if (
            not force
            and existing is not None
            and existing.output_hash == output_hash
            and output_path.is_file()
        ):
            cached = _read_output(output_path)
            if cached is not None and compute_revision(cached, domain="data_output") == output_hash:
                return ParseResult(
                    ok=True,
                    asset_id=asset_id,
                    parser=spec.key,
                    parser_id=spec.id,
                    version=spec.version,
                    config_hash=spec.config_hash,
                    output_hash=output_hash,
                    schema_ref=spec.schema_ref,
                    output=cached,
                    qc=qc,
                    output_path=output_path,
                    created=False,
                )

        self._write_derived(manifest, spec, output=output, qc=qc, output_hash=output_hash)
        return ParseResult(
            ok=True,
            asset_id=asset_id,
            parser=spec.key,
            parser_id=spec.id,
            version=spec.version,
            config_hash=spec.config_hash,
            output_hash=output_hash,
            schema_ref=spec.schema_ref,
            output=output,
            qc=qc,
            output_path=output_path,
            created=True,
        )

    def _compute(self, data: bytes, spec: ParserSpec) -> tuple[dict[str, Any], QcReport, str]:
        """从原始字节重算输出、QC 与 output_hash；不读写任何缓存。"""

        return compute_parse(data, spec)

    def _write_derived(
        self,
        manifest: DataAssetManifest,
        spec: ParserSpec,
        *,
        output: Mapping[str, Any],
        qc: QcReport,
        output_hash: str,
    ) -> DerivedRef:
        """落盘 output.json / qc.json 并把解析记录回写到 manifest。"""

        output_dir = self.derived_dir(manifest.asset_id, spec)
        _atomic_write_json(output_dir / OUTPUT_FILENAME, output)
        _atomic_write_json(output_dir / QC_FILENAME, qc.to_dict())
        derived = DerivedRef(
            parser=spec.key,
            config_hash=spec.config_hash,
            output_hash=output_hash,
            schema_ref=spec.schema_ref,
            qc=QcSummary(status=qc.status, warnings=qc.warnings, failures=qc.failures),
            output_path=f"{self._derived_relative_dir(manifest.asset_id, spec)}/{OUTPUT_FILENAME}",
            parsed_at=self._now(),
        )
        kept = [
            item
            for item in manifest.derived
            if not (item.parser == spec.key and item.config_hash == spec.config_hash)
        ]
        self.manifests.save(manifest.model_copy(update={"derived": [*kept, derived]}))
        return derived

    # ------------------------------------------------------------ reparse
    def reparse_all(
        self,
        *,
        verify_objects: bool = True,
        repair: bool = False,
    ) -> ReparseReport:
        """全量重建：对每条解析记录从原始字节重算，并与 manifest / 落盘输出逐条比对。

        三处哈希必须一致：manifest 记录的 ``output_hash``、``output.json`` 内容哈希、
        现在重算出的哈希。任何一处不同都是 ``mismatch``；原始对象、parser 或文件本身出错是 ``error``。

        Args:
            verify_objects: 同时校验全部原始对象。
            repair: 把不一致的记录按重算结果重新落盘并回写 manifest（``repaired``）。

        Returns:
            汇总报告；``ok`` 为 True 时整个工作区的解析结果都可复现。
        """

        items: list[ReparseItem] = []
        skipped = 0
        for manifest in self.manifests.list_all():
            if not manifest.derived:
                skipped += 1
                continue
            for derived in manifest.derived:
                items.append(self._reparse_item(manifest, derived, repair=repair))
        raw_verification = tuple(self.verify_raw()) if verify_objects else ()
        return ReparseReport(tuple(items), skipped, raw_verification)

    def _reparse_item(
        self, manifest: DataAssetManifest, derived: DerivedRef, *, repair: bool
    ) -> ReparseItem:
        def item(status: str, detail: str = "", **overrides: Any) -> ReparseItem:
            kwargs: dict[str, Any] = {
                "asset_id": manifest.asset_id,
                "parser": derived.parser,
                "expected_output_hash": derived.output_hash,
                "actual_output_hash": None,
                "stored_output_hash": None,
                "qc_status": None,
                "status": status,
                "detail": detail,
            }
            kwargs.update(overrides)
            return ReparseItem(**kwargs)

        parser_id, _, version = derived.parser.partition("@")
        spec = self.registry.get(parser_id, version)
        if spec is None:
            return item("error", f"parser {derived.parser} is not registered")
        if spec.config_hash != derived.config_hash:
            return item(
                "error",
                f"parser {derived.parser} config changed: manifest {derived.config_hash[:19]}, "
                f"registry {spec.config_hash[:19]}",
            )
        try:
            data = self.raw.read(manifest.raw.sha256)
        except RawStoreError as exc:
            return item("error", f"raw object unreadable: {exc.code}")
        try:
            output, qc, actual = self._compute(data, spec)
        except ParseError as exc:
            return item("error", f"parser failed: {exc.code}: {exc}")

        stored_path = self._workspace.joinpath(*derived.output_path.split("/"))
        stored = _read_output(stored_path) if stored_path.is_file() else None
        stored_hash = (
            compute_revision(stored, domain="data_output") if stored is not None else None
        )
        consistent = actual == derived.output_hash == stored_hash
        base = {
            "actual_output_hash": actual,
            "stored_output_hash": stored_hash,
            "qc_status": qc.status,
        }
        if consistent:
            return item("match", **base)
        if not repair:
            return item("mismatch", "rebuilt output differs from the recorded one", **base)
        self._write_derived(manifest, spec, output=output, qc=qc, output_hash=actual)
        return item("repaired", "rebuilt and overwrote the divergent output", repaired=True, **base)

    # ------------------------------------------------------------ verify
    def verify_raw(self) -> list[RawVerification]:
        """校验全部 manifest 指向的原始对象；同一对象只校验一次。"""

        digests = sorted({item.raw.sha256 for item in self.manifests.list_all()})
        return [self.raw.verify(digest) for digest in digests]

    def publish_schemas(self) -> list[Path]:
        """把每个 parser 的输出 JSON Schema 发布到 ``data_assets/schemas/``（内容变化才重写）。"""

        published: list[Path] = []
        for spec in self.registry.list_specs():
            name = spec.schema_ref.rsplit("/", 1)[-1]
            target = self._workspace / SCHEMAS_DIR / name
            document = {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "$id": spec.schema_ref,
                **schema_document(spec),
            }
            if target.is_file():
                try:
                    if json.loads(target.read_text(encoding="utf-8")) == document:
                        continue
                except ValueError:
                    pass
            _atomic_write_json(target, document)
            published.append(target)
        return published


def compute_parse(data: bytes, spec: ParserSpec) -> tuple[dict[str, Any], QcReport, str]:
    """从原始字节重算输出、QC 与 output_hash；不读写任何缓存。

    数据服务、parser 评测器（M3-8）与灰度激活校验共用同一口径：同一份字节、同一份 spec → 同一结果。
    解析失败抛引擎的 ``ParseError``，由调用方决定是记为用例失败还是报错。
    """

    engine = engine_for(spec.kind)
    config = engine.config_model.model_validate(spec.config)
    output: dict[str, Any] = engine.parse(data, config)
    output = {**output, "parser": spec.key, "config_hash": spec.config_hash}
    qc = run_qc(output, spec=spec)
    return output, qc, compute_revision(output, domain="data_output")


def _error(code: str, message: str, details: Mapping[str, Any] | None) -> dict[str, Any]:
    return {"code": code, "message": message, "details": dict(details or {})}


def _read_output(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
