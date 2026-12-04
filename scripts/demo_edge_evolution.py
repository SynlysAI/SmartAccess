"""端到端演示：AI Agent 提案 → 站端校验 → 离线评测 → 人工审批 → 灰度 → 转正 / 自动回滚。

在临时工作区的 stub 飞书站点上跑完整链路（不碰真实仪器、不调用模型）：

1. 一次 ``equals`` 误判的失败运行 → ``freeze-case`` 固化 12 条用例（6 条基线失败、6 条基线通过）；
2. 提案 A（``set_match_mode: contains``）→ ``evaluate`` → **PASS**（7 胜 0 负 6 平——含 evidence_refs 引用的
   eval case，p=0.016，``verdict = established``）→ validated → approved → ``canary`` → 5 次运行无触发 → ``active``；
3. 提案 B（放宽超时）→ 全部持平 → REQUIRES_HUMAN_REVIEW（如实 underpowered）→ 人工带理由放行
   → 批准 → ``canary`` → 模拟仪器界面变化（OCR 读不到期望文本）→ 首次运行成功率 0% 低于基线 10pp
   → **自动回滚**，基线字节一致；
4. 提案 C（锚点）：第二台站端的观测区校准到了左侧导航上 → ``set_observe_region``。锚点评测器把该
   profile 下 6 条带录制截图的用例拿来 ``shadow_replay``：基线读到「消息」、候选读到「RSI」→ PASS
   （established）→ ``canary`` → 5 次 → ``active``；
5. 提案 D（解析器）：仪器导出的是分号分隔 CSV → ``set_config delimiter``。parser 评测器用 6 条 golden
   离线重算：基线解析失败、候选全部对上 → PASS（established）→ ``canary``：装成 ``1.0.1`` 并立即校验
   → ``active`` → 人工回滚演示退役（``RETIRED``）。

用法：``PYTHONPATH=src python scripts/demo_edge_evolution.py [--keep] [--report out.md]``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

import yaml
from pydantic import TypeAdapter

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.cli import evolution as cli
from smartaccess.data_intelligence.service import compute_parse
from smartaccess.eval.frame_oracle import FrameOracleVision, TextBox, render_frame
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunContext
from smartaccess.runtime.evolution import (
    apply_mutation,
    dataset_revision,
    freeze_case_from_session,
    load_cases,
)
from smartaccess.runtime.evolution.evaluation.anchor_case import AnchorCaseEvaluator
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import (
    AnchorsContract,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.shared.contracts.evolution import ImprovementProposal, MutationOp

REPO_ROOT = Path(__file__).resolve().parents[1]
FEISHU = REPO_ROOT / "docs/contracts/examples/feishu_lark"
MULTILINE = "搜索结果\nRSI 站端智能 测试群\nRSI"
EXACT = "RSI"
BROKEN = "搜索结果\n（没有找到相关结果）"
RESULTS_RECT = (0.3027, 0.0950, 0.4000, 0.3989)  # search_results 真实的观测区
NAV_RECT = (0.0081, 0.0978, 0.0854, 0.0285)  # 校准错了：盖住了左侧「消息」
FRAME_BOXES = (
    TextBox(MULTILINE, RESULTS_RECT),
    TextBox("消息", NAV_RECT),
)
_OP = TypeAdapter(MutationOp)


class Demo:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.lines: list[str] = []
        self.facade = build_runtime_facade(
            AppSettings(workspace_dir=workspace, ocr_mode="stub", automation_provider="stub")
        )
        anchors = load_yaml_contract(FEISHU / "anchors.yaml", AnchorsContract)
        self.profile_id = anchors.profile_id
        self.anchors_document = anchors.model_dump(mode="json", exclude_none=True)
        self.facade.save_instrument(anchors)
        automation = self.facade.providers()["automation"]
        automation._window_title = anchors.window_signature.title_contains
        # 录制帧：stub 自动化的截图全部返回这一张（搜索结果 + 左侧「消息」），freeze 时随用例落盘
        self.frame = render_frame(FRAME_BOXES)
        automation.screenshot = lambda label: self.frame
        self.script = {"search_results": MULTILINE}

        def read_roi_text(*args, screenshot, anchor, roi=None):
            text = self.script.get(anchor.id, "")
            return OcrReading(roi=anchor.id, text=text, confidence=0.95 if text else 0.0)

        self.facade._orchestrator._observer._vision.read_roi_text = read_roi_text
        workflow = load_yaml_contract(FEISHU / "workflow.yaml", WorkflowContract)
        doc = workflow.model_dump(mode="json", exclude_none=True)
        doc["steps"][-1]["match_mode"] = "equals"  # 基线：equals 读多行文本必然误判
        for step in doc["steps"]:
            step["wait_seconds"] = 0  # 演示不等真实 UI 延迟：录制帧与脚本文本已足够，整条链路几十秒跑完
        doc["steps"][-1]["timeout_seconds"] = 0.6  # 基线误判时不必等满 5 秒超时
        doc["steps"][-1]["poll_interval_seconds"] = 0.1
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
        return self._proposal(
            proposal_id,
            "workflow",
            self.baseline.metadata.workflow_id,
            self.facade.get_workflow(self.baseline.metadata.workflow_id).content_revision,
            mutation,
            rationale,
        )

    def _proposal(
        self,
        proposal_id: str,
        artifact_type: str,
        artifact_id: str,
        base_revision: str,
        mutation: list[dict],
        rationale: str,
        *,
        evidence_ref: str = "feishu_lark_search",
    ) -> ImprovementProposal:
        return ImprovementProposal.model_validate(
            {
                "proposal_id": proposal_id,
                "source_system": "science_discovery",
                "artifact_type": artifact_type,
                "artifact_id": artifact_id,
                "base_revision": base_revision,
                "mutation": mutation,
                "evidence_refs": [{"kind": "eval_case", "ref": evidence_ref}],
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
        for index in range(2, 13):
            target = first.parent / f"case_feishu_{index:02d}"
            shutil.copytree(first, target)
            doc = yaml.safe_load((target / "case.yaml").read_text(encoding="utf-8"))
            doc["case_id"] = target.name
            if index >= 7:
                doc["ocr_script"] = {"search_results": EXACT}  # 后 6 条基线能过（回归守卫）
            (target / "case.yaml").write_text(
                yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )
        cases = load_cases(self.workspace)
        self.say(
            f"- 数据集 {len(cases)} 条用例，`dataset_revision = {dataset_revision(c.contract for c in cases)[7:19]}`"
            "（6 条基线失败 + 6 条基线通过），每条都带录制截图 `frames/`"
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
            f"decided {stats['decided']} ≥ {stats['min_decided']}，p = {stats['p_value']:.3f} < α "
            f"→ `{stats['verdict']}`"
        )
        assert run.decision == "PASS" and stats["verdict"] == "established", stats
        self.say("\n## 3. 评测通过 → validated → approved → canary")
        self.govern("prop_feishu_contains_001", "validated")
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
            f"（wins {run.statistics['wins']} / ties {run.statistics['ties']}，"
            f"decided {run.statistics['decided']} < {run.statistics['min_decided']}）→ 如实 underpowered，交人工判断"
        )
        assert run.decision == "REQUIRES_HUMAN_REVIEW" and run.statistics["underpowered"] is True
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

    def step_proposal_c(self) -> None:
        """锚点提案：观测区盖错位置 → set_observe_region；评测 = 在录制截图上按各自观测区重放。"""

        self.say("\n## 7. 提案 C（锚点）：另一台站端的观测区校准到了左侧导航 → set_observe_region")
        profile_id = "飞书-Linux-X11-02"
        miscalibrated = AnchorsContract.model_validate(
            apply_mutation(
                "anchor",
                {**self.anchors_document, "profile_id": profile_id},
                [
                    _OP.validate_python(
                        {
                            "op": "set_observe_region",
                            "anchor_id": "search_results",
                            "region": dict(zip(("x", "y", "width", "height"), NAV_RECT)),
                        }
                    )
                ],
            ).candidate
        )
        self.facade.save_instrument(miscalibrated)
        # 第二台站端的工作流：匹配方式已是正确的 contains，只是观测区盖错了
        current = self.facade.get_workflow(self.baseline.metadata.workflow_id).model_dump(
            mode="json", exclude_none=True
        )
        current["metadata"]["workflow_id"] = "wf_feishu_search_rsi_02"
        current["metadata"]["anchor_profile"] = profile_id
        workflow = self.facade.save_workflow(WorkflowContract.model_validate(current))
        for index in range(1, 7):
            session = self.facade.start_run(
                workflow=workflow, background=False, context=RunContext(mode="shadow_dry_run")
            )
            freeze_case_from_session(
                self.facade, session.session_id, case_id=f"case_anchor_{index:02d}", clock=None
            )
        self.say(
            f"- 固化 6 条用例（profile `{profile_id}`，每条带录制截图）；锚点评测器数据集 = 该 profile 下"
            "全部带帧用例，每条分别在基线 / 候选观测区下裁剪录制帧做 OCR（shadow_replay，零真实输入）"
        )
        self.service.engine.register(AnchorCaseEvaluator(vision=FrameOracleVision(FRAME_BOXES)))
        intake = self.service.submit(
            self._proposal(
                "prop_feishu_anchor_001",
                "anchor",
                profile_id,
                miscalibrated.content_revision,
                [
                    {
                        "op": "set_observe_region",
                        "anchor_id": "search_results",
                        "region": dict(zip(("x", "y", "width", "height"), RESULTS_RECT)),
                    }
                ],
                "failure attribution: anchor_misplaced — observe region covers the navigation bar",
            )
        )
        assert intake.ok, intake.issues
        self.service.queue.wait("prop_feishu_anchor_001", timeout=600)
        run = self.service.engine.load("prop_feishu_anchor_001")
        stats = run.statistics
        self.say(
            f"- 评测决策 `{run.decision}`：{len(run.case_ids)} 条用例，基线读到「消息」全部失败、"
            f"候选读到「RSI」全部通过 → wins {stats['wins']} / losses {stats['losses']}，"
            f"p = {stats['p_value']:.3f} → `{stats['verdict']}`"
        )
        assert run.decision == "PASS" and stats["verdict"] == "established", stats
        self.govern("prop_feishu_anchor_001", "validated")
        self.govern("prop_feishu_anchor_001", "approved")
        self.govern("prop_feishu_anchor_001", "canary")
        self.say(
            f"- 候选 anchors 已写入正式路径：`{self.facade.get_instrument(profile_id).content_revision[7:19]}`"
        )
        outcomes = [
            str(
                self.facade.start_run(
                    workflow=workflow, background=False, context=RunContext(mode="shadow_dry_run")
                ).status.value
            )
            for _ in range(5)
        ]
        status = self.service.rollout.status("prop_feishu_anchor_001")
        self.say(f"- 运行结果 {outcomes} → 灰度状态 `{status['state']}`（{status['outcome']}）")
        assert status["state"] == "active"

    def step_proposal_d(self) -> None:
        """parser 提案：分号分隔 CSV → set_config delimiter；评测 = golden 集离线重算；灰度 = 激活即校验。"""

        self.say("\n## 8. 提案 D（解析器）：仪器导出的是分号分隔 CSV → set_config delimiter")
        registry = self.facade.data_intelligence.registry
        spec = registry.get("spectrum.csv", "1.0.0")
        assert spec is not None
        version_dir = registry.install(self.workspace / "parsers", spec).parent
        candidate = spec.model_copy(update={"config": {**spec.config, "delimiter": ";"}})
        for index in range(6):
            sample = (
                "# Instrument: Demo\nRaman Shift;Intensity\n"
                f"200.0;{100 + index}.5\n220.0;{90 + index}.25\n240.0;{80 + index}.0\n260.0;{70 + index}.75\n"
            )
            (version_dir / "samples").mkdir(parents=True, exist_ok=True)
            (version_dir / "samples" / f"demo_{index}.csv").write_text(sample, encoding="utf-8")
            output, qc, _ = compute_parse(sample.encode("utf-8"), candidate)
            (version_dir / "golden").mkdir(parents=True, exist_ok=True)
            (version_dir / "golden" / f"demo_{index}.json").write_text(
                json.dumps(
                    {
                        "sample": f"samples/demo_{index}.csv",
                        "raw_sha256": hashlib.sha256(sample.encode("utf-8")).hexdigest(),
                        "qc_status": qc.status,
                        "n_points": output["n_points"],
                        "peaks": output["peaks"],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        self.say(
            "- parser 评测器：数据集 = 基线版本目录下的 6 条 golden（分号分隔样例 + 钉住的输出字段）；"
            "基线 / 候选各自用同一份字节解析后逐字段比对"
        )
        intake = self.service.submit(
            self._proposal(
                "prop_parser_delimiter_001",
                "parser",
                "spectrum.csv@1.0.0",
                spec.config_hash,
                [{"op": "set_config", "path": "delimiter", "value": ";"}],
                "instrument firmware exports semicolon-separated two-column CSV",
                evidence_ref="windows_calculator_ocr",
            )
        )
        assert intake.ok, intake.issues
        self.service.queue.wait("prop_parser_delimiter_001", timeout=600)
        run = self.service.engine.load("prop_parser_delimiter_001")
        stats = run.statistics
        self.say(
            f"- 评测决策 `{run.decision}`：基线按逗号解析 6 条全部失败、候选全部对上 → "
            f"wins {stats['wins']} / losses {stats['losses']}，p = {stats['p_value']:.3f} → `{stats['verdict']}`"
        )
        assert run.decision == "PASS" and stats["verdict"] == "established", stats
        self.govern("prop_parser_delimiter_001", "validated")
        self.govern("prop_parser_delimiter_001", "approved")
        self.say(
            "- 开始灰度 = 把候选装成下一个 patch 版本并立即用 golden 集校验；parser 没有运行会话，不等真实流量"
        )
        self.govern("prop_parser_delimiter_001", "canary")
        active = registry.get("spectrum.csv")
        status = self.service.rollout.status("prop_parser_delimiter_001")
        self.say(
            f"- 正式版本 `{active.key}`，激活校验 {status['runs_done']}/{status['runs_required']} 条 golden 通过"
            f" → 状态 `{status['state']}`，生命周期 `{self.service.lifecycle.status('prop_parser_delimiter_001')}`"
        )
        assert active.key == "spectrum.csv@1.0.1" and status["state"] == "active"
        self.govern("prop_parser_delimiter_001", "rolled_back", reason="演示：换回稳定版本，候选版本退役")
        retired = version_dir.parent / "1.0.1" / "RETIRED"
        self.say(
            f"- 回滚后正式版本回到 `{registry.get('spectrum.csv').key}`，候选目录保留并打上 `RETIRED` 标记："
            f"`{retired.relative_to(self.workspace)}`"
        )
        assert registry.get("spectrum.csv").key == "spectrum.csv@1.0.0" and retired.is_file()

    def report(self) -> str:
        self.say("\n## 9. 审计")
        for proposal_id in (
            "prop_feishu_contains_001",
            "prop_feishu_timeout_001",
            "prop_feishu_anchor_001",
            "prop_parser_delimiter_001",
        ):
            self.say(f"### {proposal_id}")
            for record in self.service.lifecycle.history(proposal_id):
                self.say(
                    f"- {record.at[11:19]} {record.from_status} → {record.to_status} · {record.actor} · {record.reason}"
                )
        self.say("\n## 10. 结论")
        self.say(
            "- 候选永远来自 AI Agent 的 Proposal；SmartAccess 只做校验、离线评测、审批、灰度与回滚。\n"
            "- 三类产物都能评：工作流用脚本化 OCR 重放，锚点用录制截图按观测区重放，parser 用 golden 集重算；"
            "统计功效够就 PASS / established，不够就如实 REQUIRES_HUMAN_REVIEW，由人带理由放行。\n"
            "- 工作流 / 锚点灰度监控 5 次真实运行，parser 灰度激活即用 golden 校验；回滚后基线一致，"
            "全程 lifecycle.jsonl 可审计。"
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
        demo.step_proposal_c()
        demo.step_proposal_d()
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
