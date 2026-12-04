"""Evaluation Case 契约（``rsi_case.yaml``）：从一次真实运行固化出来的可重放场景。

由 SmartAccess 固化（M3-3），供 Edge Evaluation 与 AI Agent 侧的 RSI 循环共用；文件名沿用 ``rsi_case``
（对外术语）。每个 case **自带**固化那一刻的 anchors / workflow 副本，以及脚本化 OCR 文本（trace 里每个
锚点最后一次实际读数），让评测在没有仪器、没有 OCR 服务的条件下可复现。

```text
<workspace>/evolution/cases/<case_id>/
├── case.yaml        # 本契约
├── anchors.yaml     # 固化时的设备锚点配置副本
├── workflow.yaml    # 固化时的工作流副本
└── frames/          # 每个观测步的录制截图（M3-8 anchor 重放用；旧用例可无）
```

``split`` 把数据集切成 ``gate``（放行门：基线必须通过、候选不得回归）与 ``test``（held-out：只统计上报）。
``dataset_revision = compute_revision(case_ids + split)``，同一批用例与切分得到同一指纹。
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from .base import ContractModel, NonEmptyStr
from .evolution.proposal import MatchMode, ProposalIdStr
from .revision import compute_revision

RSI_CASE_SCHEMA_VERSION = 1

CaseSplit = Literal["gate", "test"]
CASE_SPLITS: tuple[str, ...] = ("gate", "test")


class CaseSeed(ContractModel):
    """固化时的事实来源：三处 revision、证据包与录制截图。"""

    anchors_revision: str
    workflow_revision: str
    trace_bundle: str | None = None
    screenshots: list[str] = Field(default_factory=list)
    # M3-8：step_id → 用例目录内的相对路径（``frames/<step_id>.png``）。
    # 只有录制了截图的用例才能做 anchor 影子重放；旧用例没有这个字段，照常加载。
    frames: dict[str, str] = Field(default_factory=dict)


class CaseExpectation(ContractModel):
    """末步观测期望：判据与工作流里的 OCR 步一致。"""

    step_id: NonEmptyStr
    expected_text: str | list[str]
    match_mode: MatchMode = "contains"


class RsiCaseContract(ContractModel):
    """一条可重放的评测用例。"""

    schema_version: Literal[1] = RSI_CASE_SCHEMA_VERSION  # type: ignore[assignment]
    case_id: ProposalIdStr
    title: str = ""
    instrument_id: NonEmptyStr
    workflow_id: NonEmptyStr
    split: CaseSplit = "gate"
    seed: CaseSeed
    ocr_script: dict[str, str] = Field(default_factory=dict)
    expected: CaseExpectation
    scorecard_ref: NonEmptyStr = "station_v1"
    created_from: NonEmptyStr
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _created_at_tz_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @property
    def content_revision(self) -> str:
        """用例自身的内容指纹（不含固化时间）。"""

        return compute_revision(
            self.model_dump(mode="json", exclude={"created_at"}),
            domain="rsi_case",
        )
