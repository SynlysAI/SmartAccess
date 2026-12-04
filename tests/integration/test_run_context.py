"""M1-7：运行上下文写进 trace；影子干跑不产生真实输入。"""

from __future__ import annotations

from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunContext, RunSessionStatus
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import AnchorsContract, WorkflowContract, load_yaml_contract

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "docs/contracts/examples/windows_calculator"


def _facade(tmp_path: Path):
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path))
    anchors = load_yaml_contract(EXAMPLE / "anchors.yaml", AnchorsContract)
    facade.save_instrument(anchors)
    automation = facade.providers()["automation"]
    automation._window_title = anchors.window_signature.title_contains
    workflow = facade.save_workflow(
        load_yaml_contract(EXAMPLE / "workflow.yaml", WorkflowContract)
    )

    def read_roi_text(*, screenshot, anchor, roi=None):
        return OcrReading(roi=anchor.id, text="46", confidence=0.95)

    facade._orchestrator._observer._vision.read_roi_text = read_roi_text
    return facade, automation, workflow


def test_live_run_records_revisions_mode_and_audit_fields(tmp_path: Path) -> None:
    facade, automation, workflow = _facade(tmp_path)
    anchors = facade.get_instrument(workflow.metadata.anchor_profile)

    session = facade.start_run(
        workflow=workflow,
        background=False,
        context=RunContext(experiment_id="exp_20261130_01"),
    )

    assert session.status == RunSessionStatus.COMPLETED
    assert len(automation.actions) == 6
    records = facade.read_trace_records(session.session_id)
    assert records
    for record in records:
        assert record.mode == "live"
        assert record.experiment_id == "exp_20261130_01"
        assert "grant_id" not in record.model_dump()
        assert record.revisions is not None
        assert record.revisions.anchors == anchors.content_revision
        assert record.revisions.workflow == workflow.content_revision
        assert record.provider_mode == "real"


def test_shadow_dry_run_observes_but_never_touches_the_instrument(tmp_path: Path) -> None:
    facade, automation, workflow = _facade(tmp_path)

    session = facade.start_run(
        workflow=workflow,
        background=False,
        context=RunContext(mode="shadow_dry_run"),
    )

    assert session.status == RunSessionStatus.COMPLETED
    assert automation.actions == []
    records = facade.read_trace_records(session.session_id)
    action_steps = [r for r in records if r.step_id != "observe_result"]
    assert action_steps
    assert all(r.mode == "shadow_dry_run" for r in records)
    assert all(r.provider_mode == "dry_run" for r in action_steps)
    assert records[-1].provider_mode == "real"


def test_default_context_is_live_and_backwards_compatible(tmp_path: Path) -> None:
    facade, _, workflow = _facade(tmp_path)
    session = facade.start_run(workflow=workflow, background=False)
    assert session.context.mode == "live"
    assert facade.read_trace_records(session.session_id)[0].mode == "live"


def test_read_trace_records_falls_back_to_disk(tmp_path: Path) -> None:
    facade, _, workflow = _facade(tmp_path)
    session = facade.start_run(workflow=workflow, background=False)
    written = facade.read_trace_records(session.session_id)

    # 模拟进程重启：新建门面后内存里没有这条会话，只能从 run_trace.jsonl 读回。
    fresh = build_runtime_facade(AppSettings(workspace_dir=tmp_path))
    restored = fresh.read_trace_records(session.session_id)
    assert [r.model_dump() for r in restored] == [r.model_dump() for r in written]
    assert restored[0].revisions is not None


def test_legacy_trace_with_grant_id_still_loads() -> None:
    """v2.0.0 移除 grant_id，但旧 trace 文件仍需可读。"""

    from smartaccess.shared.contracts.run_trace import RunTraceRecord

    record = RunTraceRecord.model_validate(
        {
            "timestamp": "2026-12-02T02:56:58Z",
            "session_id": "run_legacy",
            "workflow_id": "wf_legacy",
            "step_id": "open_search",
            "action": {"type": "click"},
            "wait_strategy": {"type": "fixed_wait", "wait_seconds": 1.0},
            "status": "success",
            "grant_id": "grant_legacy",
        }
    )
    assert "grant_id" not in record.model_dump()
