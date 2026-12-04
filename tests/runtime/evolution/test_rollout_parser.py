"""M3-8：parser 灰度——激活升 patch 版本成为正式版本、golden 集激活校验、失败 / 回滚退役、启动恢复补校验。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from test_parser_evaluator import Station, _sample

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.data_intelligence.parser_registry import ParserRegistry
from smartaccess.data_intelligence.service import compute_parse
from smartaccess.shared.config.settings import AppSettings

ACTOR = "local:zhangsan"


def _approved_parser(workspace: Path, station: Station, proposal_id: str) -> str:
    run = station.evaluate(proposal_id)
    assert run is not None and run.decision == "PASS", run
    station.service.transition(proposal_id, "validated")
    station.service.transition(proposal_id, "approved", actor=ACTOR)
    return run.candidate_revision


def test_canary_activates_a_patch_version_and_settles_active(tmp_path: Path) -> None:
    station = Station(tmp_path, goldens=6)
    service = station.service
    target = _approved_parser(tmp_path, station, "prop_parser_canary_01")
    registry = station.registry
    assert registry.get("spectrum.csv").key == "spectrum.csv@1.0.0"

    service.transition("prop_parser_canary_01", "canary", actor=ACTOR)

    active = registry.get("spectrum.csv")
    assert active.key == "spectrum.csv@1.0.1" and active.config_hash == target
    assert (station.version_dir.parent / "1.0.1" / "parser.yaml").is_file()
    # settle 在 → canary 审计落盘后同步完成：不需要任何真实运行就已经是 active
    assert service.lifecycle.status("prop_parser_canary_01") == "active"
    last = service.lifecycle.history("prop_parser_canary_01")[-1]
    assert last.from_status == "canary" and last.to_status == "active"
    assert last.actor == "rollout-monitor" and "6/6" in last.reason
    status = service.rollout.status("prop_parser_canary_01")
    assert status["state"] == "active" and status["runs_done"] == 6 and status["runs_required"] == 6
    assert all(run["status"] == "completed" and run["evidence_ok"] for run in status["runs"])
    assert status["runs"][0]["session_id"].startswith("golden:")
    release = json.loads(
        (tmp_path / "evolution" / "releases" / "prop_parser_canary_01" / "release.json").read_text(
            encoding="utf-8"
        )
    )
    assert release["state"] == "active" and release["candidate_version"] == "1.0.1"
    # 基线 spec 备份可回读
    backup = json.loads(
        (tmp_path / "evolution" / "releases" / "prop_parser_canary_01" / "baseline.json").read_text(
            encoding="utf-8"
        )
    )["document"]
    assert backup["version"] == "1.0.0" and backup["config"]["delimiter"] == ","


def test_verification_failure_retires_the_candidate_and_restores_baseline(tmp_path: Path) -> None:
    station = Station(tmp_path, goldens=6)
    service = station.service
    target = _approved_parser(tmp_path, station, "prop_parser_canary_02")

    # 评测之后新增一条「基线能过、候选过不了」的 golden：激活校验必须抓住它
    sample = _sample(99).replace(";", ",")
    sample_path = station.version_dir / "samples" / "late.csv"
    sample_path.write_text(sample, encoding="utf-8")
    output, qc, _ = compute_parse(sample.encode("utf-8"), station.spec)
    (station.version_dir / "golden" / "late.json").write_text(
        json.dumps(
            {
                "sample": "samples/late.csv",
                "raw_sha256": hashlib.sha256(sample.encode("utf-8")).hexdigest(),
                "qc_status": qc.status,
                "n_points": output["n_points"],
                "peaks": output["peaks"],
            }
        ),
        encoding="utf-8",
    )

    service.transition("prop_parser_canary_02", "canary", actor=ACTOR)

    assert service.lifecycle.status("prop_parser_canary_02") == "rolled_back"
    active = station.registry.get("spectrum.csv")
    assert active.key == "spectrum.csv@1.0.0" and active.config_hash != target
    retired_dir = station.version_dir.parent / "1.0.1"
    marker = json.loads((retired_dir / "RETIRED").read_text(encoding="utf-8"))
    assert marker["spec"] == "spectrum.csv@1.0.1" and "golden:late" in marker["reason"]
    status = service.rollout.status("prop_parser_canary_02")
    assert status["state"] == "rolled_back" and status["runs_done"] == 7
    assert status["runs"][-1]["status"] == "failed"
    assert status["runs"][-1]["session_id"] == "golden:late"
    last = service.lifecycle.history("prop_parser_canary_02")[-1]
    assert last.to_status == "rolled_back" and last.actor == "rollout-monitor"
    # 重启后不会再把退役版本注册回来；下一个 patch 号跳过它
    fresh = ParserRegistry.builtin()
    fresh.load_installed(tmp_path / "parsers")
    assert fresh.get("spectrum.csv").key == "spectrum.csv@1.0.0"
    assert fresh.next_patch_version("spectrum.csv", root=tmp_path / "parsers") == "1.0.2"


def test_manual_rollback_after_activation_retires_the_version(tmp_path: Path) -> None:
    station = Station(tmp_path, goldens=6)
    service = station.service
    _approved_parser(tmp_path, station, "prop_parser_canary_03")
    service.transition("prop_parser_canary_03", "canary", actor=ACTOR)
    assert station.registry.get("spectrum.csv").key == "spectrum.csv@1.0.1"

    service.transition("prop_parser_canary_03", "rolled_back", actor=ACTOR, reason="换回稳定版")

    assert station.registry.get("spectrum.csv").key == "spectrum.csv@1.0.0"
    assert (station.version_dir.parent / "1.0.1" / "RETIRED").is_file()
    assert service.rollout.status("prop_parser_canary_03")["state"] == "rolled_back"


def test_startup_recovery_settles_a_canary_that_never_got_verified(tmp_path: Path) -> None:
    station = Station(tmp_path, goldens=6)
    _approved_parser(tmp_path, station, "prop_parser_canary_04")
    # 绕过 lifecycle 直接部署：模拟「激活后、settle 前」断电
    station.service.rollout.start_canary("prop_parser_canary_04", actor=ACTOR)
    assert station.service.rollout.status("prop_parser_canary_04")["state"] == "canary"

    rebooted = build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))
    status = rebooted.evolution.rollout.status("prop_parser_canary_04")
    assert status["state"] == "active" and status["runs_done"] == 6
    assert rebooted.evolution.lifecycle.status("prop_parser_canary_04") == "active"
    assert rebooted.data_intelligence.registry.get("spectrum.csv").key == "spectrum.csv@1.0.1"


def test_activation_refuses_a_proposal_that_targets_a_non_active_version(tmp_path: Path) -> None:
    station = Station(tmp_path, goldens=6)
    _approved_parser(tmp_path, station, "prop_parser_canary_05")
    station.service.transition("prop_parser_canary_05", "canary", actor=ACTOR)  # 现在 1.0.1 是正式版本
    _approved_parser(tmp_path, station, "prop_parser_canary_06")  # 仍以 1.0.0 为基线的旧提案

    # 旧提案的基线 1.0.0 已不是最高版本：不能在它之上激活
    import pytest

    from smartaccess.runtime.evolution import RolloutError

    with pytest.raises(RolloutError) as exc:
        station.service.rollout.start_canary("prop_parser_canary_06", actor=ACTOR)
    assert exc.value.code == "NOT_ACTIVE_VERSION"
    assert station.registry.get("spectrum.csv").key == "spectrum.csv@1.0.1"
