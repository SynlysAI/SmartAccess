"""M1-10 前置：MCP 全链路脚本化联调与录制 fixture。"""

from __future__ import annotations

import asyncio
import json
import secrets
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("mcp", reason="smartaccess[mcp] 未安装")

from smartaccess.station.mcp_rehearsal import (  # noqa: E402
    DEFAULT_FIXTURE,
    DEFAULT_INSTRUMENT,
    build_embedded_station,
    main,
    rehearse,
    run_embedded,
)


POLL_PREFIXES = ("reconnect_trace_catch_up_", "cancel_trace_catch_up_")
FORBIDDEN_TOOL_NAMES = {"click", "double_click", "type", "hotkey", "press_enter"}
EXPECTED_SCRIPTED: list[tuple[str, str, str | None]] = [
    ("list_instruments", "list_instruments", None),
    ("get_instrument_capabilities", "get_instrument_capabilities", None),
    ("get_instrument_state_idle", "get_instrument_state", None),
    ("validate_workflow", "validate_workflow", None),
    ("prepare_run", "prepare_run", None),
    ("execute_approved_workflow", "execute_approved_workflow", None),
    ("execute_again_same_run", "execute_approved_workflow", "CONFLICT"),
    ("get_instrument_state_busy", "get_instrument_state", None),
    ("run_trace_page_1", "get_run_trace", None),
    ("get_evidence_bundle", "get_evidence_bundle", None),
    ("get_run_trace_unknown_session", "get_run_trace", "NOT_FOUND"),
    ("cancel_unknown_run", "cancel_run", "NOT_FOUND"),
    ("submit_proposal_invalid_shape", "submit_proposal", "INVALID_ARGUMENT"),
    ("get_evaluation_result_unknown_proposal", "get_evaluation_result", "NOT_FOUND"),
    ("missing_required_argument", "get_run_trace", "MCP_IS_ERROR"),
    ("prepare_run_for_cancel", "prepare_run", None),
    ("cancel_prepared_run", "cancel_run", None),
    ("execute_cancelled_prepared_run", "execute_approved_workflow", "NOT_FOUND"),
    ("prepare_run_for_cancel_while_running", "prepare_run", None),
    ("execute_then_cancel", "execute_approved_workflow", None),
    ("cancel_running_run", "cancel_run", None),
    ("validate_workflow_draft_capability", "validate_workflow", None),
    ("prepare_run_draft_refused", "prepare_run", "PRECONDITION_FAILED"),
    ("prepare_run_after_activation", "prepare_run", None),
    ("cancel_after_activation", "cancel_run", None),
]


def _scripted(recorded: dict) -> list[tuple[str, str, str | None]]:
    """去掉轮询步骤后的脚本化步骤序列（轮询次数随时序变化，不参与比对）。"""

    return [
        (step["name"], step["request"]["tool"], step["error_code"])
        for step in recorded["steps"]
        if not step["name"].startswith(POLL_PREFIXES)
    ]


def _committed() -> dict:
    return json.loads(DEFAULT_FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def recorded() -> dict:
    return run_embedded(output=None).to_dict()


def test_embedded_rehearsal_matches_the_committed_fixture(recorded: dict) -> None:
    committed = _committed()
    assert recorded["kind"] == committed["kind"] == "smartaccess_mcp_rehearsal"
    assert recorded["skipped"] == committed["skipped"] == []
    assert _scripted(recorded) == EXPECTED_SCRIPTED == _scripted(committed)
    assert [(h["name"], h["status"]) for h in recorded["http"]] == [
        ("healthz_without_token", 200),
        ("initialize_without_token", 401),
    ]
    assert recorded["server"]["name"] == "smartaccess-station"
    assert committed["meta"]["smartaccess_version"] == recorded["meta"]["smartaccess_version"]


def test_tool_surface_in_fixture_has_no_coordinate_tools(recorded: dict) -> None:
    committed = _committed()
    names = [tool["name"] for tool in recorded["tools"]]
    assert names == [tool["name"] for tool in committed["tools"]]
    assert len(names) == 15
    assert not (set(names) & FORBIDDEN_TOOL_NAMES)
    by_name = {tool["name"]: tool for tool in recorded["tools"]}
    assert by_name["execute_approved_workflow"]["annotations"]["destructiveHint"] is True
    assert by_name["list_instruments"]["annotations"]["readOnlyHint"] is True
    assert set(by_name["prepare_run"]["inputSchema"]["properties"]) == {
        "grant",
        "workflow",
        "parameters",
        "mode",
    }
    assert "ok" in by_name["list_instruments"]["outputSchema"]["properties"]


def test_happy_path_pages_reconnects_and_bundles(recorded: dict) -> None:
    steps = {step["name"]: step for step in recorded["steps"]}
    page1 = steps["run_trace_page_1"]["response"]["structuredContent"]["data"]
    assert [record["seq"] for record in page1["records"]] == [0, 1]
    assert page1["has_more"] is True and page1["next_after_seq"] == 2

    catch_ups = [
        step
        for step in recorded["steps"]
        if step["name"].startswith("reconnect_trace_catch_up_")
    ]
    assert catch_ups, "重连后必须用 after_seq 补齐"
    assert catch_ups[0]["request"]["arguments"]["after_seq"] == 2
    last = catch_ups[-1]["response"]["structuredContent"]["data"]
    assert last["has_more"] is False
    assert last["session"]["status"] == "completed"
    assert last["session"]["instrument_id"] == DEFAULT_INSTRUMENT

    session_id = steps["execute_approved_workflow"]["response"]["structuredContent"]["data"][
        "session_id"
    ]
    bundle = steps["get_evidence_bundle"]["response"]["structuredContent"]["data"]
    assert bundle["bundle_hash"].startswith("sha256:")
    assert bundle["manifest"]["session_id"] == session_id
    assert bundle["manifest"]["mode"] == "live"
    assert bundle["manifest"]["revisions"]["workflow"].startswith("sha256:")
    # 每条轨迹都带授权与模式审计字段
    for record in last["records"]:
        assert record["mode"] == "live"
        assert record["grant_id"].startswith("grant_rehearsal_")


def test_cancel_semantics_and_draft_gate_are_recorded(recorded: dict) -> None:
    steps = {step["name"]: step for step in recorded["steps"]}
    discarded = steps["cancel_prepared_run"]["response"]["structuredContent"]["data"]
    assert discarded["session_id"] is None and discarded["cancel_requested"] is True
    assert steps["execute_cancelled_prepared_run"]["error_code"] == "NOT_FOUND"

    cancel_polls = [
        step
        for step in recorded["steps"]
        if step["name"].startswith("cancel_trace_catch_up_")
    ]
    assert cancel_polls[-1]["response"]["structuredContent"]["data"]["session"]["status"] == (
        "cancelled"
    )
    assert steps["cancel_running_run"]["response"]["structuredContent"]["data"][
        "cancel_requested"
    ] is True

    draft = steps["validate_workflow_draft_capability"]["response"]["structuredContent"]["data"]
    assert draft["ok"] is True and draft["capability_lifecycle"] == "draft"
    assert any("prepare_run will refuse" in warning for warning in draft["warnings"])
    refused = steps["prepare_run_draft_refused"]["response"]["structuredContent"]
    assert refused["ok"] is False
    assert refused["error"]["details"]["capability_lifecycle"] == "draft"
    after = steps["prepare_run_after_activation"]["response"]["structuredContent"]["data"]
    assert after["run_id"].startswith("run_")

    conflict = steps["execute_again_same_run"]["response"]["structuredContent"]
    assert conflict["error"]["details"]["session_id"] == (
        steps["execute_approved_workflow"]["response"]["structuredContent"]["data"]["session_id"]
    )
    mcp_error = steps["missing_required_argument"]["response"]
    assert mcp_error["isError"] is True and mcp_error["structuredContent"] is None


def test_fixture_never_contains_token_or_secret(tmp_path: Path) -> None:
    token = secrets.token_urlsafe(24)
    secret = secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory(prefix="sa-rehearsal-leak-") as tmp:
        handle, _facade, workflow = build_embedded_station(
            Path(tmp), token=token, grant_secret=secret
        )
        try:
            report = asyncio.run(
                rehearse(
                    handle.url,
                    token,
                    workflow=workflow,
                    instrument_id=DEFAULT_INSTRUMENT,
                    grant_secret=secret,
                )
            )
        finally:
            handle.stop()
    output = tmp_path / "leak.json"
    report.write(output)
    text = output.read_text(encoding="utf-8")
    assert token not in text
    assert secret not in text
    assert "Bearer " not in text
    # grant 签名是录制的（SD 要看到形状），但密钥本身不可能从中还原
    grant = report.step("prepare_run").arguments["grant"]
    assert grant["signature"].startswith("HS256:")


def test_cli_records_fixture_and_rejects_external_mode_without_credentials(
    tmp_path: Path,
) -> None:
    out = tmp_path / "fixture.json"
    assert main(["--output", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert _scripted(payload) == EXPECTED_SCRIPTED
    assert main(["--url", "http://127.0.0.1:1/mcp", "--output", str(tmp_path / "x.json")]) == 2
