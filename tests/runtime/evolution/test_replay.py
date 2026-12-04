"""M3-8：shadow_replay 底座——录制截图按步骤喂给真实 ROI OCR，零真实输入。"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
import yaml
from pydantic import TypeAdapter

from smartaccess.eval.frame_oracle import FrameOracleVision, TextBox, render_frame
from smartaccess.eval.runner import (
    ReplayAutomationProvider,
    ReplayFrames,
    run_workflow_replay,
)
from smartaccess.runtime.evolution import apply_mutation
from smartaccess.shared.contracts import (
    AnchorsContract,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.shared.contracts.evolution import MutationOp

REPO_ROOT = Path(__file__).resolve().parents[3]
FEISHU = REPO_ROOT / "docs/contracts/examples/feishu_lark"

RESULTS_RECT = (0.3027, 0.0950, 0.4000, 0.3989)  # search_results 的观测区
NAV_RECT = (0.0081, 0.0978, 0.0854, 0.0285)  # nav_messages 的动作区
BOXES = (
    TextBox("搜索结果\nRSI 站端智能 测试群\nRSI", RESULTS_RECT),
    TextBox("消息", NAV_RECT),
)

TINY = """
metadata:
  workflow_id: wf_feishu_replay
  anchor_profile: 飞书-Linux-X11-01
  author: smartaccess
  lifecycle_state: Standardized
  experiment_type: ui_automation_smoke
steps:
  - id: open_search
    anchor_id: search_box
    action: click
    match_mode: none
    wait_seconds: 0
  - id: observe_results
    anchor_id: search_results
    action: ocr
    expected_text: "RSI"
    match_mode: contains
    timeout_seconds: 0.3
    poll_interval_seconds: 0.1
"""


def _anchors(observe_rect) -> AnchorsContract:
    """飞书锚点 + 一条 ``set_observe_region``：走项目自己的 mutation，顶层与 views 两处同时改。"""

    baseline = load_yaml_contract(FEISHU / "anchors.yaml", AnchorsContract)
    x, y, w, h = observe_rect
    outcome = apply_mutation(
        "anchor",
        baseline.model_dump(mode="json", exclude_none=True),
        [
            TypeAdapter(MutationOp).validate_python(
                {
                    "op": "set_observe_region",
                    "anchor_id": "search_results",
                    "region": {"x": x, "y": y, "width": w, "height": h},
                }
            )
        ],
    )
    return AnchorsContract.model_validate(outcome.candidate)


def _frames(*step_ids: str) -> ReplayFrames:
    frame = render_frame(BOXES)
    order = ("open_search", "observe_results")
    return ReplayFrames(frames={step_id: frame for step_id in step_ids}, order=order)


@pytest.fixture
def workflow() -> WorkflowContract:
    return WorkflowContract.model_validate(yaml.safe_load(TINY))


def test_replay_reads_recorded_frame_through_the_anchor_observe_region(workflow) -> None:
    vision = FrameOracleVision(BOXES)
    good = run_workflow_replay(
        _anchors(RESULTS_RECT), workflow, _frames("observe_results"), vision=vision, case_id="c1"
    )
    assert good.run_status == "completed"
    record = next(r for r in good.trace if r.step_id == "observe_results")
    assert record.mode == "shadow_replay"
    assert record.provider_mode == "replay"
    assert record.matched is True and record.actual_text == BOXES[0].text
    assert all(r.provider_mode == "replay" for r in good.trace)

    bad = run_workflow_replay(
        _anchors(NAV_RECT), workflow, _frames("observe_results"), vision=vision, case_id="c1"
    )
    assert bad.run_status == "failed"
    record = next(r for r in bad.trace if r.step_id == "observe_results")
    assert record.matched is False and record.actual_text == "消息"


def test_replay_falls_back_to_the_latest_earlier_frame(workflow) -> None:
    run = run_workflow_replay(
        _anchors(RESULTS_RECT),
        workflow,
        _frames("open_search"),  # 观测步没有自己的帧 → 用上一步的帧
        vision=FrameOracleVision(BOXES),
    )
    assert run.run_status == "completed"
    assert all(r.provider_mode == "replay" for r in run.trace)


def test_replay_without_any_frame_reads_nothing(workflow) -> None:
    run = run_workflow_replay(
        _anchors(RESULTS_RECT), workflow, ReplayFrames(frames={}, order=()), vision=FrameOracleVision(BOXES)
    )
    assert run.run_status == "failed"
    record = next(r for r in run.trace if r.step_id == "observe_results")
    assert record.actual_text in ("", None)


def test_replay_automation_never_executes_actions() -> None:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), "white").save(buffer, format="PNG")
    provider = ReplayAutomationProvider(
        ReplayFrames(frames={"s": buffer.getvalue()}, order=("s",)), window_title="飞书"
    )
    assert provider.screenshot("s") == buffer.getvalue()
    assert provider.screenshot("unknown") == buffer.getvalue()  # 回落到最后一帧
    assert provider.discover_windows()[0].width == 640
    outcome = provider.run_action("click", "search_box", None)
    assert outcome.ok is False
    assert provider.actions == [("click", "search_box", None)]


def test_render_frame_draws_text_boxes_at_normalized_rects() -> None:
    from PIL import Image

    data = render_frame((TextBox("RSI", (0.5, 0.5, 0.2, 0.1)),), size=(1000, 500))
    with Image.open(io.BytesIO(data)) as image:
        assert image.size == (1000, 500)
