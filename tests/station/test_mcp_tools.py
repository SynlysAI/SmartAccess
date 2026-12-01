"""M1-4/5/6：Unified MCP 工具面（直打 toolset，不经传输层）。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.application.ports import OcrReading
from smartaccess.runtime.domain.run_session import RunContext, RunSessionStatus
from smartaccess.runtime.evolution import CHECK_NAMES
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.contracts import (
    AnchorsContract,
    ExecutionGrant,
    WorkflowContract,
    load_yaml_contract,
)
from smartaccess.station.grant import issue_grant
from smartaccess.station.mcp_tools import StationToolError, StationToolset
from smartaccess.station.run_lock import InstrumentRunLock

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "docs/contracts/examples"
SECRET = "unit-test-grant-secret"
NOW = datetime(2026, 11, 30, 9, 30, tzinfo=timezone(timedelta(hours=8)))
CALC = "通用-演示环境-Windows计算器-01"
SERIAL = "serial_debug_assistant_udp"
OCR_SCRIPT = {
    "display": "46",
    "open_udp_service_button": "UDP 服务已打开",
    "send_button": "已发送: SmartAccess UDP validation",
}


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Station:
    """把门面、工具面、stub 自动化装在一起，并脚本化 OCR。"""

    def __init__(self, tmp_path: Path, *, instruments: tuple[str, ...], secret: str | None = SECRET):
        self.facade = build_runtime_facade(
            AppSettings(workspace_dir=tmp_path, ocr_mode="stub")
        )
        self.tmp_path = tmp_path
        for name in instruments:
            base = EXAMPLES / name
            anchors = load_yaml_contract(base / "anchors.yaml", AnchorsContract)
            self.facade.save_instrument(anchors)
            cap_dir = tmp_path / "anchors" / anchors.profile_id
            cap_dir.mkdir(parents=True, exist_ok=True)
            (cap_dir / "instrument_capability.yaml").write_bytes(
                (base / "instrument_capability.yaml").read_bytes()
            )
        self.automation = self.facade.providers()["automation"]
        self.vision = self.facade._orchestrator._observer._vision
        self.vision.read_roi_text = lambda *, screenshot, anchor, roi=None: OcrReading(
            roi=anchor.id, text=OCR_SCRIPT.get(anchor.id, ""), confidence=0.95
        )
        self.clock = Clock(NOW)
        self.tools = StationToolset(
            facade=self.facade, grant_secret=secret, clock=self.clock
        )
        self._counter = 0

    def show_window(self, title: str) -> None:
        self.automation._window_title = title

    def workflow(self, name: str, **mutate) -> WorkflowContract:
        raw = yaml.safe_load((EXAMPLES / name / "workflow.yaml").read_text("utf-8"))
        for key, value in mutate.items():
            raw[key] = value
        return WorkflowContract.model_validate(raw)

    def raw_workflow(self, name: str) -> dict:
        return yaml.safe_load((EXAMPLES / name / "workflow.yaml").read_text("utf-8"))

    def grant(
        self, workflow: WorkflowContract, instrument_id: str, *, sign: bool = True, **overrides
    ) -> dict:
        payload = {
            "grant_id": f"grant_{self._counter}",
            "subject": "user:zhangsan",
            "instrument_id": instrument_id,
            "workflow_revision": workflow.content_revision,
            "parameters": {"value": {"min": 1024, "max": 65535}},
            "scope": ["execute"],
            "issued_at": (self.clock.now - timedelta(minutes=10)).isoformat(),
            "expires_at": (self.clock.now + timedelta(hours=2)).isoformat(),
            "approver": "user:lisi",
        }
        self._counter += 1
        payload.update(overrides)
        grant = ExecutionGrant.model_validate(payload)
        signed = issue_grant(grant, secret=SECRET) if sign else grant
        return signed.model_dump(mode="json")

    def wait_until_finished(self, session_id: str, timeout: float = 20.0) -> RunSessionStatus:
        import time

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            session = self.facade.get_session(session_id)
            if session is not None and session.status in {
                RunSessionStatus.COMPLETED,
                RunSessionStatus.FAILED,
                RunSessionStatus.CANCELLED,
            }:
                return session.status
            time.sleep(0.05)
        raise AssertionError(f"session {session_id} did not finish")


@pytest.fixture
def calc(tmp_path: Path) -> Station:
    station = Station(tmp_path, instruments=("windows_calculator",))
    station.show_window("Calculator")
    return station


@pytest.fixture
def serial(tmp_path: Path) -> Station:
    station = Station(tmp_path, instruments=("serial_debug_assistant_udp",))
    station.show_window("串口调试助手")
    return station


# ----------------------------------------------------------------- instrument
def test_list_instruments_reports_capability_and_window(calc: Station) -> None:
    data = calc.tools.list_instruments()
    assert len(data["instruments"]) == 1
    entry = data["instruments"][0]
    assert entry["instrument_id"] == CALC
    assert entry["capability_revision"].startswith("sha256:")
    assert entry["action_count"] == 7
    assert entry["window_present"] is True
    assert entry["busy"] is False


def test_get_instrument_capabilities(calc: Station, tmp_path: Path) -> None:
    data = calc.tools.get_instrument_capabilities(CALC)
    assert data["revision"] == data["capability"]["revision"]
    assert {a["kind"] for a in data["capability"]["actions"]} == {"command", "query"}

    # 只有 anchors、没有能力描述的仪器 → NOT_FOUND，而不是静默返回空能力
    bare = load_yaml_contract(EXAMPLES / "anchors.yaml", AnchorsContract)
    calc.facade.save_instrument(bare)
    calc.tools.reload_capabilities()
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.get_instrument_capabilities(bare.profile_id)
    assert excinfo.value.code == "NOT_FOUND"


def test_get_instrument_state_and_unknown_instrument(calc: Station) -> None:
    state = calc.tools.get_instrument_state(CALC)
    assert state["window"]["present"] is True
    assert state["active_session"] is None
    assert state["busy_reason"] is None
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.get_instrument_state("ghost-device")
    assert excinfo.value.code == "NOT_FOUND"


def test_capture_screen_and_missing_window(calc: Station) -> None:
    shot = calc.tools.capture_screen(CALC)
    assert shot["png_base64"]
    assert shot["width"] == 1280 and shot["height"] == 860
    cropped = calc.tools.capture_screen(CALC, {"x": 0.1, "y": 0.1, "width": 0.5, "height": 0.5})
    assert cropped["region_applied"] is False  # stub 返回的不是 PNG，裁剪退回整图
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.capture_screen(CALC, {"x": 0.9, "width": 0.5})
    assert excinfo.value.code == "INVALID_ARGUMENT"
    calc.show_window("Something Else")
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.capture_screen(CALC)
    assert excinfo.value.code == "PRECONDITION_FAILED"


def test_resolve_anchor_returns_candidates_without_click_ability(calc: Station) -> None:
    data = calc.tools.resolve_anchor(CALC, "display")
    assert data["candidates"][0]["view_id"] == "main"
    assert data["candidates"][0]["observe_pixel_at_current_size"]["width"] > 0
    assert data["observed"]["text"] == "46"
    assert not any("click" in key for key in data)
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.resolve_anchor(CALC, "ghost_anchor")
    assert excinfo.value.code == "NOT_FOUND"


# ------------------------------------------------------------------ workflow
def test_validate_workflow_ok_and_issues(calc: Station) -> None:
    ok = calc.tools.validate_workflow(calc.raw_workflow("windows_calculator"), CALC)
    assert ok["ok"] is True and ok["issues"] == []
    assert ok["workflow_revision"].startswith("sha256:")
    assert ok["runtime_inputs"] == []

    raw = calc.raw_workflow("windows_calculator")
    raw["steps"][0]["anchor_id"] = "ghost_anchor"
    bad = calc.tools.validate_workflow(raw, CALC)
    assert bad["ok"] is False
    assert any("ghost_anchor" in issue for issue in bad["issues"])

    with pytest.raises(StationToolError) as excinfo:
        calc.tools.validate_workflow({"metadata": {}}, CALC)
    assert excinfo.value.code == "INVALID_ARGUMENT"


def test_prepare_run_without_valid_grant_is_denied_with_zero_ui_actions(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    unsigned = serial.grant(workflow, SERIAL, sign=False)
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.prepare_run(unsigned, serial.raw_workflow("serial_debug_assistant_udp"))
    assert excinfo.value.code == "PERMISSION_DENIED"
    assert excinfo.value.details["step"] == "signature"
    assert serial.automation.actions == []


def test_prepare_run_requires_configured_secret(serial: Station, tmp_path: Path) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    grant = serial.grant(workflow, SERIAL)
    no_secret = StationToolset(
        facade=serial.facade, workspace_dir=tmp_path, grant_secret=None, clock=serial.clock
    )
    with pytest.raises(StationToolError) as excinfo:
        no_secret.prepare_run(grant, serial.raw_workflow("serial_debug_assistant_udp"))
    assert excinfo.value.code == "PERMISSION_DENIED"
    assert "SMARTACCESS_GRANT_SECRET" in excinfo.value.message


def test_prepare_run_happy_path_and_precheck(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    prepared = serial.tools.prepare_run(
        serial.grant(workflow, SERIAL), serial.raw_workflow("serial_debug_assistant_udp")
    )
    assert prepared["run_id"].startswith("run_")
    assert prepared["precheck"]["window"]["present"] is True
    assert prepared["precheck"]["anchors"]["unresolvable"] == []
    assert prepared["parameters"]["set_local_port"] == {"value": 8889.0}
    assert serial.automation.actions == []


def test_prepare_run_rejects_window_missing(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    serial.show_window("Nothing Open")
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.prepare_run(
            serial.grant(workflow, SERIAL), serial.raw_workflow("serial_debug_assistant_udp")
        )
    assert excinfo.value.code == "PRECONDITION_FAILED"
    assert excinfo.value.details["precheck"]["window"]["present"] is False


def test_prepare_run_parameter_outside_grant_range(serial: Station) -> None:
    raw = serial.raw_workflow("serial_debug_assistant_udp")
    raw["steps"][1]["value"] = "{input}"
    workflow = WorkflowContract.model_validate(raw)
    # 在 capability 范围内、但超出授权范围 → 这是授权问题，不是参数问题
    grant = serial.grant(workflow, SERIAL, parameters={"value": {"min": 1024, "max": 2000}})
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.prepare_run(grant, raw, parameters={"set_local_port": 8889})
    assert excinfo.value.code == "PERMISSION_DENIED"
    assert excinfo.value.details["step"] == "parameters"


def test_prepare_run_parameter_outside_capability_range(serial: Station) -> None:
    raw = serial.raw_workflow("serial_debug_assistant_udp")
    raw["steps"][1]["value"] = "{input}"
    workflow = WorkflowContract.model_validate(raw)
    grant = serial.grant(workflow, SERIAL, parameters={"value": {"min": 0, "max": 70000}})
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.prepare_run(grant, raw, parameters={"set_local_port": 80})
    assert excinfo.value.code == "INVALID_ARGUMENT"
    assert any("out of range" in issue for issue in excinfo.value.details["issues"])


def test_prepare_run_missing_runtime_input(serial: Station) -> None:
    raw = serial.raw_workflow("serial_debug_assistant_udp")
    raw["steps"][1]["value"] = "{input}"
    workflow = WorkflowContract.model_validate(raw)
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.prepare_run(serial.grant(workflow, SERIAL), raw)
    assert excinfo.value.code == "INVALID_ARGUMENT"
    assert any("runtime input is missing" in issue for issue in excinfo.value.details["issues"])


def test_prepare_run_rejects_unsupported_mode(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.prepare_run(
            serial.grant(workflow, SERIAL),
            serial.raw_workflow("serial_debug_assistant_udp"),
            mode="shadow_replay",
        )
    assert excinfo.value.code == "INVALID_ARGUMENT"


def test_prepare_run_conflicts_when_instrument_busy(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    running = serial.facade._run_sessions.create_session(
        "wf_other", device_id=SERIAL, trigger_source="local"
    )
    running.status = RunSessionStatus.RUNNING
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.prepare_run(
            serial.grant(workflow, SERIAL), serial.raw_workflow("serial_debug_assistant_udp")
        )
    assert excinfo.value.code == "CONFLICT"
    assert excinfo.value.details["session_id"] == running.session_id


def test_execute_requires_prepared_run(serial: Station) -> None:
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.execute_approved_workflow("run_unknown")
    assert excinfo.value.code == "NOT_FOUND"


def test_execute_rejects_expired_grant(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    prepared = serial.tools.prepare_run(
        serial.grant(workflow, SERIAL), serial.raw_workflow("serial_debug_assistant_udp")
    )
    serial.clock.now += timedelta(hours=3)
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.execute_approved_workflow(prepared["run_id"])
    assert excinfo.value.code == "PERMISSION_DENIED"
    assert excinfo.value.details["step"] == "validity"
    assert serial.automation.actions == []
    with pytest.raises(StationToolError):
        serial.tools.execute_approved_workflow(prepared["run_id"])  # 已被丢弃


def test_execute_rejects_when_anchors_changed_since_prepare(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    prepared = serial.tools.prepare_run(
        serial.grant(workflow, SERIAL), serial.raw_workflow("serial_debug_assistant_udp")
    )
    anchors = serial.facade.get_instrument(SERIAL)
    anchors.anchors[0].notes = "edited after prepare"
    serial.facade.save_instrument(anchors)
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.execute_approved_workflow(prepared["run_id"])
    assert excinfo.value.code == "PRECONDITION_FAILED"
    assert serial.automation.actions == []


def test_execute_happy_path_records_grant_and_locks_instrument(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    grant = serial.grant(workflow, SERIAL)
    prepared = serial.tools.prepare_run(grant, serial.raw_workflow("serial_debug_assistant_udp"))
    result = serial.tools.execute_approved_workflow(prepared["run_id"])
    session_id = result["session_id"]
    assert result["mode"] == "live"
    assert serial.tools.get_instrument_state(SERIAL)["busy_reason"]["run_id"] == prepared["run_id"]

    # 同一 run 重复执行 → CONFLICT 并带出已有 session，便于断连重试
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.execute_approved_workflow(prepared["run_id"])
    assert excinfo.value.code == "CONFLICT"
    assert excinfo.value.details["session_id"] == session_id

    assert serial.wait_until_finished(session_id) == RunSessionStatus.COMPLETED
    session = serial.facade.get_session(session_id)
    assert session.trigger_source == "mcp"
    assert session.context.grant_id == grant["grant_id"]
    trace = serial.tools.get_run_trace(session_id)
    assert all(r["grant_id"] == grant["grant_id"] for r in trace["records"])
    assert all(r["mode"] == "live" for r in trace["records"])
    # 终态后锁被惰性回收
    assert serial.tools.get_instrument_state(SERIAL)["busy_reason"] is None


def test_execute_dry_run_never_touches_instrument(calc: Station) -> None:
    workflow = calc.workflow("windows_calculator")
    prepared = calc.tools.prepare_run(
        calc.grant(workflow, CALC, parameters={}), calc.raw_workflow("windows_calculator"),
        mode="shadow_dry_run",
    )
    result = calc.tools.execute_approved_workflow(prepared["run_id"])
    assert calc.wait_until_finished(result["session_id"]) == RunSessionStatus.COMPLETED
    assert calc.automation.actions == []
    trace = calc.tools.get_run_trace(result["session_id"])
    assert {r["mode"] for r in trace["records"]} == {"shadow_dry_run"}


def test_cancel_run_before_and_after_execution(serial: Station) -> None:
    workflow = serial.workflow("serial_debug_assistant_udp")
    grant = serial.grant(workflow, SERIAL)
    first = serial.tools.prepare_run(grant, serial.raw_workflow("serial_debug_assistant_udp"))
    discarded = serial.tools.cancel_run(first["run_id"])
    assert discarded["cancel_requested"] is True
    with pytest.raises(StationToolError) as excinfo:
        serial.tools.execute_approved_workflow(first["run_id"])
    assert excinfo.value.code == "NOT_FOUND"

    second = serial.tools.prepare_run(grant, serial.raw_workflow("serial_debug_assistant_udp"))
    executed = serial.tools.execute_approved_workflow(second["run_id"])
    cancelled = serial.tools.cancel_run(second["run_id"])
    assert cancelled["cancel_requested"] is True
    assert cancelled["session_id"] == executed["session_id"]
    assert serial.wait_until_finished(executed["session_id"]) in {
        RunSessionStatus.CANCELLED,
        RunSessionStatus.COMPLETED,
    }


# ---------------------------------------------------------------------- data
def test_list_data_assets_pages_through_run_artifacts(calc: Station) -> None:
    workflow = calc.workflow("windows_calculator")
    prepared = calc.tools.prepare_run(
        calc.grant(workflow, CALC, parameters={}), calc.raw_workflow("windows_calculator")
    )
    session_id = calc.tools.execute_approved_workflow(prepared["run_id"])["session_id"]
    calc.wait_until_finished(session_id)
    run_dir = calc.tmp_path / "runs" / session_id
    (run_dir / "ocr").mkdir(exist_ok=True)
    (run_dir / "ocr" / "display.json").write_text("{}", encoding="utf-8")
    (run_dir / "derived" / "peaks.json").parent.mkdir(exist_ok=True)
    (run_dir / "derived" / "peaks.json").write_text("[]", encoding="utf-8")

    first = calc.tools.list_data_assets(CALC, limit=1)
    assert first["total"] >= 3
    assert len(first["assets"]) == 1
    assert first["assets"][0]["instrument_id"] == CALC
    assert first["next_cursor"]
    second = calc.tools.list_data_assets(CALC, limit=1, cursor=first["next_cursor"])
    assert second["assets"][0]["asset_id"] != first["assets"][0]["asset_id"]
    everything = calc.tools.list_data_assets(CALC, limit=500)
    kinds = {asset["kind"] for asset in everything["assets"]}
    assert {"ocr", "derived"} <= kinds
    assert all(asset["relative_path"] != "run_trace.jsonl" for asset in everything["assets"])
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.list_data_assets(CALC, limit=0)
    assert excinfo.value.code == "INVALID_ARGUMENT"


def test_parse_data_asset_unknown_or_malformed_asset(calc: Station) -> None:
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.parse_data_asset("not-an-asset-id")
    assert excinfo.value.code == "INVALID_ARGUMENT"
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.parse_data_asset("asset_0000000000000099")
    assert excinfo.value.code == "NOT_FOUND"


# ------------------------------------------------------------------ evidence
def test_get_run_trace_cursor_and_not_found(calc: Station) -> None:
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.get_run_trace("run_nope")
    assert excinfo.value.code == "NOT_FOUND"
    workflow = calc.workflow("windows_calculator")
    prepared = calc.tools.prepare_run(
        calc.grant(workflow, CALC, parameters={}), calc.raw_workflow("windows_calculator")
    )
    session_id = calc.tools.execute_approved_workflow(prepared["run_id"])["session_id"]
    calc.wait_until_finished(session_id)
    page = calc.tools.get_run_trace(session_id, limit=3)
    assert [r["seq"] for r in page["records"]] == [0, 1, 2]
    assert page["has_more"] is True
    rest = calc.tools.get_run_trace(session_id, after_seq=page["next_after_seq"], limit=100)
    assert rest["has_more"] is False
    assert rest["records"][0]["seq"] == 3
    assert rest["session"]["instrument_id"] == CALC
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.get_run_trace(session_id, after_seq=-1)
    assert excinfo.value.code == "INVALID_ARGUMENT"


def test_get_evidence_bundle(calc: Station) -> None:
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.get_evidence_bundle("run_nope")
    assert excinfo.value.code == "NOT_FOUND"
    workflow = calc.workflow("windows_calculator")
    prepared = calc.tools.prepare_run(
        calc.grant(workflow, CALC, parameters={}), calc.raw_workflow("windows_calculator")
    )
    session_id = calc.tools.execute_approved_workflow(prepared["run_id"])["session_id"]
    calc.wait_until_finished(session_id)
    bundle = calc.tools.get_evidence_bundle(session_id)
    assert bundle["bundle_hash"].startswith("sha256:")
    assert bundle["manifest"]["session_id"] == session_id
    assert (calc.tmp_path / "bundles" / bundle["bundle_hash"][7:]).exists()


def _proposal_payload(calc: Station, **overrides) -> dict:
    anchors = calc.facade.get_instrument(CALC)
    payload = {
        "proposal_id": "prop_20261201_001",
        "source_system": "science_discovery",
        "artifact_type": "anchor",
        "artifact_id": CALC,
        "base_revision": anchors.content_revision,
        "mutation": [
            {
                "op": "set_observe_region",
                "anchor_id": "display",
                "region": {"x": 0.1, "y": 0.8, "width": 0.6, "height": 0.1},
            }
        ],
        "evidence_refs": [{"kind": "eval_case", "ref": "windows_calculator_ocr"}],
        "risk_level": "R1",
        "rationale": "observation region misses the right edge",
        "created_at": NOW.isoformat(),
    }
    payload.update(overrides)
    return payload


def test_submit_proposal_validates_and_persists_without_applying(calc: Station) -> None:
    result = calc.tools.submit_proposal(_proposal_payload(calc))

    assert result["status"] == "candidate"
    assert result["duplicate"] is False
    assert result["target_revision"] != result["base_revision"]
    assert result["effective_risk_level"] == "R1"
    assert [check["name"] for check in result["checks"]] == list(CHECK_NAMES)
    assert all(check["passed"] for check in result["checks"])
    stored = json.loads(
        (calc.tmp_path / "evolution" / "proposals" / "prop_20261201_001" / "validation.json").read_text("utf-8")
    )
    assert stored["status"] == "candidate"
    assert stored["target_revision"] == result["target_revision"]
    # 当前 anchors.yaml 未被改动。
    assert calc.facade.get_instrument(CALC).content_revision == result["base_revision"]


def test_submit_proposal_rejects_stale_base_without_raising(calc: Station) -> None:
    result = calc.tools.submit_proposal(
        _proposal_payload(calc, proposal_id="prop_stale", base_revision="sha256:" + "0" * 64)
    )

    assert result["status"] == "rejected"
    assert {issue["code"] for issue in result["issues"]} == {"STALE_BASE_REVISION"}
    assert result["issues"][0]["details"]["current_revision"] == calc.facade.get_instrument(CALC).content_revision


def test_submit_proposal_rejects_missing_evidence(calc: Station) -> None:
    result = calc.tools.submit_proposal(
        _proposal_payload(
            calc,
            proposal_id="prop_ev",
            evidence_refs=[{"kind": "eval_case", "ref": "not_a_case"}],
        )
    )

    assert result["status"] == "rejected"
    assert {issue["code"] for issue in result["issues"]} == {"EVIDENCE_MISSING"}


def test_submit_proposal_shape_errors_are_invalid_argument(calc: Station) -> None:
    with pytest.raises(StationToolError) as excinfo:
        calc.tools.submit_proposal(_proposal_payload(calc, proposal_id="prop_2", artifact_type="weight"))
    assert excinfo.value.code == "INVALID_ARGUMENT"

    with pytest.raises(StationToolError) as excinfo:
        calc.tools.submit_proposal(_proposal_payload(calc, proposal_id="prop_3", mutation=[]))
    assert excinfo.value.code == "INVALID_ARGUMENT"

    with pytest.raises(StationToolError) as excinfo:
        calc.tools.submit_proposal("not-an-object")
    assert excinfo.value.code == "INVALID_ARGUMENT"


def test_submit_proposal_is_idempotent_and_conflicts_on_different_content(calc: Station) -> None:
    first = calc.tools.submit_proposal(_proposal_payload(calc))
    again = calc.tools.submit_proposal(_proposal_payload(calc))
    assert again["duplicate"] is True
    assert again["target_revision"] == first["target_revision"]

    with pytest.raises(StationToolError) as excinfo:
        calc.tools.submit_proposal(_proposal_payload(calc, risk_level="R2"))
    assert excinfo.value.code == "CONFLICT"
    assert excinfo.value.details["existing_target_revision"] == first["target_revision"]


# ---------------------------------------------------------------------- lock
def test_run_lock_releases_lazily_on_terminal_session() -> None:
    statuses = {"s1": "running"}
    lock = InstrumentRunLock(session_status=statuses.get)
    assert lock.acquire(CALC, run_id="r1", mode="live") is not None
    assert lock.is_busy(CALC) is True
    assert lock.acquire(CALC, run_id="r2", mode="live") is None
    lock.bind_session("r1", "s1")
    assert lock.holder(CALC).session_id == "s1"
    statuses["s1"] = "completed"
    assert lock.is_busy(CALC) is False
    assert lock.acquire(CALC, run_id="r2", mode="live") is not None
    assert lock.release("r2") is True
    assert lock.release("r2") is False


def test_run_context_defaults_to_live() -> None:
    assert RunContext().executes_actions is True
    assert RunContext(mode="shadow_replay").executes_actions is False
