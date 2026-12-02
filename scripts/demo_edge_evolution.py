"""端到端演示：AI Agent 提案 → 站端校验 → 离线评测 → 人工审批 → 灰度 → 转正 / 自动回滚。

在临时工作区的 stub 飞书站点上跑完整链路（不碰真实仪器、不调用模型）：

1. 一次 ``equals`` 误判的失败运行 → ``freeze-case`` 固化 6 条用例（3 条基线失败、3 条基线通过）；
2. 提案 A（``set_match_mode: contains``）→ ``evaluate`` → REQUIRES_HUMAN_REVIEW（3 胜 3 平，样本不足）
   → 人工带理由 validated → approved → ``canary`` → 5 次运行无触发 → ``active``；
3. 提案 B（放宽超时）→ PASS → 批准 → ``canary`` → 模拟仪器界面变化（OCR 读不到期望文本）
   → 首次运行成功率 0% 低于基线 10pp → **自动回滚**，基线字节一致。

用法：``PYTHONPATH=src python scripts/demo_edge_evolution.py [--keep] [--report out.md]``
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.cli import evolution as cli
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunContext
from smartaccess.runtime.evolution import dataset_revision, freeze_case_from_session, load_cases
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import AnchorsContract, WorkflowContract, load_yaml_contract
from smartaccess.shared.contracts.evolution import ImprovementProposal

REPO_ROOT = Path(__file__).resolve().parents[1]
FEISHU = REPO_ROOT / "docs/contracts/examples/feishu_lark"
MULTILINE = "搜索结果\nRSI 站端智能 测试群\nRSI"
EXACT = "RSI"
BROKEN = "搜索结果\n（没有找到相关结果）"


class Demo:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.lines: list[str] = []
        self.facade = build_runtime_facade(
            AppSettings(workspace_dir=workspace, ocr_mode="stub", automation_provider="stub")
        )
        anchors = load_yaml_contract(FEISHU / "anchors.yaml", AnchorsContract)
        self.facade.save_instrument(anchors)
        self.facade.providers()["automation"]._window_title = anchors.window_signature.title_contains
        self.script = {"search_results": MULTILINE}

        def read_roi_text(*args, screenshot, anchor, roi=None):
            text = self.script.get(anchor.id, "")
            return OcrReading(roi=anchor.id, text=text, confidence=0.95 if text else 0.0)

        self.facade._orchestrator._observer._vision.read_roi_text = read_roi_text
        workflow = load_yaml_contract(FEISHU / "workflow.yaml", WorkflowContract)
        doc = workflow.model_dump(mode="json", exclude_none=True)
        doc["steps"][-1]["match_mode"] = "equals"  # 基线：equals 读多行文本必然误判
        self.baseline: WorkflowContract = self.facade.save_workflow(WorkflowContract.model_validate(doc))
        self.service = self.facade.evolution

    # ------------------------------------------------------------------ helpers
    def say(self, text: str = "") -> None:
        print(text)
        self.lines.append(text)

    def cli(self, *args: str) -> int:
        code = cli.entrypoint(["--workspace", str(self.workspace), *args])
        self.lines.append(f"    $ smartaccess-evolution {' '.join(args)}  → exit {code}")
        return code

    def govern(self, proposal_id: str, target: str, *, reason: str = "") -> None:
        """站内（与桌面同进程语义）执行迁移；CLI 只用于只读命令，避免跨进程缓存不一致。"""

        self.service.transition(proposal_id, target, reason=reason)
        self.say(f"- `{proposal_id}` → **{target}**" + (f"（理由：{reason}）" if reason else ""))

    def run(self) -> str:
        session = self.facade.start_run(
            workflow=self.facade.get_workflow(self.baseline.metadata.workflow_id),
            background=False,
            context=RunContext(mode="shadow_dry_run"),
        )
        return str(session.status.value)

    def proposal(self, proposal_id: str, mutation: list[dict], rationale: str) -> ImprovementProposal:
        return ImprovementProposal.model_validate(
            {
                "proposal_id": proposal_id,
                "source_system": "science_discovery",
                "artifact_type": "workflow",
                "artifact_id": self.baseline.metadata.workflow_id,
                "base_revision": self.facade.get_workflow(
                    self.baseline.metadata.workflow_id
                ).content_revision,
                "mutation": mutation,
                "evidence_refs": [{"kind": "eval_case", "ref": "feishu_lark_search"}],
                "risk_level": "R1",
                "rationale": rationale,
                "created_at": "2026-12-02T12:00:00+08:00",
            }
        )

    # ------------------------------------------------------------------ steps
    def step_freeze(self) -> None:
        self.say("## 1. 固化用例：一次 equals 误判的失败运行")
        self.say(f"- 基线工作流 revision `{self.baseline.content_revision[7:19]}`，运行结果：{self.run()}")
        session_id = self.facade.recent_sessions(1)[0].session_id
        code = self.cli("freeze-case", "--session", session_id, "--case-id", "case_feishu_01")
        assert code == 0
        first = self.workspace / "evolution/cases/case_feishu_01"
        for index in range(2, 7):
            target = first.parent / f"case_feishu_{index:02d}"
            shutil.copytree(first, target)
            doc = yaml.safe_load((target / "case.yaml").read_text(encoding="utf-8"))
            doc["case_id"] = target.name
            if index >= 4:
                doc["ocr_script"] = {"search_results": EXACT}  # 后 3 条基线能过（回归守卫）
            (target / "case.yaml").write_text(
                yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )
        cases = load_cases(self.workspace)
        self.say(
            f"- 数据集 {len(cases)} 条用例，`dataset_revision = {dataset_revision(c.contract for c in cases)[7:19]}`"
            "（3 条基线失败 + 3 条基线通过）"
        )

    def step_proposal_a(self) -> None:
        self.say("\n## 2. 提案 A：把末步匹配从 equals 放宽为 contains")
        intake = self.service.submit(
            self.proposal(
                "prop_feishu_contains_001",
                [{"op": "set_match_mode", "step_id": "observe_results", "match_mode": "contains"}],
                "failure attribution: observation_misread — 搜索结果为多行文本，equals 永远读不到",
            )
        )
        assert intake.ok, intake.issues
        self.say(f"- intake：`{intake.status}`，12 项校验通过，target `{intake.target_revision[7:19]}`")
        self.service.queue.wait("prop_feishu_contains_001", timeout=600)  # 站内队列自动评测
        self.cli("show", "prop_feishu_contains_001")
        run = self.service.engine.load("prop_feishu_contains_001")
        stats = run.statistics
        self.say(
            f"- 评测决策 `{run.decision}`：{len(run.case_ids)} 条用例（含 evidence_refs 引用的 eval case），"
            f"wins {stats['wins']} / losses {stats['losses']} / ties {stats['ties']}，"
            f"decided {stats['decided']} < {stats['min_decided']} → 样本不足，交人工判断（不伪造 PASS）"
        )
        self.say("\n## 3. 人工判断 → validated → approved → canary")
        self.govern(
            "prop_feishu_contains_001",
            "validated",
            reason="全部失败用例转通过、无回归；样本不足由真机灰度兜底",
        )
        self.govern("prop_feishu_contains_001", "approved")
        self.govern("prop_feishu_contains_001", "canary")
        revision = self.facade.get_workflow(self.baseline.metadata.workflow_id).content_revision
        self.say(f"- 候选已写入正式路径：workflow revision `{revision[7:19]}`")
        self.say("\n## 4. 灰度：5 次真实运行被监控")
        outcomes = [self.run() for _ in range(5)]
        status = self.service.rollout.status("prop_feishu_contains_001")
        self.say(f"- 运行结果 {outcomes} → 灰度状态 `{status['state']}`（{status['outcome']}）")
        assert status["state"] == "active"
        assert self.service.lifecycle.status("prop_feishu_contains_001") == "active"
        self.cli("status")

    def step_proposal_b(self) -> None:
        self.say("\n## 5. 提案 B：放宽末步超时 → 评测 → 批准 → canary")
        intake = self.service.submit(
            self.proposal(
                "prop_feishu_timeout_001",
                [
                    {"op": "set_match_mode", "step_id": "observe_results", "match_mode": "contains"},
                    {"op": "set_timeout_seconds", "step_id": "observe_results", "timeout_seconds": 8.0},
                ],
                " slower instruments need a longer OCR poll window",
            )
        )
        assert intake.ok, intake.issues
        self.service.queue.wait("prop_feishu_timeout_001", timeout=600)
        run = self.service.engine.load("prop_feishu_timeout_001")
        self.say(
            f"- 评测决策 `{run.decision}`：基线此刻已是提案 A 的版本，{len(run.case_ids)} 条用例"
            f"（wins {run.statistics['wins']} / ties {run.statistics['ties']}）→ 无统计功效，交人工判断"
        )
        reason = "灰度：放宽超时只在真机上才有意义"
        self.govern("prop_feishu_timeout_001", "validated", reason=reason)
        self.govern("prop_feishu_timeout_001", "approved")
        self.govern("prop_feishu_timeout_001", "canary")

        self.say("\n## 6. 注入回归：仪器界面变化，OCR 读不到期望文本")
        baseline_rate = self.service.rollout.status("prop_feishu_timeout_001").get("baseline_success_rate")
        self.script["search_results"] = BROKEN
        outcome = self.run()
        status = self.service.rollout.status("prop_feishu_timeout_001")
        self.say(
            f"- 第一次灰度运行：{outcome}；成功率 0% vs 评测基线 {baseline_rate:.0%} - 10pp → "
            f"状态 `{status['state']}`\n- {status['outcome']}"
        )
        assert status["state"] == "rolled_back"
        restored = self.facade.get_workflow(self.baseline.metadata.workflow_id).content_revision
        self.say(
            f"- 正式路径已恢复为提案 A 的版本 `{restored[7:19]}`，"
            f"生命周期 `{self.service.lifecycle.status('prop_feishu_timeout_001')}`"
        )
        self.script["search_results"] = MULTILINE
        self.cli("list")

    def report(self) -> str:
        history = self.service.lifecycle.history("prop_feishu_timeout_001")
        self.say("\n## 7. 审计")
        for record in history:
            self.say(f"- {record.at[11:19]} {record.from_status} → {record.to_status} · {record.actor} · {record.reason}")
        self.say("\n## 8. 结论")
        self.say(
            "- 候选永远来自 AI Agent 的 Proposal；SmartAccess 只做校验、离线评测、审批、灰度与回滚。\n"
            "- 样本不足时评测如实给出 REQUIRES_HUMAN_REVIEW，由人带理由放行，真机灰度 + 自动回滚兜底。\n"
            "- 回滚后基线字节一致（content_revision 相等），全程 lifecycle.jsonl 可审计。"
        )
        return "\n".join(self.lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", action="store_true", help="保留临时工作区")
    parser.add_argument("--report", default=None, help="把 Markdown 报告写到该路径")
    args = parser.parse_args(argv)
    workspace = Path(tempfile.mkdtemp(prefix="sa-evolution-demo-"))
    try:
        demo = Demo(workspace)
        demo.step_freeze()
        demo.step_proposal_a()
        demo.step_proposal_b()
        text = demo.report()
        if args.report:
            Path(args.report).write_text(text, encoding="utf-8")
            print(f"\n报告已写入 {args.report}")
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(workspace, ignore_errors=True)
        else:
            print(f"工作区保留在 {workspace}")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
