"""``smartaccess-data`` 命令行：数据资产的入库、解析、校验。

子命令：

- ``ingest <path> --instrument <id>``：把文件放进只读原始库并写 manifest；
- ``list``：列出数据资产（可按仪器过滤）；
- ``parse <asset_id>``：用版本化 parser 解析，输出 QC 结论；
- ``parsers``：列出已注册的 parser 版本；
- ``verify``：校验全部 manifest 指向的原始对象未被改动。
- ``reparse --all``：对每条解析记录从原始字节全量重建，与 manifest / 落盘输出逐条比对；
  ``--verify`` 同时校验原始对象，``--repair`` 把不一致的记录按重算结果重新落盘。

退出码：``0`` 成功，``1`` 业务失败（解析错误、校验不过、资产不存在），``2`` 用法错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from smartaccess.data_intelligence.manifest import DataAssetError
from smartaccess.data_intelligence.parser_registry import ParserError
from smartaccess.data_intelligence.raw_store import RawStoreError
from smartaccess.data_intelligence.service import DataIntelligenceService
from smartaccess.shared.config.settings import AppSettings

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2

SCHEMA_VERSION = 1


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器。"""

    parser = argparse.ArgumentParser(
        prog="smartaccess-data",
        description="SmartAccess 数据智能：入库、解析、校验数据资产。",
    )
    parser.add_argument(
        "--workspace",
        default=None,
        help="工作区目录；缺省取 SMARTACCESS_WORKSPACE_DIR 或 .env",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ingest = sub.add_parser("ingest", help="把文件入库为数据资产")
    ingest.add_argument("path", help="原始文件路径")
    ingest.add_argument("--instrument", required=True, help="产出该文件的仪器 ID")
    ingest.add_argument("--session", default=None, help="运行会话 ID")
    ingest.add_argument("--sample", default=None, help="样品 ID")
    ingest.add_argument("--experiment", default=None, help="实验 ID")
    ingest.add_argument("--workflow", default=None, help="工作流 ID")
    ingest.add_argument("--relative", default=None, help="在运行目录内的相对路径")
    ingest.add_argument("--data-product", default=None, help="能力描述里的 data_products[].id")
    ingest.add_argument("--json", action="store_true", help="输出 JSON")

    listing = sub.add_parser("list", help="列出数据资产")
    listing.add_argument("--instrument", default=None, help="按仪器过滤")
    listing.add_argument("--json", action="store_true", help="输出 JSON")

    parse = sub.add_parser("parse", help="解析数据资产")
    parse.add_argument("asset_id", help="资产 ID")
    parse.add_argument("--parser", default=None, help="parser id（如 spectrum.csv）")
    parse.add_argument("--version", default=None, help="parser 版本（如 1.0.0）")
    parse.add_argument("--json", action="store_true", help="输出 JSON")
    parse.add_argument(
        "--no-output", action="store_true", help="JSON 模式下省略完整解析输出，只留摘要"
    )

    parsers = sub.add_parser("parsers", help="列出已注册 parser 版本")
    parsers.add_argument("--json", action="store_true", help="输出 JSON")

    verify = sub.add_parser("verify", help="校验原始对象完整性")
    verify.add_argument("--json", action="store_true", help="输出 JSON")

    reparse = sub.add_parser("reparse", help="全量重建解析结果并逐条比对")
    reparse.add_argument("--all", action="store_true", required=True, help="遍历全部数据资产")
    reparse.add_argument("--verify", action="store_true", help="同时校验原始对象")
    reparse.add_argument("--repair", action="store_true", help="把不一致的记录按重算结果重新落盘")
    reparse.add_argument("--json", action="store_true", help="输出 JSON")

    return parser


def _service(workspace: str | Path | None) -> DataIntelligenceService:
    root = Path(workspace) if workspace else AppSettings.from_env().workspace_dir
    service = DataIntelligenceService(root)
    service.publish_schemas()
    return service


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _fail(code: str, message: str, details: dict[str, Any] | None, as_json: bool) -> int:
    if as_json:
        _print_json(
            {
                "schema_version": SCHEMA_VERSION,
                "ok": False,
                "error": {"code": code, "message": message, "details": dict(details or {})},
            }
        )
    else:
        print(f"error[{code}]: {message}", file=sys.stderr)
    return EXIT_FAIL


def _summary(manifest) -> dict[str, Any]:
    return {
        "asset_id": manifest.asset_id,
        "instrument_id": manifest.instrument_id,
        "sample_id": manifest.sample_id,
        "run_session_id": manifest.run_session_id,
        "format": manifest.format,
        "original_name": manifest.raw.original_name,
        "sha256": manifest.raw.sha256,
        "bytes": manifest.raw.bytes,
        "acquired_at": manifest.raw.acquired_at.isoformat(),
        "qc": manifest.worst_qc(),
        "derived": [
            {
                "parser": item.parser,
                "config_hash": item.config_hash,
                "output_hash": item.output_hash,
                "qc": item.qc.status,
            }
            for item in manifest.derived
        ],
    }


def _cmd_ingest(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        service = _service(args.workspace)
        result = service.ingest_file(
            Path(args.path),
            instrument_id=args.instrument,
            run_session_id=args.session,
            sample_id=args.sample,
            experiment_id=args.experiment,
            workflow_id=args.workflow,
            relative_path=args.relative,
            data_product=args.data_product,
        )
    except (DataAssetError, ParserError, RawStoreError) as exc:
        return _fail(exc.code, str(exc), exc.details, as_json)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "kind": "data_ingest",
        "ok": True,
        "created": result.created,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        **_summary(result.manifest),
    }
    if as_json:
        _print_json(payload)
    else:
        verb = "ingested" if result.created else "already ingested"
        manifest = result.manifest
        print(
            f"{verb}  {manifest.asset_id}  {manifest.raw.sha256[:12]}  "
            f"{manifest.raw.original_name}"
        )
    return EXIT_OK


def _cmd_list(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        service = _service(args.workspace)
        manifests = service.list_manifests(args.instrument)
    except (DataAssetError, ParserError, RawStoreError) as exc:
        return _fail(exc.code, str(exc), exc.details, as_json)
    items = [_summary(item) for item in manifests]
    if as_json:
        _print_json(
            {
                "schema_version": SCHEMA_VERSION,
                "kind": "data_asset_list",
                "ok": True,
                "total": len(items),
                "assets": items,
            }
        )
    else:
        for item in items:
            print(
                f"{item['asset_id']}  {item['format']:>4}  "
                f"qc={item['qc'] or '-':<4}  {item['original_name']}"
            )
        print(f"\n{len(items)} asset(s)")
    return EXIT_OK


def _cmd_parse(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        service = _service(args.workspace)
        result = service.parse(args.asset_id, parser_id=args.parser, version=args.version)
    except (DataAssetError, ParserError, RawStoreError) as exc:
        return _fail(exc.code, str(exc), exc.details, as_json)
    if not result.ok:
        return _fail(
            result.error["code"],
            result.error["message"],
            result.error.get("details"),
            as_json,
        )
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": "data_parse",
        **result.to_dict(),
        "output_path": str(result.output_path) if result.output_path else None,
    }
    if as_json and not args.no_output and result.output is not None:
        payload["output"] = result.output
    if as_json:
        _print_json(payload)
    else:
        print(f"parser        {result.parser}")
        print(f"output_hash   {result.output_hash}")
        print(f"schema        {result.schema_ref}")
        print(f"qc            {result.qc.status if result.qc else '-'}")
        for warning in result.qc.warnings if result.qc else []:
            print(f"  warn: {warning}")
        for failure in result.qc.failures if result.qc else []:
            print(f"  FAIL: {failure}")
        if result.output is not None:
            print(f"points        {result.output.get('n_points')}")
            print(f"peaks         {len(result.output.get('peaks') or [])}")
        print(f"output        {result.output_path}")
        if not result.created:
            print("(cached: identical raw + parser + config)")
    return EXIT_OK


def _cmd_parsers(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        service = _service(args.workspace)
        specs = service.registry.list_specs()
    except (DataAssetError, ParserError, RawStoreError) as exc:
        return _fail(exc.code, str(exc), exc.details, as_json)
    items = [spec.public_dict() for spec in specs]
    if as_json:
        _print_json({"schema_version": SCHEMA_VERSION, "kind": "parser_list", "ok": True, "parsers": items})
    else:
        for item in items:
            print(f"{item['key']:<24} {item['kind']:<14} {','.join(item['formats']):<10} {item['schema_ref']}")
    return EXIT_OK


def _cmd_verify(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        service = _service(args.workspace)
        results = service.verify_raw()
    except (DataAssetError, ParserError, RawStoreError) as exc:
        return _fail(exc.code, str(exc), exc.details, as_json)
    broken = [item for item in results if not item.ok]
    payload = {
        "schema_version": SCHEMA_VERSION,
        "kind": "data_raw_verify",
        "ok": not broken,
        "checked": len(results),
        "broken": [
            {"sha256": item.sha256, "path": str(item.path), "errors": list(item.errors)}
            for item in broken
        ],
    }
    if as_json:
        _print_json(payload)
    else:
        print(f"raw objects  checked={len(results)}  broken={len(broken)}")
        for item in broken:
            print(f"  {item.sha256[:12]}  {'; '.join(item.errors)}")
    return EXIT_OK if not broken else EXIT_FAIL


def _cmd_reparse(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    try:
        service = _service(args.workspace)
        report = service.reparse_all(
            verify_objects=bool(args.verify), repair=bool(args.repair)
        )
    except (DataAssetError, ParserError, RawStoreError) as exc:
        return _fail(exc.code, str(exc), exc.details, as_json)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "kind": "data_reparse",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "repair": bool(args.repair),
        **report.to_dict(),
    }
    if as_json:
        _print_json(payload)
    else:
        print(
            f"reparse  checked={len(report.items)}  matched="
            f"{sum(1 for item in report.items if item.status == 'match')}  "
            f"repaired={sum(1 for item in report.items if item.repaired)}  "
            f"mismatched={len(report.mismatches)}  errors={len(report.errors)}  "
            f"skipped_assets={report.skipped_assets}  raw_broken={len(report.broken_raw)}"
        )
        for item in report.items:
            if item.status in {"match"}:
                continue
            print(f"  [{item.status}] {item.asset_id}  {item.parser}  {item.detail}")
            if item.status == "mismatch":
                print(f"      manifest {item.expected_output_hash}")
                print(f"      rebuilt  {item.actual_output_hash}")
                print(f"      stored   {item.stored_output_hash}")
        for broken in report.broken_raw:
            print(f"  [raw_broken] {broken.sha256[:12]}  {'; '.join(broken.errors)}")
        if report.ok:
            print("all derived outputs are reproducible")
    return EXIT_OK if report.ok else EXIT_FAIL


def main(argv: list[str] | None = None) -> int:
    """命令行入口。

    Args:
        argv: 参数列表；缺省取 ``sys.argv[1:]``。

    Returns:
        退出码。
    """

    args = build_parser().parse_args(argv)
    handlers = {
        "ingest": _cmd_ingest,
        "list": _cmd_list,
        "parse": _cmd_parse,
        "parsers": _cmd_parsers,
        "verify": _cmd_verify,
        "reparse": _cmd_reparse,
    }
    return handlers[args.command](args)


def entrypoint() -> None:
    """``pyproject`` 脚本入口。"""

    raise SystemExit(main())


if __name__ == "__main__":  # pragma: no cover
    entrypoint()
