"""数据资产页面视图模型。

只做投影与错误归一：所有事实来自 ``facade.data_intelligence``，页面不直接碰服务对象。
服务层异常统一转成带错误码的 ``ValueError``，页面只管展示。
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from smartaccess.data_intelligence.manifest import DataAssetError
from smartaccess.data_intelligence.parser_registry import ParserError
from smartaccess.data_intelligence.raw_store import RawStoreError
from smartaccess.shared.contracts.data_asset import DataAssetManifest, manifest_to_public_dict

from .base import ViewModel

QC_LABELS = {"pass": "通过", "warn": "警告", "fail": "失败"}
DATA_TYPE_LABELS = {
    "device_log": "日志",
    "sample_record": "样品记录",
    "report": "报告",
    "result_data": "结果数据",
    "other": "其它",
}


def _local_time(value: datetime | str | None) -> str:
    if value in (None, ""):
        return ""
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return moment.astimezone().strftime("%Y-%m-%d %H:%M:%S")


class DataPageViewModel(ViewModel):
    """数据资产页面与数据智能服务之间的投影层。"""

    @property
    def service(self):
        """返回门面持有的数据智能服务。"""

        service = self._facade.data_intelligence
        if service is None:  # pragma: no cover - build_runtime_facade 总是装配
            raise RuntimeError("数据智能服务未装配")
        return service

    @property
    def workspace_dir(self) -> Path:
        return self._facade.workspace_dir()

    def instruments(self) -> list[str]:
        """返回有资产的仪器与已接入仪器的并集。"""

        ids = {item.instrument_id for item in self.service.list_manifests()}
        ids.update(profile.profile_id for profile in self._facade.list_instruments())
        return sorted(ids)

    def list_assets(self, instrument_id: str | None = None, query: str = "") -> list[dict[str, Any]]:
        """返回资产行；按入库时间倒序，可按仪器与关键字过滤。"""

        needle = (query or "").strip().lower()
        rows: list[dict[str, Any]] = []
        for manifest in self.service.list_manifests(instrument_id or None):
            source = manifest.source
            if manifest.run_session_id:
                origin = f"运行 {manifest.run_session_id}"
            elif source is not None and source.watcher_name:
                origin = f"采集 · {source.watcher_name}"
            else:
                origin = "外部文件"
            parsers = ", ".join(item.parser for item in manifest.derived) or "—"
            qc = manifest.worst_qc()
            row = {
                "asset_id": manifest.asset_id,
                "original_name": manifest.raw.original_name,
                "instrument_id": manifest.instrument_id,
                "sample_id": manifest.sample_id or "",
                "format": manifest.format,
                "bytes": manifest.raw.bytes,
                "size_label": _size_label(manifest.raw.bytes),
                "qc": qc,
                "qc_label": QC_LABELS.get(qc or "", "未解析"),
                "origin": origin,
                "parsers": parsers,
                "acquired_at": _local_time(manifest.raw.acquired_at),
                "ingested_at": _local_time(manifest.ingested_at),
                "sha256": manifest.raw.sha256,
            }
            haystack = " ".join(
                str(row.get(key, ""))
                for key in ("original_name", "instrument_id", "sample_id", "asset_id", "sha256", "origin")
            ).lower()
            if needle and needle not in haystack:
                continue
            rows.append(row)
        return rows

    def summary(self) -> dict[str, int]:
        """返回资产统计：总数、已解析、QC 通过 / 警告 / 失败。"""

        manifests = self.service.list_manifests()
        counts = {"assets": len(manifests), "parsed": 0, "pass": 0, "warn": 0, "fail": 0}
        for manifest in manifests:
            if not manifest.derived:
                continue
            counts["parsed"] += 1
            worst = manifest.worst_qc()
            if worst in counts:
                counts[worst] += 1
        return counts

    def detail(self, asset_id: str | None) -> dict[str, Any] | None:
        """返回某资产的 manifest 投影；不存在返回 None。"""

        if not asset_id:
            return None
        manifest = self.service.get_manifest(asset_id)
        return self._detail_dict(manifest) if manifest is not None else None

    def verify_all(self) -> dict[str, Any]:
        """全量复算校验（只读）：对每条解析记录从原始字节重算并比对三处哈希。

        调用 ``reparse_all(verify_objects=True, repair=False)``：不修复、不覆盖任何已有结果；
        在后台线程调用，大批量资产时可能耗时较长。
        """

        report = self.service.reparse_all(verify_objects=True, repair=False)
        payload = report.to_dict()
        payload["assets"] = len(self.service.list_manifests())
        payload["problems"] = [
            item for item in payload["items"] if item["status"] != "match"
        ] + [
            {"asset_id": "-", "parser": "raw", "status": "error", "detail": "; ".join(item["errors"])}
            for item in payload["raw_broken"]
        ]
        return payload

    @staticmethod
    def _detail_dict(manifest: DataAssetManifest) -> dict[str, Any]:
        payload = manifest_to_public_dict(manifest)
        source = manifest.source
        payload["size_label"] = _size_label(manifest.raw.bytes)
        payload["qc"] = manifest.worst_qc()
        payload["qc_label"] = QC_LABELS.get(manifest.worst_qc() or "", "未解析")
        payload["acquired_at"] = _local_time(manifest.raw.acquired_at)
        payload["ingested_at"] = _local_time(manifest.ingested_at)
        payload["origin_label"] = (
            f"运行 {manifest.run_session_id}"
            if manifest.run_session_id
            else (
                f"采集 · {source.watcher_name}（{source.collector_id or '—'}）"
                if source is not None and source.watcher_name
                else "外部文件"
            )
        )
        payload["data_type_label"] = (
            DATA_TYPE_LABELS.get(source.data_type, source.data_type)
            if source is not None and source.data_type
            else ""
        )
        for item in payload.get("derived") or []:
            item["qc_label"] = QC_LABELS.get(item["qc"]["status"], item["qc"]["status"])
            item["parsed_at"] = _local_time(item.get("parsed_at"))
        return payload

    def parsers(self) -> list[dict[str, Any]]:
        """返回已注册 parser 版本（key / kind / formats / config_hash）。"""

        return [spec.public_dict() for spec in self.service.registry.list_specs()]

    def parse(
        self,
        asset_id: str,
        *,
        parser_id: str | None = None,
        version: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """解析 / 重新解析一个资产；失败抛带错误码的 ValueError。"""

        try:
            result = self.service.parse(
                asset_id, parser_id=parser_id, version=version, force=force
            )
        except (DataAssetError, ParserError, RawStoreError) as exc:
            raise ValueError(f"[{exc.code}] {exc}") from exc
        if not result.ok:
            error = result.error or {}
            raise ValueError(f"[{error.get('code', 'parse_failed')}] {error.get('message', '')}".strip())
        payload = result.to_dict()
        payload["output"] = result.output
        payload["qc"] = result.qc.to_dict() if result.qc is not None else None
        payload["qc_label"] = QC_LABELS.get(payload["qc"]["status"], "") if payload["qc"] else ""
        return payload

    def load_output(self, output_path: str | None) -> dict[str, Any] | None:
        """读取落盘的解析输出（用于展示已有结果，不触发重算）。"""

        return self._read_json(output_path)

    def load_qc(self, output_path: str | None) -> dict[str, Any] | None:
        """读取解析输出旁边的 ``qc.json``（含逐条检查）。"""

        if not output_path:
            return None
        parent, _, _ = output_path.rpartition("/")
        return self._read_json(f"{parent}/qc.json" if parent else "qc.json")

    def _read_json(self, relative: str | None) -> dict[str, Any] | None:
        if not relative:
            return None
        path = self.workspace_dir.joinpath(*relative.split("/"))
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    def ingest_file(self, path: Path, instrument_id: str) -> dict[str, Any]:
        """把一个外部文件入库为数据资产。"""

        try:
            result = self.service.ingest_file(Path(path), instrument_id=instrument_id)
        except (DataAssetError, RawStoreError, OSError) as exc:
            raise ValueError(f"[{getattr(exc, 'code', type(exc).__name__)}] {exc}") from exc
        self.changed.emit()
        return self._detail_dict(result.manifest)

    def output_path(self, relative: str | None) -> Path | None:
        if not relative:
            return None
        return self.workspace_dir.joinpath(*relative.split("/"))


def _size_label(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"
