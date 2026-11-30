"""``smartaccess-eval`` 命令行。

三个子命令：

- ``list``：列出全部 eval case；
- ``run``：运行一个或全部 case，``--json`` 输出结构化结果；
- ``baseline``：重复运行并采集基线，``--repeat`` 控制次数。

退出码：``0`` 全部通过（基线场景要求稳定），``1`` 有失败或不稳定，``2`` 用法错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from smartaccess.eval.baseline import collect_baseline
from smartaccess.eval.runner import iter_case_paths, run_case

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2

SCHEMA_VERSION = 1


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器。"""

    parser = argparse.ArgumentParser(
        prog="smartaccess-eval",
        description="运行 SmartAccess eval case 或采集基线。",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser("list", help="列出全部 eval case")
    list_parser.add_argument("--json", action="store_true", help="输出 JSON")

    run = sub.add_parser("run", help="运行 eval case")
    run.add_argument("cases", nargs="*", help="case 路径；省略时需配合 --all")
    run.add_argument("--all", action="store_true", help="运行全部 case")
    run.add_argument("--json", action="store_true", help="输出 JSON")

    baseline = sub.add_parser("baseline", help="重复运行并采集基线")
    baseline.add_argument("cases", nargs="*", help="case 路径；省略时需配合 --all")
    baseline.add_argument("--all", action="store_true", help="采集全部 case")
    baseline.add_argument("--repeat", type=int, default=5, help="每个 case 重复次数")
    baseline.add_argument("--output", default="workspace/rsi/baseline", help="输出根目录")
    baseline.add_argument("--instrument-id", default=None, help="设备 ID，缺省从 case 推导")
    baseline.add_argument("--json", action="store_true", help="输出 JSON")

    return parser


def _case_paths(args: argparse.Namespace) -> list[Path]:
    if args.all:
        return list(iter_case_paths())
    if not args.cases:
        raise SystemExit(EXIT_USAGE)
    return [Path(item) for item in args.cases]


def _print_human(results: Sequence[Any]) -> None:
    for result in results:
        mark = "PASS" if result.passed else "FAIL"
        print(f"{mark}  {result.scenario_id}  ({result.duration_seconds:.3f}s)")
        if result.error:
            print(f"     error: {result.error}")
        for check in result.checks:
            if not check.passed:
                print(f"     - {check.name}: {check.detail}")
    passed = sum(1 for result in results if result.passed)
    print(f"\n{passed} passed, {len(results) - passed} failed")


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _cmd_list(args: argparse.Namespace) -> int:
    if getattr(args, "json", False):
        _print_json(
            {
                "schema_version": SCHEMA_VERSION,
                "kind": "eval_case_list",
                "cases": [
                    {"path": str(path), "name": path.stem} for path in iter_case_paths()
                ],
            }
        )
    else:
        for path in iter_case_paths():
            print(f"{path.stem}  {path}")
    return EXIT_OK


def _cmd_run(args: argparse.Namespace) -> int:
    paths = _case_paths(args)
    results = [run_case(path) for path in paths]
    payload = {
        "schema_version": SCHEMA_VERSION,
        "kind": "eval_run",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "passed": all(result.passed for result in results),
        "results": [result.to_dict() for result in results],
    }
    if args.json:
        _print_json(payload)
    else:
        _print_human(results)
    return EXIT_OK if payload["passed"] else EXIT_FAIL


def _cmd_baseline(args: argparse.Namespace) -> int:
    paths = _case_paths(args)
    collection = collect_baseline(
        paths,
        repeat=args.repeat,
        output_dir=args.output,
        instrument_id=args.instrument_id,
    )
    payload = collection.to_dict()
    for report in collection.reports.values():
        if report.path is not None:
            payload.setdefault("paths", {})[report.instrument_id] = str(report.path)

    if args.json:
        _print_json(payload)
    else:
        stable = "yes" if collection.stable else "NO"
        print(f"baseline  repeat={args.repeat}  stable={stable}")
        for report in collection.reports.values():
            print(f"  [{report.instrument_id}]")
            for case in report.cases.values():
                records = case.metrics.get("trace_records", {})
                print(
                    f"    {case.scenario_id}  pass_rate={case.pass_rate:.3f}  "
                    f"trace_records mean={records.get('mean', 0)} cv={records.get('cv', 0)}"
                )
            if report.path is not None:
                print(f"    -> {report.path}")
    return EXIT_OK if collection.stable else EXIT_FAIL


def main(argv: Sequence[str] | None = None) -> int:
    """命令行入口。

    Args:
        argv: 参数列表；为空时读取 ``sys.argv``。

    Returns:
        退出码。
    """

    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "list": _cmd_list,
        "run": _cmd_run,
        "baseline": _cmd_baseline,
    }
    return handlers[args.command](args)


def entrypoint() -> None:
    """``pyproject.toml`` 使用的入口。"""

    sys.exit(main())


if __name__ == "__main__":  # pragma: no cover
    entrypoint()
