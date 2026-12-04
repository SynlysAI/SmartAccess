"""M1-8 × M1-5：AI 访谈草稿在激活前不能用于 prepare_run（引擎 + MCP 工具面端到端）。"""

from __future__ import annotations

import pytest
import yaml

from smartaccess.station.mcp_tools import StationToolError, StationToolset

# 复用引擎测试里的夹具（pytest 默认 prepend 导入模式会把本目录加入 sys.path）
from test_capability_interview import (  # noqa: F401
    EXAMPLE,
    SERIAL,
    FakeGenerator,
    _accept_all,
    _facade,
    _raw_draft,
)


def test_draft_capability_is_refused_by_prepare_run_until_activated(tmp_path) -> None:
    facade = _facade(tmp_path)
    facade._ai_generator = FakeGenerator(_raw_draft())
    scan = facade.scan_instrument_capability(SERIAL, use_uia=False)
    draft = facade.draft_capability(scan, "串口调试助手，UDP 回环")
    facade.save_capability_draft(draft, _accept_all(draft))

    # 共享存储：toolset 立刻看到草稿
    tools = StationToolset(facade=facade)
    entry = tools.list_instruments()["instruments"][0]
    assert entry["capability_lifecycle"] == "draft"

    raw_workflow = yaml.safe_load((EXAMPLE / "workflow.yaml").read_text("utf-8"))
    checked = tools.validate_workflow(raw_workflow, SERIAL)
    assert checked["ok"] is True
    assert checked["capability_lifecycle"] == "draft"
    assert any("prepare_run will refuse" in warning for warning in checked["warnings"])

    with pytest.raises(StationToolError) as excinfo:
        tools.prepare_run(raw_workflow)
    assert excinfo.value.code == "PRECONDITION_FAILED"
    assert excinfo.value.details["capability_lifecycle"] == "draft"

    facade.activate_capability(SERIAL)
    prepared = tools.prepare_run(raw_workflow)
    assert prepared["run_id"].startswith("run_")
    assert tools.list_instruments()["instruments"][0]["capability_lifecycle"] == "active"
