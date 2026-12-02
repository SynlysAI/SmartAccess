"""``smartaccess-evolution`` 命令行：Edge Evolution Runtime 的脚本化入口。

子命令随 M3 里程碑逐步补齐：

- ``freeze-case --session <id> [--split gate|test]``：把一次运行固化为 ``rsi_case``；
- ``list-cases [--json]``：列出工作区里的全部用例与数据集指纹。
- ``list [--json]``：列出提案（intake 结论、评测状态、决策）；
- ``show <proposal_id> [--json]``：查看一条提案的 12 项校验与评测结果；
- ``evaluate <proposal_id> [--wait]``：入队评测（``--wait`` 在当前线程同步评测）。
- ``transition <proposal_id> <target> [--reason] [--confirm-high-risk]``：审批 / 拒绝 / 开始灰度 / 回滚；
- ``status``：当前灰度状态。

命令行使用 stub 站点（不初始化 OCR / 自动化 / AI），只读写工作区文件。
退出码：``0`` 成功，``1`` 业务失败，``2`` 用法错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from smartaccess.shared.config.settings import AppSettings

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2


def _settings(args: argparse.Namespace) -> AppSettings:
    """构造只读写工作区的 stub 站点配置。"""

    return AppSettings(
        workspace_dir=Path(args.workspace) if args.workspace else AppSettings.from_env().workspace_dir,
        automation_provider="stub",
        vision_provider="stub",
        ocr_mode="stub",
        platform_provider="stub",
        ai_text_provider="template",
        ai_vision_provider="template",
    )


def _facade(settings: AppSettings) -> Any:
    from smartaccess.bootstrap import build_runtime_facade

    return build_runtime_facade(settings)


def _print(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器。"""

    parser = argparse.ArgumentParser(
        prog="smartaccess-evolution",
        description="SmartAccess Edge Evolution Runtime：用例固化、评测、审批、灰度与回滚。",
    )
    parser.add_argument(
        "--workspace",
        default=None,
        help="工作区目录；缺省取 SMARTACCESS_WORKSPACE_DIR 或 ./workspace",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    freeze = sub.add_parser("freeze-case", help="把一次运行固化为 rsi_case")
    freeze.add_argument("--session", required=True, help="运行会话 ID")
    freeze.add_argument("--split", choices=["gate", "test"], default="gate", help="数据集切分")
    freeze.add_argument("--case-id", default=None, help="可选用例 ID")
    freeze.add_argument("--title", default=None, help="可选标题")
    freeze.add_argument("--json", action="store_true", help="输出 JSON")

    listing = sub.add_parser("list-cases", help="列出全部 rsi_case")
    listing.add_argument("--json", action="store_true", help="输出 JSON")

    proposals = sub.add_parser("list", help="列出全部提案")
    proposals.add_argument("--json", action="store_true", help="输出 JSON")

    show = sub.add_parser("show", help="查看一条提案")
    show.add_argument("proposal_id", help="提案 ID")
    show.add_argument("--json", action="store_true", help="输出 JSON")

    evaluate = sub.add_parser("evaluate", help="评测一条 candidate 提案")
    evaluate.add_argument("proposal_id", help="提案 ID")
    evaluate.add_argument("--wait", action="store_true", help="在当前线程同步等待评测完成")
    evaluate.add_argument("--json", action="store_true", help="输出 JSON")

    transition = sub.add_parser("transition", help="执行一次生命周期迁移")
    transition.add_argument("proposal_id", help="提案 ID")
    transition.add_argument("target", help="目标状态：validated / approved / canary / rolled_back / rejected / superseded")
    transition.add_argument("--reason", default="", help="理由（拒绝 / 回滚 / 人工越权必填）")
    transition.add_argument("--confirm-high-risk", action="store_true", help="确认有效风险 ≥ R2")
    transition.add_argument("--json", action="store_true", help="输出 JSON")

    status = sub.add_parser("status", help="当前灰度状态")
    status.add_argument("--json", action="store_true", help="输出 JSON")

    return parser


def _freeze_case(args: argparse.Namespace) -> int:
    from smartaccess.runtime.evolution import CaseError, freeze_case_from_session

    facade = _facade(_settings(args))
    try:
        frozen = freeze_case_from_session(
            facade,
            args.session,
            split=args.split,
            case_id=args.case_id,
            title=args.title,
        )
    except CaseError as exc:
        print(f"freeze-case failed: {exc}", file=sys.stderr)
        return EXIT_FAIL
    contract = frozen.contract
    if args.json:
        _print(
            {
                "case_id": contract.case_id,
                "split": contract.split,
                "instrument_id": contract.instrument_id,
                "workflow_id": contract.workflow_id,
                "expected": contract.expected.model_dump(mode="json"),
                "ocr_script": contract.ocr_script,
                "directory": str(frozen.directory),
            }
        )
    else:
        print(
            f"已固化 {contract.case_id}（{contract.split}）→ {frozen.directory}\n"
            f"  设备 {contract.instrument_id} · 工作流 {contract.workflow_id}\n"
            f"  末步期望 {contract.expected.step_id}: {contract.expected.expected_text!r} "
            f"({contract.expected.match_mode})\n"
            f"  OCR 脚本锚点 {len(contract.ocr_script)} 个"
        )
    return EXIT_OK


def _list_cases(args: argparse.Namespace) -> int:
    from smartaccess.runtime.evolution import dataset_revision, load_cases

    workspace = _settings(args).workspace_dir
    cases = load_cases(workspace)
    revision = dataset_revision(case.contract for case in cases) if cases else None
    if args.json:
        _print(
            {
                "dataset_revision": revision,
                "cases": [
                    {
                        "case_id": case.contract.case_id,
                        "split": case.contract.split,
                        "instrument_id": case.contract.instrument_id,
                        "workflow_id": case.contract.workflow_id,
                        "created_from": case.contract.created_from,
                        "directory": str(case.directory),
                    }
                    for case in cases
                ],
            }
        )
        return EXIT_OK
    if not cases:
        print(f"工作区 {workspace} 尚无 rsi_case（用 freeze-case 从一次运行固化）")
        return EXIT_OK
    print(f"数据集指纹 {revision}")
    for case in cases:
        contract = case.contract
        print(
            f"  {contract.case_id:<40} {contract.split:<5} {contract.instrument_id} · "
            f"{contract.workflow_id} ← {contract.created_from}"
        )
    return EXIT_OK


def _list_proposals(args: argparse.Namespace) -> int:
    service = _facade(_settings(args)).evolution
    views = service.list_proposals()
    rows = [view.to_dict() for view in views]
    if args.json:
        _print(rows)
        return EXIT_OK
    if not rows:
        print("尚无提案")
        return EXIT_OK
    for row in rows:
        print(
            f"  {row['proposal_id']:<28} {row['artifact_type']:<9} {row['lifecycle_status']:<10} "
            f"评测 {row['evaluation_status']:<8} 决策 {row.get('decision') or '-':<20} "
            f"风险 {row.get('effective_risk_level')}"
        )
    return EXIT_OK


def _show(args: argparse.Namespace) -> int:
    service = _facade(_settings(args)).evolution
    view = service.get_proposal(args.proposal_id)
    if view is None:
        print(f"提案不存在: {args.proposal_id}", file=sys.stderr)
        return EXIT_FAIL
    run = service.evaluation(args.proposal_id)
    payload = {
        **view.stored.validation,
        "lifecycle_status": view.lifecycle_status,
        "evaluation_status": view.evaluation_status,
        "evaluation": run.to_dict() if run is not None else None,
    }
    if args.json:
        _print(payload)
        return EXIT_OK
    print(
        f"{view.proposal_id} · {view.proposal.artifact_type}/{view.proposal.artifact_id} · "
        f"{view.lifecycle_status} · 风险 {view.effective_risk_level}"
    )
    for check in view.stored.validation.get("checks") or []:
        mark = "✓" if check.get("passed") else "✗"
        print(f"  {mark} {check.get('name')}: {check.get('detail')}")
    for issue in view.stored.validation.get("issues") or []:
        print(f"  ! {issue.get('code')}: {issue.get('message')}")
    if run is None:
        print(f"评测：{view.evaluation_status}")
    else:
        stats = run.statistics or {}
        print(
            f"评测：{run.status} · 决策 {run.decision or '-'} · "
            f"wins {stats.get('wins', '-')} / losses {stats.get('losses', '-')} / "
            f"ties {stats.get('ties', '-')} · p {stats.get('p_value', '-')}"
        )
        for reason in (run.result.decision_reasons if run.result else []):
            print(f"  · {reason}")
    return EXIT_OK


def _evaluate(args: argparse.Namespace) -> int:
    service = _facade(_settings(args)).evolution
    if service.get_proposal(args.proposal_id) is None:
        print(f"提案不存在: {args.proposal_id}", file=sys.stderr)
        return EXIT_FAIL
    run = service.evaluate(args.proposal_id, wait=args.wait)
    if args.wait and run is not None and run.status in {"failed", "superseded", "not_applicable"}:
        print(f"评测未通过: {run.status} {run.error or ''}".rstrip(), file=sys.stderr)
        if args.json:
            _print(run.to_dict())
        return EXIT_FAIL
    if args.json:
        _print(run.to_dict() if run is not None else {"status": service.queue.status(args.proposal_id)})
    else:
        status = run.status if run is not None else service.queue.status(args.proposal_id)
        decision = run.decision if run is not None else None
        print(f"评测 {status}{(' · 决策 ' + decision) if decision else ''}")
    return EXIT_OK


def _transition(args: argparse.Namespace) -> int:
    from smartaccess.runtime.evolution import LifecycleError

    service = _facade(_settings(args)).evolution
    try:
        view = service.transition(
            args.proposal_id,
            args.target,
            reason=args.reason,
            confirmed_high_risk=args.confirm_high_risk,
        )
    except LifecycleError as exc:
        print(f"transition refused: {exc.code} {exc}", file=sys.stderr)
        return EXIT_FAIL
    if args.json:
        _print(view)
    else:
        print(f"{args.proposal_id} → {view['lifecycle_status']}")
    return EXIT_OK


def _status(args: argparse.Namespace) -> int:
    service = _facade(_settings(args)).evolution
    current = service.rollout.current()
    if args.json:
        _print(current)
        return EXIT_OK
    if current is None:
        print("当前没有灰度")
        return EXIT_OK
    print(
        f"{current['proposal_id']} · {current['state']} · {current['artifact_type']}/{current['artifact_id']} · "
        f"{len(current['runs'])}/{current['canary_min_runs']} 次运行"
        + (f" · {current['outcome']}" if current.get("outcome") else "")
    )
    return EXIT_OK


def entrypoint(argv: list[str] | None = None) -> int:
    """命令行入口。"""

    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "freeze-case":
        return _freeze_case(args)
    if args.command == "list-cases":
        return _list_cases(args)
    if args.command == "list":
        return _list_proposals(args)
    if args.command == "show":
        return _show(args)
    if args.command == "evaluate":
        return _evaluate(args)
    if args.command == "transition":
        return _transition(args)
    if args.command == "status":
        return _status(args)
    parser.error(f"unknown command {args.command!r}")
    return EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    sys.exit(entrypoint())
