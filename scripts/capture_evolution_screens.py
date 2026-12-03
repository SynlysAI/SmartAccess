"""生成「进化」页各生命周期状态的截图（开发/验收用，stub 工作台，不碰真实仪器）。

用法::

    QT_QPA_PLATFORM=offscreen PYTHONPATH=src python scripts/capture_evolution_screens.py
    # 或 xvfb-run -a python scripts/capture_evolution_screens.py

输出到 ``docs/screenshots/evolution/``。
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

if not os.environ.get("DISPLAY"):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from PyQt6.QtWidgets import QApplication

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.desktop.pages.evolution_page import EvolutionPage
from smartaccess.desktop.shell.theme import apply_theme
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunContext
from smartaccess.runtime.evolution import CaseMeasure, CaseSpec
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import (
    AnchorsContract,
    RunTraceRecord,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.shared.contracts.evolution import ImprovementProposal
from smartaccess.station.evidence import pack_evidence_bundle

EXAMPLES = REPO_ROOT / "docs/contracts/examples"
OUT_DIR = REPO_ROOT / "docs/screenshots/evolution"
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


class ScriptedEvaluator:
    """合成 win/loss 矩阵。"""

    def __init__(self, outcomes: dict[str, tuple[bool, bool]], *, slow: float = 0.0) -> None:
        self.outcomes = outcomes
        self.slow = slow
        self.artifact_type = "workflow"

    def cases(self, proposal, workspace_dir: Path) -> list[CaseSpec]:
        return [CaseSpec(case_id, "gate", "rsi_case") for case_id in self.outcomes]

    def measure(self, case, proposal, *, baseline, candidate, snapshot, workspace_dir):
        if self.slow:
            time.sleep(self.slow)
        base_pass, cand_pass = self.outcomes[case.case_id]
        return (
            CaseMeasure(base_pass, "scripted baseline", first_pass_rate=1.0 if base_pass else 0.5),
            CaseMeasure(cand_pass, "scripted candidate", first_pass_rate=1.0 if cand_pass else 0.5),
        )


class DemoBench:
    """计算器 stub 工作台：真实门面 + 可校验证据 + intake。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.facade = build_runtime_facade(
            AppSettings(workspace_dir=root, ocr_mode="stub", automation_provider="stub")
        )
        self.anchors = load_yaml_contract(EXAMPLES / "windows_calculator/anchors.yaml", AnchorsContract)
        self.facade.save_instrument(self.anchors)
        cap_dir = root / "anchors" / self.anchors.profile_id
        cap_dir.mkdir(parents=True, exist_ok=True)
        (cap_dir / "instrument_capability.yaml").write_bytes(
            (EXAMPLES / "windows_calculator/instrument_capability.yaml").read_bytes()
        )
        self.workflow: WorkflowContract = self.facade.save_workflow(
            load_yaml_contract(EXAMPLES / "windows_calculator/workflow.yaml", WorkflowContract)
        )
        record = RunTraceRecord.model_validate(
            {
                "timestamp": NOW.isoformat(),
                "session_id": "run_eval_0001",
                "workflow_id": self.workflow.metadata.workflow_id,
                "step_id": "observe_result",
                "anchor_id": "display",
                "action": {"type": "ocr", "value": None},
                "wait_strategy": {"type": "ocr_poll", "timeout_seconds": 5.0},
                "expected_text": "46",
                "actual_text": "46",
                "match_mode": "contains",
                "matched": True,
                "status": "success",
            }
        )
        self.bundle = pack_evidence_bundle(
            session_id="run_eval_0001",
            trace=[record],
            artifacts={"derived/summary.json": b"{}"},
            output_dir=root / "bundles",
        )
        self.service = self.facade.evolution

    @property
    def workflow_id(self) -> str:
        return self.workflow.metadata.workflow_id

    @property
    def workflow_revision(self) -> str:
        return self.facade.get_workflow(self.workflow_id).content_revision

    def proposal(self, proposal_id: str = "prop_demo_001", **overrides) -> ImprovementProposal:
        payload = {
            "proposal_id": proposal_id,
            "source_system": "science_discovery",
            "artifact_type": "workflow",
            "artifact_id": self.workflow_id,
            "base_revision": self.workflow_revision,
            "mutation": [
                {"op": "set_expected_text", "step_id": "observe_result", "expected_text": ["46", "四十六"]}
            ],
            "evidence_refs": [
                {"kind": "evidence_bundle", "ref": self.bundle.bundle_hash},
                {"kind": "eval_case", "ref": "windows_calculator_ocr"},
            ],
            "risk_level": "R1",
            "rationale": "display sometimes reads 四十六",
            "created_at": NOW.isoformat(),
        }
        payload.update(overrides)
        return ImprovementProposal.model_validate(payload)


def _root() -> Path:
    return Path(tempfile.mkdtemp(prefix="smartaccess-evo-"))


def _new_bench() -> DemoBench:
    bench = DemoBench(_root())
    bench.service.engine.register(ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}))
    intake = bench.service.submit(bench.proposal())
    assert intake.ok
    bench.service.queue.wait(intake.proposal_id, timeout=30)
    return bench


def _run_once(bench: DemoBench) -> None:
    bench.facade.providers()["automation"]._window_title = bench.anchors.window_signature.title_contains
    bench.facade._orchestrator._observer._vision.read_roi_text = lambda *a, screenshot, anchor, roi=None: OcrReading(
        roi=anchor.id, text="46", confidence=0.95
    )
    bench.facade.start_run(
        workflow=bench.facade.get_workflow(bench.workflow_id),
        background=False,
        context=RunContext(mode="shadow_dry_run"),
    )


def render(app: QApplication, name: str, bench: DemoBench, size: tuple[int, int] = (1440, 900)) -> None:
    page = EvolutionPage(bench.facade)
    page.resize(*size)
    page.show()
    app.processEvents()
    page.grab().save(str(OUT_DIR / f"{name}.png"))
    print(f"  saved {name}.png")
    page._vm.close()
    page.close()
    page.deleteLater()
    app.processEvents()


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    apply_theme(app)

    print("empty")
    render(app, "01-empty", DemoBench(_root()))

    print("running")
    bench = DemoBench(_root())
    bench.service.engine.register(ScriptedEvaluator({f"case_{i}": (False, True) for i in range(6)}, slow=0.5))
    intake = bench.service.intake.submit(bench.proposal("prop_running"))
    bench.service.queue.enqueue(intake.proposal_id)
    for _ in range(80):
        if bench.service.queue.status(intake.proposal_id) == "running":
            break
        time.sleep(0.05)
    render(app, "02-running", bench)
    bench.service.queue.wait(intake.proposal_id, timeout=30)

    print("pass / validated / approved / canary / active / rolled back")
    bench = _new_bench()
    render(app, "03-pass-needs-confirmation", bench)
    bench.service.lifecycle.transition("prop_demo_001", "validated")
    render(app, "05-waiting-approval", bench)
    bench.service.lifecycle.transition("prop_demo_001", "approved")
    render(app, "05b-waiting-canary", bench)
    bench.service.lifecycle.transition("prop_demo_001", "canary")
    _run_once(bench)
    _run_once(bench)
    render(app, "06-canary", bench)
    for _ in range(3):
        _run_once(bench)
    render(app, "07-active", bench)
    bench.service.lifecycle.transition("prop_demo_001", "rolled_back", reason="人工回退：需要复核 OCR 结果")
    render(app, "08-rolled-back", bench)

    print("fail")
    bench = DemoBench(_root())
    outcomes = {f"case_{i}": (False, True) for i in range(6)}
    outcomes["case_3"] = (True, False)
    bench.service.engine.register(ScriptedEvaluator(outcomes))
    intake = bench.service.submit(bench.proposal("prop_fail"))
    bench.service.queue.wait(intake.proposal_id, timeout=30)
    render(app, "04-fail", bench)

    print("evidence tabs")
    bench = _new_bench()
    page = EvolutionPage(bench.facade)
    page.resize(1440, 900)
    page.show()
    app.processEvents()
    page._detail._tabs.setCurrentIndex(2)
    app.processEvents()
    page.grab().save(str(OUT_DIR / "03b-evidence-checks.png"))
    print("  saved 03b-evidence-checks.png")
    page._vm.close()

    print("responsive")
    bench = _new_bench()
    render(app, "09-responsive-1024x700", bench, (1024, 700))
    render(app, "10-responsive-800x500", bench, (800, 500))

    (OUT_DIR / "README.md").write_text(
        "# 进化页截图\n\n"
        "由 `scripts/capture_evolution_screens.py` 使用 stub 工作台生成，不接触真实仪器。\n\n"
        "| 文件 | 状态 |\n"
        "| --- | --- |\n"
        "| `01-empty.png` | 没有提案 |\n"
        "| `02-running.png` | 评测中 |\n"
        "| `03-pass-needs-confirmation.png` | 评测通过、等待人工确认 |\n"
        "| `03b-evidence-checks.png` | 校验标签页 |\n"
        "| `04-fail.png` | 评测不通过 |\n"
        "| `05-waiting-approval.png` | 等待批准（validated） |\n"
        "| `05b-waiting-canary.png` | 等待灰度（approved） |\n"
        "| `06-canary.png` | 灰度进行中（2/5） |\n"
        "| `07-active.png` | 正式生效 |\n"
        "| `08-rolled-back.png` | 已回滚 |\n"
        "| `09-responsive-1024x700.png` | 窄窗口 1024×700 |\n"
        "| `10-responsive-800x500.png` | 窄窗口 800×500 |\n\n"
        "`11-real-workspace.png` 为真实 `workspace/` 数据下的主窗口截图，需在有该工作区的开发机上手动抓取。\n\n"
        "重新生成：\n\n"
        "```bash\n"
        "QT_QPA_PLATFORM=offscreen PYTHONPATH=src python scripts/capture_evolution_screens.py\n"
        "```\n",
        encoding="utf-8",
    )
    print(f"done: {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
