"""M-UI UI-4：运行概览的「离线评测」卡——真实 Runner / Baseline 返回值，基线落盘与回读。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from smartaccess.bootstrap import build_runtime_facade  # noqa: E402
from smartaccess.desktop.pages.dashboard_page import DashboardPage  # noqa: E402
from smartaccess.desktop.shell.theme import SUCCESS  # noqa: E402
from smartaccess.eval.runner import iter_case_paths  # noqa: E402
from smartaccess.shared.config.settings import AppSettings  # noqa: E402

_APP: QApplication | None = None


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or _APP or QApplication([])
    return _APP


def test_dashboard_shows_offline_eval_card_without_baseline(tmp_path: Path) -> None:
    _app()
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))
    page = DashboardPage(facade)

    case_count = len(list(iter_case_paths()))
    assert page._vm.case_count() == case_count
    assert page._eval_title.text() == f"离线评测 · {case_count} 个场景"
    assert page._eval_summary.text() == "最近一次：尚未运行"
    assert page._baseline_summary.text() == "基线：尚无"
    assert page._eval_details_btn.isEnabled() is False
    assert "不代表真实仪器" in page._eval_hint.text()


def test_run_all_reflects_real_runner_results(tmp_path: Path) -> None:
    _app()
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))
    page = DashboardPage(facade)

    results = page._vm.run_eval_all()  # 真实 Runner，每个 case 各一次
    page._on_eval_done(results)

    passed = sum(1 for item in results if item.passed)
    assert f"{passed} 通过 / {len(results) - passed} 失败" in page._eval_summary.text()
    assert page._eval_details_btn.isEnabled()
    assert ("全部通过" in page._eval_summary.text()) == (passed == len(results))
    assert (SUCCESS in page._eval_summary.styleSheet()) == (passed == len(results))
    assert len(page._last_eval) == len(results)
    # 明细来自真实结果：每行都有场景 ID 与真实耗时
    assert all(item.scenario_id and item.duration_seconds >= 0 for item in page._last_eval)


def test_missing_case_directory_is_reported_not_fake_passed(tmp_path: Path, monkeypatch) -> None:
    """打包 / 非仓库环境可能没有 eval case：不能显示“0 通过 / 0 失败 · 全部通过”。"""

    _app()
    from smartaccess.desktop.viewmodels import dashboard_vm

    monkeypatch.setattr(dashboard_vm, "iter_case_paths", lambda: [])
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))
    page = DashboardPage(facade)

    assert page._eval_title.text() == "离线评测 · 未找到场景"
    assert "ai/harness/evals/cases" in page._eval_hint.text()
    assert page._eval_run_btn.isEnabled() is False
    assert page._eval_baseline_btn.isEnabled() is False
    assert page._eval_summary.text() == "无法运行：未找到离线评测场景"

    page._on_eval_done([])

    assert page._eval_summary.text() == "没有可运行的离线评测场景"
    assert "全部通过" not in page._eval_summary.text()


def test_baseline_is_written_to_workspace_and_read_back(tmp_path: Path, monkeypatch) -> None:
    _app()
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))
    page = DashboardPage(facade)
    # 只跑结构校验类 case，保持测试快速；仍然走真实 collect_baseline 与落盘路径
    from smartaccess.desktop.viewmodels import dashboard_vm

    structural = [path for path in dashboard_vm.iter_case_paths() if path.stem < "06"]
    monkeypatch.setattr(dashboard_vm, "iter_case_paths", lambda: structural)

    collection = page._vm.collect_baseline(repeat=2)
    page._on_baseline_done(collection)

    files = sorted((tmp_path / "rsi" / "baseline").glob("*/baseline.json"))
    assert files, "基线应写入 workspace/rsi/baseline/<instrument>/baseline.json"
    payloads = [json.loads(path.read_text(encoding="utf-8")) for path in files]
    assert all(item["kind"] == "eval_baseline" and item["repeat"] == 2 for item in payloads)
    # 按 case 所属配置的设备分组落盘，合并后恰好覆盖传入的全部 case
    written = {sid for item in payloads for sid in item["cases"]}
    expected = {sid for report in collection.reports.values() for sid in report.cases}
    assert written == expected and len(written) == len(structural)
    payload = payloads[0]
    assert "基线采集完成" in page._eval_summary.text()
    assert "尚无离线评测基线" not in page._baseline_summary.text()
    assert "不代表真实设备已连接运行" in page._baseline_summary.toolTip()
    assert page._vm.format_baseline(payload).startswith(payload["instrument_id"])

