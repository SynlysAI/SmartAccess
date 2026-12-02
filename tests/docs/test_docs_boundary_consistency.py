"""文档边界一致性检查：SmartAccess = Edge Evolution Runtime，RSI Intelligence 属 ScienceDiscovery。

三件事：

1. 活文档里不得残留把候选生成 / 策略搜索放在 SmartAccess 的旧措辞；
2. 活文档里必须有明确的三层边界表述与契约入口；
3. 代码结构与文档一致：没有 ``rsi/`` 目录，``runtime/evolution`` 不碰任何 LLM 客户端。

CHANGELOG、``docs/superpowers/``、``ai/memory/`` 是历史记录，会合法地引用旧措辞，不在扫描范围内。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS = REPO_ROOT / "docs"

OVERVIEW = DOCS / "architecture/ai-native-station-overview.zh-CN.md"
PRD = DOCS / "PRD-station-intelligence.zh-CN.md"
DEV_PRD = DOCS / "DEV-PRD-station-intelligence.zh-CN.md"
ROADMAP = DOCS / "roadmap/station-rsi-milestones.zh-CN.md"
INTERFACES = DOCS / "contracts/interfaces.md"
MCP_SERVER = DOCS / "contracts/mcp-server.zh-CN.md"
README = REPO_ROOT / "README.md"

LIVING_DOCS = (OVERVIEW, PRD, DEV_PRD, ROADMAP, INTERFACES, MCP_SERVER, README)

# 旧措辞：这些句子只在「SA 自己搜索 / 自己变好」的世界观下成立。
FORBIDDEN_PHRASES = (
    "站端自己变好",
    "自动开始第一次进化",
    "LLM 提议 + 阈值网格",
    "rsi/operators",
    "rsi/scorecard",
    "rsi/acceptance",
    "rsi/shadow",
    "rsi/rollout",
)

# 必需措辞：每份活文档至少要能独立说清自己的边界。
REQUIRED_PHRASES: dict[Path, tuple[str, ...]] = {
    OVERVIEW: ("Edge Evolution Runtime", "RSI Intelligence", "ScienceDiscovery", "SpecLabOS"),
    PRD: ("Edge Evolution Runtime", "ScienceDiscovery", "Improvement Proposal"),
    DEV_PRD: ("Edge Evolution Runtime", "RSI Intelligence", "ScienceDiscovery"),
    ROADMAP: ("Edge Evolution Runtime", "ScienceDiscovery"),
    INTERFACES: (
        "improvement_proposal.yaml",
        "evaluation_result.yaml",
        "source_system",
        "target_revision",
        "服务端",
        "science_discovery",
    ),
    MCP_SERVER: ("Improvement Proposal", "science_discovery", "target_revision", "candidate"),
    README: ("Edge Evolution Runtime", "RSI Intelligence"),
}


@pytest.mark.parametrize("doc", LIVING_DOCS, ids=lambda path: path.name)
def test_living_doc_exists(doc: Path) -> None:
    assert doc.is_file(), f"missing living doc: {doc}"


@pytest.mark.parametrize("doc", LIVING_DOCS, ids=lambda path: path.name)
def test_living_doc_has_no_candidate_generation_in_smartaccess(doc: Path) -> None:
    text = doc.read_text(encoding="utf-8")
    hits = [phrase for phrase in FORBIDDEN_PHRASES if phrase in text]
    assert not hits, f"{doc.name} still describes SmartAccess as generating candidates: {hits}"


@pytest.mark.parametrize("doc", LIVING_DOCS, ids=lambda path: path.name)
def test_living_doc_states_the_boundary(doc: Path) -> None:
    text = doc.read_text(encoding="utf-8")
    missing = [phrase for phrase in REQUIRED_PHRASES[doc] if phrase not in text]
    assert not missing, f"{doc.name} lacks boundary wording: {missing}"


def test_overview_puts_rsi_intelligence_in_science_discovery_only() -> None:
    text = OVERVIEW.read_text(encoding="utf-8")
    # 角色表：ScienceDiscovery 行必须带 RSI Intelligence，SmartAccess 行不得带。
    rows = [line for line in text.splitlines() if line.startswith(("| ScienceDiscovery |", "| SmartAccess |"))]
    assert rows, "overview must keep the three-repo role table"
    sd_rows = [row for row in rows if row.startswith("| ScienceDiscovery |")]
    sa_rows = [row for row in rows if row.startswith("| SmartAccess |")]
    assert any("RSI Intelligence" in row for row in sd_rows)
    assert all("RSI Intelligence" not in row.split("|")[2] for row in sa_rows), (
        "SmartAccess role cell must not claim RSI Intelligence"
    )
    assert any("Edge Evolution Runtime" in row for row in sa_rows)


def test_interfaces_define_server_side_target_revision_and_whitelist() -> None:
    text = INTERFACES.read_text(encoding="utf-8")
    for section in ("\n## 19.", "\n## 20.", "\n## 21."):
        assert section in text, f"interfaces.md missing {section.strip()}"
    section_19 = text.split("\n## 19.", 1)[1].split("\n## 20.", 1)[0]
    assert "服务端" in section_19
    assert "白名单" in section_19
    assert "MUTATION_OP_NOT_ALLOWED" in text
    assert "PASS | FAIL | INSUFFICIENT_EVIDENCE | REQUIRES_HUMAN_REVIEW" in text


def test_examples_for_evolution_contracts_exist() -> None:
    examples = DOCS / "contracts/examples/evolution"
    assert (examples / "improvement_proposal.yaml").is_file()
    assert (examples / "evaluation_result.yaml").is_file()


def test_no_rsi_package_in_source_tree() -> None:
    assert not (REPO_ROOT / "src/smartaccess/rsi").exists(), (
        "src/smartaccess/rsi/ must not exist: internal naming is runtime/evolution/"
    )


def test_m3_evolution_runtime_is_documented_and_ui_has_no_candidate_generation() -> None:
    """M3 闭环的文档口径：人工判断路径、部署后观察式灰度、15 个工具；进化页无「生成候选」按钮。"""

    dev_prd = (DOCS / "DEV-PRD-station-intelligence.zh-CN.md").read_text(encoding="utf-8")
    assert "REQUIRES_HUMAN_REVIEW" in dev_prd
    assert "部署后观察" in dev_prd
    assert "get_evaluation_result" in dev_prd
    mcp = (DOCS / "contracts/mcp-server.zh-CN.md").read_text(encoding="utf-8")
    assert "get_evaluation_result" in mcp and "15 个工具" in mcp
    roadmap = (DOCS / "roadmap/station-rsi-milestones.zh-CN.md").read_text(encoding="utf-8")
    assert "✅ M3-7" in roadmap and "✅ M3-9" in roadmap
    page = (REPO_ROOT / "src/smartaccess/desktop/pages/evolution_page.py").read_text(encoding="utf-8")
    assert '_button("生成' not in page and 'QPushButton("生成' not in page
    interfaces = (DOCS / "contracts/interfaces.md").read_text(encoding="utf-8")
    assert "## 22." in interfaces and "lifecycle.jsonl" in interfaces


def test_evolution_runtime_does_not_import_llm_clients() -> None:
    evolution = REPO_ROOT / "src/smartaccess/runtime/evolution"
    assert evolution.is_dir(), "runtime/evolution/ must exist (M3-2)"
    forbidden = re.compile(r"ai_generator|openai|anthropic|langchain|SmartAccessAiGenerator|draft_capability_profile|draft_from_prompt")
    offenders: list[str] = []
    for path in sorted(evolution.rglob("*.py")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if forbidden.search(line):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{lineno}: {line.strip()}")
    assert not offenders, "runtime/evolution must stay deterministic:\n" + "\n".join(offenders)

