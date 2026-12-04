"""run_trace.jsonl 的契约模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from .base import ContractModel, FlexibleContractModel, NonEmptyStr

RunMode = Literal["live", "shadow_replay", "shadow_dry_run"]
FailureClass = Literal[
    "ui_drift",
    "anchor_misplacement",
    "observation_misread",
    "timing",
    "instrument_fault",
    "permission_blocked",
    "parse_error",
    "unknown",
]
FailureConfidence = Literal["high", "medium", "low"]


class ActionPayload(FlexibleContractModel):
    """写入运行轨迹的动作命令。"""

    type: NonEmptyStr
    value: Any | None = None


class WaitStrategyPayload(FlexibleContractModel):
    """步骤执行后的等待策略。"""

    type: Literal["ocr_poll", "fixed_wait", "none"]
    wait_seconds: float | None = Field(default=None, ge=0)
    timeout_seconds: float | None = Field(default=None, ge=0)
    poll_interval_seconds: float | None = Field(default=None, ge=0)


class ErrorPayload(FlexibleContractModel):
    """步骤错误详情。"""

    type: str | None = None
    message: str | None = None
    detail: Any | None = None


class TraceRevisions(FlexibleContractModel):
    """一次运行所依赖的三处产物版本（内容哈希）。"""

    anchors: str | None = None
    workflow: str | None = None
    parser: str | None = None


class RunTraceRecord(ContractModel):
    """run_trace.jsonl 中的一条步骤级事实记录。"""

    @model_validator(mode="before")
    @classmethod
    def _drop_legacy_grant_id(cls, data: Any) -> Any:
        """v2.0.0 起移除 grant_id；读取旧 trace 时丢弃该字段以保持兼容。"""

        if isinstance(data, dict):
            data.pop("grant_id", None)
        return data

    timestamp: datetime
    session_id: NonEmptyStr
    workflow_id: NonEmptyStr
    step_id: NonEmptyStr
    view_id: str | None = None
    anchor_id: str | None = None
    action: ActionPayload
    wait_strategy: WaitStrategyPayload
    expected_text: str | list[str] | None = None
    actual_text: str | None = None
    match_mode: Literal["contains", "equals", "regex", "not_empty", "none"] = "none"
    confidence: float | None = Field(default=None, ge=0, le=1)
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    matched: bool | None = None
    attempts: int = Field(default=1, ge=0)
    elapsed_seconds: float = Field(default=0.0, ge=0)
    screenshot_path: str | None = None
    status: Literal["success", "timeout", "failed", "cancelled"]
    error: ErrorPayload | None = None
    provider_mode: str | None = None
    template_id: str | None = None
    template_version: str | None = None
    # ---- M0-1 站端扩展（全部可选，旧 trace 仍可加载） ----
    case_id: str | None = None
    experiment_id: str | None = None
    revisions: TraceRevisions | None = None
    failure_class: FailureClass | None = None
    # ---- M-UI 站端扩展：归因时的完整结论（可选，旧 trace 仍可加载） ----
    # 不在 UI 里用缺少上下文的 trace 重新推断，而是保留归因那一刻的置信度、理由与证据。
    failure_confidence: FailureConfidence | None = None
    failure_reason: str | None = None
    failure_evidence: dict[str, Any] | None = None
    evidence_bundle: str | None = None
    mode: RunMode | None = None

    @property
    def effective_mode(self) -> RunMode:
        """返回运行模式；旧 trace 未记录时按 live 处理。"""

        return self.mode or "live"
