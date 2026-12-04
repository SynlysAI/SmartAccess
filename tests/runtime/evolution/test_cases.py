"""M3-3：rsi_case 固化与数据集——从一次（离线）运行固化用例、回读一致、指纹稳定、CLI。"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.cli import evolution as cli
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunContext
from smartaccess.runtime.evolution import (
    CaseError,
    dataset_revision,
    freeze_case_from_session,
    iter_case_dirs,
    load_case,
    load_cases,
)
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import (
    AnchorsContract,
    WorkflowContract,
    load_yaml_contract,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
FEISHU = REPO_ROOT / "docs/contracts/examples/feishu_lark"
NOW = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)
SCRIPT = {"search_results": "搜索结果\nRSI 站端智能 测试群\nRSI"}


def _station(tmp_path: Path):
    """真实门面（stub 站点）+ 飞书锚点 / 工作流，OCR 由脚本给定。"""

    facade = build_runtime_facade(
        AppSettings(workspace_dir=tmp_path, ocr_mode="stub", automation_provider="stub")
    )
    anchors = load_yaml_contract(FEISHU / "anchors.yaml", AnchorsContract)
    workflow = load_yaml_contract(FEISHU / "workflow.yaml", WorkflowContract)
    facade.save_instrument(anchors)
    facade.save_workflow(workflow)

    automation = facade.providers().get("automation")
    automation._window_title = anchors.window_signature.title_contains

    def read_roi_text(*args, screenshot, anchor, roi=None):
        text = SCRIPT.get(anchor.id, "")
        return OcrReading(roi=anchor.id, text=text, confidence=0.95 if text else 0.0)

    facade._orchestrator._observer._vision.read_roi_text = read_roi_text
    return facade, anchors, workflow


def _run(facade, workflow):
    saved = facade.save_workflow(workflow)
    session = facade.start_run(
        workflow=saved, background=False, context=RunContext(mode="shadow_dry_run")
    )
    return session


def _strict_workflow(workflow: WorkflowContract) -> WorkflowContract:
    """把末步改成 ``equals``：脚本文本里含 RSI 但不等于 RSI → 基线必然失败。"""

    doc = workflow.model_dump(mode="json", exclude_none=True)
    doc["steps"][-1]["match_mode"] = "equals"
    return WorkflowContract.model_validate(doc)


def test_freeze_from_failing_run_captures_expected_and_script(tmp_path: Path) -> None:
    facade, anchors, workflow = _station(tmp_path)
    strict = _strict_workflow(workflow)
    session = _run(facade, strict)
    assert str(session.status.value) == "failed"

    frozen = freeze_case_from_session(
        facade, session.session_id, clock=lambda: NOW, title="飞书搜索 RSI（equals 误判）"
    )
    contract = frozen.contract
    assert contract.case_id.startswith("case_")
    assert contract.split == "gate"
    assert contract.instrument_id == anchors.profile_id
    assert contract.workflow_id == strict.metadata.workflow_id
    assert contract.expected.step_id == "observe_results"
    assert contract.expected.match_mode == "equals"
    assert contract.expected.expected_text == "RSI"
    assert contract.ocr_script == SCRIPT
    assert contract.seed.anchors_revision == anchors.content_revision
    assert contract.seed.workflow_revision == strict.content_revision
    assert contract.created_from == session.session_id
    assert (frozen.directory / "case.yaml").is_file()
    assert (frozen.directory / "anchors.yaml").is_file()
    assert (frozen.directory / "workflow.yaml").is_file()


def test_load_case_roundtrip_and_dataset_revision(tmp_path: Path) -> None:
    facade, _anchors, workflow = _station(tmp_path)
    session = _run(facade, _strict_workflow(workflow))
    frozen = freeze_case_from_session(facade, session.session_id, clock=lambda: NOW)

    reloaded = load_case(frozen.directory)
    assert reloaded.contract.content_revision == frozen.contract.content_revision
    assert reloaded.anchors.content_revision == reloaded.contract.seed.anchors_revision
    assert reloaded.workflow.content_revision == reloaded.contract.seed.workflow_revision
    assert [d.name for d in iter_case_dirs(tmp_path)] == [frozen.contract.case_id]
    assert [c.contract.case_id for c in load_cases(tmp_path)] == [frozen.contract.case_id]

    gate = frozen.contract
    test = gate.model_copy(update={"case_id": "case_split_test", "split": "test"})
    assert dataset_revision([gate]) == dataset_revision([gate])
    assert dataset_revision([gate]) != dataset_revision([test])
    assert dataset_revision([gate, test]) == dataset_revision([test, gate])


def test_freeze_copies_recorded_frames_and_legacy_cases_still_load(tmp_path: Path) -> None:
    """M3-8：截图随用例落盘才能在会话清理后重放；没有 frames 的旧用例照常加载、只是不可重放。"""

    facade, _anchors, workflow = _station(tmp_path)
    session = _run(facade, _strict_workflow(workflow))
    frozen = freeze_case_from_session(facade, session.session_id, clock=lambda: NOW)

    assert frozen.replayable
    frame = frozen.frame_path("observe_results")
    assert frame is not None
    assert frozen.contract.seed.frames["observe_results"] == "frames/observe_results.png"
    source = next(
        r
        for r in facade.read_trace_records(session.session_id)
        if r.step_id == "observe_results"
    ).screenshot_path
    assert frame.read_bytes() == Path(source).read_bytes()

    doc = yaml.safe_load((frozen.directory / "case.yaml").read_text(encoding="utf-8"))
    doc["seed"].pop("frames")
    (frozen.directory / "case.yaml").write_text(
        yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8"
    )
    legacy = load_case(frozen.directory)
    assert not legacy.replayable
    assert legacy.frame_path("observe_results") is None


def test_freeze_rejects_duplicate_unknown_and_invalid_ids(tmp_path: Path) -> None:
    facade, _anchors, workflow = _station(tmp_path)
    session = _run(facade, _strict_workflow(workflow))
    frozen = freeze_case_from_session(
        facade, session.session_id, case_id="case_feishu_001", clock=lambda: NOW
    )
    with pytest.raises(CaseError, match="already exists"):
        freeze_case_from_session(facade, session.session_id, case_id="case_feishu_001")
    with pytest.raises(CaseError, match="does not exist"):
        freeze_case_from_session(facade, "run_missing")
    with pytest.raises(CaseError, match="invalid case_id"):
        freeze_case_from_session(facade, session.session_id, case_id="../escape")
    assert frozen.contract.case_id == "case_feishu_001"


def test_cli_list_and_freeze(tmp_path: Path, capsys: pytest.MonkeyPatch) -> None:
    facade, _anchors, workflow = _station(tmp_path)
    session = _run(facade, _strict_workflow(workflow))

    assert cli.entrypoint(["--workspace", str(tmp_path), "list-cases", "--json"]) == 0
    payload = __import__("json").loads(capsys.readouterr().out)
    assert payload == {"dataset_revision": None, "cases": []}

    assert (
        cli.entrypoint(
            [
                "--workspace",
                str(tmp_path),
                "freeze-case",
                "--session",
                session.session_id,
                "--split",
                "test",
                "--case-id",
                "case_cli_001",
                "--json",
            ]
        )
        == 0
    )
    out = __import__("json").loads(capsys.readouterr().out)
    assert out["case_id"] == "case_cli_001" and out["split"] == "test"

    assert cli.entrypoint(["--workspace", str(tmp_path), "list-cases"]) == 0
    text = capsys.readouterr().out
    assert "case_cli_001" in text and "test" in text
    assert (
        cli.entrypoint(
            ["--workspace", str(tmp_path), "freeze-case", "--session", "run_missing"]
        )
        == 1
    )
