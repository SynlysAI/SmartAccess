"""Unified MCP 的 14 个工具实现（与传输层无关）。

SmartAccess 是唯一的 MCP Server；这个模块是工具面的全部业务逻辑，
``mcp_server.py`` 只负责把它们注册到 FastMCP 并套上统一信封。

三条不可妥协的约束：

1. **工具面没有坐标级操作。** 能执行的最小单位是「已校验的工作流」；
   ``resolve_anchor`` 只返回候选框与观测结果，不具备点击能力。
2. **所有真实执行必须过三道关：** grant 验签 → revision 复核 → 运行锁。
   任一失败都不产生部分执行。
3. **失败走结构化错误码。** 工具抛 ``StationToolError``，传输层转成
   ``{ok: false, error: {code, message, details}}``，不抛给 MCP 的 isError。
"""

from __future__ import annotations

import base64
import json
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from smartaccess.data_intelligence.manifest import DataAssetError, run_artifact_asset_id
from smartaccess.data_intelligence.parser_registry import ParserError, parse_hint
from smartaccess.data_intelligence.raw_store import RawStoreError
from smartaccess.data_intelligence.service import DataIntelligenceService
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.runtime.application.ports import WindowInfo
from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi
from smartaccess.runtime.application.workflow_input_resolver import runtime_input_fields
from smartaccess.runtime.domain.run_session import RunContext, RunSessionStatus
from smartaccess.runtime.evolution import (
    EvidenceVerifier,
    ProposalConflict,
    ProposalIntake,
    ProposalStore,
    ProposalUnavailable,
    WorkspaceArtifactResolver,
)
from smartaccess.shared.contracts.anchors import AnchorsContract
from smartaccess.shared.contracts.capability import (
    CapabilityAction,
    InstrumentCapability,
)
from smartaccess.shared.contracts.evolution.proposal import ImprovementProposal
from smartaccess.shared.contracts.grant import ExecutionGrant
from smartaccess.shared.contracts.run_trace import RunMode
from smartaccess.shared.contracts.validation import validate_workflow_against_anchors
from smartaccess.shared.contracts.workflow import WorkflowContract
from smartaccess.station.capability import (
    CapabilityStore,
    action_for_step,
    check_parameters,
    validate_workflow_against_capability,
)
from smartaccess.station.evidence import export_session_bundle
from smartaccess.station.grant import verify_grant
from smartaccess.station.run_lock import InstrumentRunLock
from smartaccess.station.window_match import match_window

SCHEMA_VERSION = 1
SUPPORTED_MODES: tuple[str, ...] = ("live", "shadow_dry_run")
DEFAULT_TRACE_PAGE = 200
DEFAULT_ASSET_PAGE = 50
_ASSET_ID = re.compile(r"^asset_[A-Za-z0-9_-]{8,64}$")
_PARSER_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_PARSER_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
_TERMINAL_SESSION_STATUSES = frozenset(
    {
        RunSessionStatus.COMPLETED,
        RunSessionStatus.FAILED,
        RunSessionStatus.CANCELLED,
        RunSessionStatus.ARCHIVED,
    }
)


class StationToolError(Exception):
    """工具级结构化错误。"""

    def __init__(
        self,
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})


@dataclass(slots=True)
class PreparedRun:
    """``prepare_run`` 的产物：已校验、未执行。"""

    run_id: str
    instrument_id: str
    workflow: WorkflowContract
    runtime_inputs: dict[str, str]
    mode: RunMode
    grant: ExecutionGrant
    typed_parameters: dict[str, dict[str, Any]]
    anchors_revision: str
    workflow_revision: str
    capability_revision: str | None
    prepared_at: datetime
    expires_at: datetime
    experiment_id: str | None = None
    session_id: str | None = None
    precheck: dict[str, Any] = field(default_factory=dict)


class StationToolset:
    """Unified MCP 工具面。"""

    def __init__(
        self,
        *,
        facade: RuntimeFacade,
        workspace_dir: str | Path | None = None,
        grant_secret: str | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化工具面。

        Args:
            facade: 运行时门面（与桌面 UI 共用同一实例）。
            workspace_dir: 工作区目录；缺省取门面的工作区。
            grant_secret: grant 验签密钥；为空时所有执行都被拒绝。
            clock: 可注入的当前时间（测试用）。
        """

        self._facade = facade
        self._workspace = Path(workspace_dir) if workspace_dir else facade.workspace_dir()
        self._secret = grant_secret
        self._now = clock or (lambda: datetime.now(timezone.utc))
        shared = getattr(facade, "capabilities", None)
        self._capabilities = shared if shared is not None else CapabilityStore(self._workspace)
        self._capabilities.load_all()
        self._lock = InstrumentRunLock(session_status=self._session_status)
        self._prepared: dict[str, PreparedRun] = {}
        self._intake: ProposalIntake | None = None
        shared_data = getattr(facade, "data_intelligence", None)
        self._data: DataIntelligenceService = (
            shared_data if shared_data is not None else DataIntelligenceService(self._workspace)
        )

    # ------------------------------------------------------------------ helpers
    @property
    def workspace_dir(self) -> Path:
        """返回工具面使用的工作区目录。"""

        return self._workspace

    def reload_capabilities(self) -> None:
        """重新扫描工作区中的能力描述。"""

        self._capabilities.load_all()

    def _session_status(self, session_id: str) -> str | None:
        session = self._facade.get_session(session_id)
        return str(session.status.value) if session is not None else None

    def _instrument(self, instrument_id: str | None) -> AnchorsContract:
        profile = self._facade.get_instrument(instrument_id)
        if profile is None:
            raise StationToolError(
                "NOT_FOUND",
                f"instrument '{instrument_id}' is not configured in this station",
                {"instrument_id": instrument_id},
            )
        return profile

    def _capability(self, instrument_id: str) -> InstrumentCapability | None:
        return self._capabilities.get(instrument_id)

    def _find_window(self, profile: AnchorsContract) -> WindowInfo | None:
        return match_window(profile, self._facade.discover_windows())

    def _capture(self, window: WindowInfo) -> bytes | None:
        """截取窗口；无句柄（stub 提供者）时退回提供者的通用截图。"""

        if window.hwnd is not None:
            return self._facade.capture_window(window.hwnd)
        return self._facade.providers()["automation"].screenshot("mcp_capture_screen")

    def _active_session(self, instrument_id: str) -> dict[str, Any] | None:
        for session in reversed(self._facade.list_sessions()):
            if session.device_id != instrument_id:
                continue
            if session.status in _TERMINAL_SESSION_STATUSES:
                continue
            return {
                "session_id": session.session_id,
                "workflow_id": session.workflow_id,
                "status": str(session.status.value),
                "mode": session.context.mode,
                "trigger_source": session.trigger_source,
            }
        return None

    def _busy_reason(self, instrument_id: str) -> dict[str, Any] | None:
        holder = self._lock.holder(instrument_id)
        if holder is not None:
            return {"kind": "mcp_run", "run_id": holder.run_id, "session_id": holder.session_id}
        active = self._active_session(instrument_id)
        if active is not None:
            return {"kind": "session", **active}
        return None

    def _parse_workflow(self, payload: Mapping[str, Any] | None) -> WorkflowContract:
        if not isinstance(payload, Mapping):
            raise StationToolError(
                "INVALID_ARGUMENT", "workflow must be an object (workflow.yaml as JSON)"
            )
        try:
            return WorkflowContract.model_validate(dict(payload))
        except ValidationError as exc:
            raise StationToolError(
                "INVALID_ARGUMENT",
                "workflow failed contract validation",
                {"errors": exc.errors(include_url=False)},
            ) from exc

    @staticmethod
    def _revision_of(capability: InstrumentCapability | None) -> str | None:
        return capability.revision if capability is not None else None

    # --------------------------------------------------------------- instrument
    def list_instruments(self) -> dict[str, Any]:
        """列出接入设备及其能力描述状态。"""

        instruments = []
        windows = self._facade.discover_windows()
        for profile in self._facade.list_instruments():
            capability = self._capability(profile.profile_id)
            window = match_window(profile, windows)
            instruments.append(
                {
                    "instrument_id": profile.profile_id,
                    "display_name": capability.display_name if capability else None,
                    "window_title": profile.window_signature.title_contains,
                    "window_present": window is not None,
                    "anchors_revision": profile.content_revision,
                    "capability_revision": self._revision_of(capability),
                    "capability_lifecycle": capability.lifecycle if capability else None,
                    "action_count": len(capability.actions) if capability else 0,
                    "data_product_count": len(capability.data_products) if capability else 0,
                    "busy": self._busy_reason(profile.profile_id) is not None,
                }
            )
        return {"schema_version": SCHEMA_VERSION, "instruments": instruments}

    def get_instrument_capabilities(self, instrument_id: str) -> dict[str, Any]:
        """返回某台设备的能力描述与 revision。"""

        self._instrument(instrument_id)
        capability = self._capability(instrument_id)
        if capability is None:
            raise StationToolError(
                "NOT_FOUND",
                f"instrument '{instrument_id}' has no instrument_capability.yaml yet",
                {"instrument_id": instrument_id},
            )
        return {
            "schema_version": SCHEMA_VERSION,
            "instrument_id": instrument_id,
            "revision": capability.revision,
            "capability": capability.model_dump(mode="json", exclude_none=True),
        }

    def get_instrument_state(self, instrument_id: str) -> dict[str, Any]:
        """返回窗口、版本与占用状态。"""

        profile = self._instrument(instrument_id)
        window = self._find_window(profile)
        capability = self._capability(instrument_id)
        return {
            "schema_version": SCHEMA_VERSION,
            "instrument_id": instrument_id,
            "window": (
                {
                    "present": True,
                    "title": window.title,
                    "width": window.width,
                    "height": window.height,
                    "hwnd": window.hwnd,
                }
                if window is not None
                else {"present": False, "title": profile.window_signature.title_contains}
            ),
            "anchors_revision": profile.content_revision,
            "capability_revision": self._revision_of(capability),
            "active_session": self._active_session(instrument_id),
            "busy_reason": self._busy_reason(instrument_id),
        }

    def capture_screen(self, instrument_id: str, region: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """截取仪器窗口；可按归一化区域裁剪。"""

        profile = self._instrument(instrument_id)
        window = self._find_window(profile)
        if window is None:
            raise StationToolError(
                "PRECONDITION_FAILED",
                f"instrument window '{profile.window_signature.title_contains}' is not open",
                {"instrument_id": instrument_id},
            )
        data = self._capture(window)
        if not data:
            raise StationToolError(
                "UNAVAILABLE", "window capture returned no image", {"hwnd": getattr(window, "hwnd", None)}
            )
        width, height = _png_size(data) or (window.width, window.height)
        applied = False
        if region:
            data, width, height, applied = _crop_png(data, width, height, region)
        return {
            "schema_version": SCHEMA_VERSION,
            "instrument_id": instrument_id,
            "png_base64": base64.b64encode(data).decode("ascii"),
            "width": width,
            "height": height,
            "region": dict(region) if region else None,
            "region_applied": applied,
            "captured_at": self._now().isoformat(),
        }

    def resolve_anchor(self, instrument_id: str, anchor_id: str) -> dict[str, Any]:
        """返回锚点候选框、置信度与当前观测；不具备任何点击能力。"""

        profile = self._instrument(instrument_id)
        anchor = profile.anchor_map().get(anchor_id)
        if anchor is None:
            raise StationToolError(
                "NOT_FOUND",
                f"anchor '{anchor_id}' is not defined for instrument '{instrument_id}'",
                {"instrument_id": instrument_id, "anchor_id": anchor_id},
            )
        window = self._find_window(profile)
        current_size = (
            (window.width, window.height) if window is not None else (None, None)
        )
        candidates = []
        for view in profile.views:
            view_anchor = next((item for item in view.anchors if item.id == anchor_id), None)
            if view_anchor is None:
                continue
            roi = resolve_anchor_roi(
                view_anchor,
                view.window_signature,
                current_width=current_size[0],
                current_height=current_size[1],
                purpose="action",
            )
            observe = resolve_anchor_roi(
                view_anchor,
                view.window_signature,
                current_width=current_size[0],
                current_height=current_size[1],
                purpose="observe",
            )
            grounding = view_anchor.grounding
            validation = view_anchor.validation
            candidates.append(
                {
                    "view_id": view.view_id,
                    "method": grounding.method if grounding else "ocr_normalized",
                    "confidence": grounding.confidence if grounding else None,
                    "risk_class": view_anchor.risk_class,
                    "region": _region_payload(view_anchor.action_region),
                    "pixel_at_current_size": (
                        roi.model_dump(mode="json") if roi is not None else None
                    ),
                    "observe_region": (
                        _region_payload(getattr(view_anchor, "observe_region"))
                        if getattr(view_anchor, "observe_region", None)
                        else None
                    ),
                    "observe_pixel_at_current_size": (
                        observe.model_dump(mode="json") if observe is not None else None
                    ),
                    "validation": (
                        validation.model_dump(mode="json") if validation else None
                    ),
                    "reason": (
                        f"calibrated {grounding.method if grounding else 'ocr_normalized'} "
                        f"anchor in view '{view.view_id}'"
                    ),
                }
            )
        observed = None
        if window is not None:
            capture = self._capture(window)
            if capture:
                observe_roi = resolve_anchor_roi(
                    anchor,
                    profile.window_signature,
                    current_width=window.width,
                    current_height=window.height,
                    purpose="observe",
                )
                vision = self._facade.providers().get("vision")
                reading = vision.read_roi_text(screenshot=capture, anchor=anchor, roi=observe_roi)
                observed = {
                    "text": reading.text,
                    "confidence": reading.confidence,
                    "roi": observe_roi.model_dump(mode="json") if observe_roi else None,
                }
        return {
            "schema_version": SCHEMA_VERSION,
            "instrument_id": instrument_id,
            "anchor_id": anchor_id,
            "window": (
                {"width": window.width, "height": window.height}
                if window is not None
                else None
            ),
            "candidates": candidates,
            "observed": observed,
            "anchors_revision": profile.content_revision,
        }

    # ---------------------------------------------------------------- workflow
    def validate_workflow(self, workflow: Mapping[str, Any], instrument_id: str) -> dict[str, Any]:
        """静态校验工作流：契约、锚点引用、能力暴露、参数范围。"""

        profile = self._instrument(instrument_id)
        contract = self._parse_workflow(workflow)
        issues = list(validate_workflow_against_anchors(contract, profile))
        capability = self._capability(instrument_id)
        if capability is not None:
            issues.extend(validate_workflow_against_capability(contract, capability, profile))
        else:
            issues.append(
                f"instrument '{instrument_id}' has no instrument_capability.yaml; "
                "capability checks were skipped"
            )
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": not issues,
            "issues": issues,
            "warnings": _lifecycle_warnings(capability),
            "instrument_id": instrument_id,
            "workflow_id": contract.metadata.workflow_id,
            "step_count": len(contract.steps),
            "workflow_revision": contract.content_revision,
            "anchors_revision": profile.content_revision,
            "capability_revision": self._revision_of(capability),
            "capability_lifecycle": capability.lifecycle if capability else None,
            "runtime_inputs": [f.step_id for f in runtime_input_fields(contract)],
        }

    def prepare_run(
        self,
        grant: Mapping[str, Any],
        workflow: Mapping[str, Any],
        parameters: Mapping[str, Any] | None = None,
        mode: str = "live",
    ) -> dict[str, Any]:
        """校验授权与工作流，生成待执行的 run；不触碰仪器。"""

        if mode not in SUPPORTED_MODES:
            raise StationToolError(
                "INVALID_ARGUMENT",
                f"mode '{mode}' is not supported; use one of {list(SUPPORTED_MODES)}",
                {"supported_modes": list(SUPPORTED_MODES)},
            )
        try:
            grant_model = ExecutionGrant.model_validate(dict(grant or {}))
        except ValidationError as exc:
            raise StationToolError(
                "INVALID_ARGUMENT",
                "grant failed contract validation",
                {"errors": exc.errors(include_url=False)},
            ) from exc
        instrument_id = grant_model.instrument_id
        profile = self._instrument(instrument_id)
        contract = self._parse_workflow(workflow)

        issues = list(validate_workflow_against_anchors(contract, profile))
        capability = self._capability(instrument_id)
        if capability is None:
            issues.append(
                f"instrument '{instrument_id}' has no instrument_capability.yaml; "
                "prepare_run refuses to execute an undescribed instrument"
            )
        else:
            issues.extend(validate_workflow_against_capability(contract, capability, profile))
            if capability.lifecycle != "active":
                raise StationToolError(
                    "PRECONDITION_FAILED",
                    f"instrument capability is '{capability.lifecycle}', not 'active'; "
                    "drafts from the capability interview must be reviewed and activated "
                    "before execution",
                    {
                        "instrument_id": instrument_id,
                        "capability_lifecycle": capability.lifecycle,
                        "capability_revision": self._revision_of(capability),
                    },
                )
        runtime_inputs, typed, parameter_issues = self._bind_parameters(
            contract, capability, parameters if capability is not None else {}
        )
        issues.extend(parameter_issues)
        if issues:
            raise StationToolError(
                "INVALID_ARGUMENT", "workflow is not executable", {"issues": issues}
            )

        if self._secret is None:
            raise StationToolError(
                "PERMISSION_DENIED",
                "grant verification is unavailable: SMARTACCESS_GRANT_SECRET is not configured",
                {"step": "signature"},
            )
        decision = verify_grant(
            grant_model,
            secret=self._secret,
            now=self._now(),
            instrument_id=instrument_id,
            workflow_revision=contract.content_revision,
            parameters=typed,
        )
        if not decision.ok:
            raise StationToolError(
                "PERMISSION_DENIED", decision.message, {"step": decision.step, **decision.details}
            )

        busy = self._busy_reason(instrument_id)
        if busy is not None:
            raise StationToolError(
                "CONFLICT", f"instrument '{instrument_id}' is busy", busy
            )

        precheck = self._precheck(contract, profile)
        if not precheck["window"]["present"] or precheck["anchors"]["unresolvable"]:
            raise StationToolError(
                "PRECONDITION_FAILED",
                "instrument is not ready for this workflow",
                {"precheck": precheck},
            )

        run_id = f"run_{uuid.uuid4().hex[:12]}"
        expires_at = grant_model.expires_at
        prepared = PreparedRun(
            run_id=run_id,
            instrument_id=instrument_id,
            workflow=contract,
            runtime_inputs=runtime_inputs,
            mode=mode,  # type: ignore[arg-type]
            grant=grant_model,
            typed_parameters=typed,
            anchors_revision=profile.content_revision,
            workflow_revision=contract.content_revision,
            capability_revision=self._revision_of(capability),
            prepared_at=self._now(),
            expires_at=expires_at,
            experiment_id=contract.metadata.experiment_id,
            precheck=precheck,
        )
        self._prepared[run_id] = prepared
        self._expire_prepared()
        return {
            "schema_version": SCHEMA_VERSION,
            "run_id": run_id,
            "instrument_id": instrument_id,
            "workflow_id": contract.metadata.workflow_id,
            "mode": mode,
            "grant_id": grant_model.grant_id,
            "subject": grant_model.subject,
            "approver": grant_model.approver,
            "experiment_id": prepared.experiment_id,
            "workflow_revision": prepared.workflow_revision,
            "anchors_revision": prepared.anchors_revision,
            "capability_revision": prepared.capability_revision,
            "parameters": typed,
            "precheck": precheck,
            "prepared_at": prepared.prepared_at.isoformat(),
            "expires_at": expires_at.isoformat(),
        }

    def execute_approved_workflow(self, run_id: str) -> dict[str, Any]:
        """执行一个已准备好的 run；唯一会产生真实输入的工具。"""

        prepared = self._prepared.get(run_id)
        if prepared is None:
            raise StationToolError(
                "NOT_FOUND", f"run '{run_id}' was not prepared or has expired", {"run_id": run_id}
            )
        if prepared.session_id is not None:
            raise StationToolError(
                "CONFLICT",
                f"run '{run_id}' was already executed",
                {"run_id": run_id, "session_id": prepared.session_id},
            )
        now = self._now()
        if now > prepared.expires_at:
            del self._prepared[run_id]
            raise StationToolError(
                "PERMISSION_DENIED",
                "grant expired before execution",
                {"step": "validity", "expires_at": prepared.expires_at.isoformat()},
            )
        profile = self._instrument(prepared.instrument_id)
        if profile.content_revision != prepared.anchors_revision:
            raise StationToolError(
                "PRECONDITION_FAILED",
                "anchors changed since prepare_run; prepare again",
                {
                    "prepared_anchors_revision": prepared.anchors_revision,
                    "anchors_revision": profile.content_revision,
                },
            )
        capability = self._capability(prepared.instrument_id)
        if self._revision_of(capability) != prepared.capability_revision:
            raise StationToolError(
                "PRECONDITION_FAILED",
                "instrument capability changed since prepare_run; prepare again",
                {"capability_revision": self._revision_of(capability)},
            )
        if capability is not None and capability.lifecycle != "active":
            raise StationToolError(
                "PRECONDITION_FAILED",
                f"instrument capability became '{capability.lifecycle}' since prepare_run",
                {"capability_lifecycle": capability.lifecycle},
            )
        if self._secret is None:
            raise StationToolError(
                "PERMISSION_DENIED", "grant verification is unavailable", {"step": "signature"}
            )
        decision = verify_grant(
            prepared.grant,
            secret=self._secret,
            now=now,
            instrument_id=prepared.instrument_id,
            workflow_revision=prepared.workflow_revision,
            parameters=prepared.typed_parameters,
        )
        if not decision.ok:
            raise StationToolError(
                "PERMISSION_DENIED", decision.message, {"step": decision.step, **decision.details}
            )
        busy = self._busy_reason(prepared.instrument_id)
        if busy is not None:
            raise StationToolError(
                "CONFLICT",
                f"instrument '{prepared.instrument_id}' is busy",
                busy,
            )
        holder = self._lock.acquire(
            prepared.instrument_id, run_id=run_id, mode=prepared.mode
        )
        if holder is None:
            raise StationToolError(
                "CONFLICT", f"instrument '{prepared.instrument_id}' is busy", {"run_id": run_id}
            )
        session = self._facade.start_run(
            workflow=prepared.workflow,
            background=True,
            runtime_inputs=prepared.runtime_inputs,
            trigger_source="mcp",
            context=RunContext(
                mode=prepared.mode,
                experiment_id=prepared.experiment_id,
                grant_id=prepared.grant.grant_id,
            ),
        )
        prepared.session_id = session.session_id
        self._lock.bind_session(run_id, session.session_id)
        return {
            "schema_version": SCHEMA_VERSION,
            "run_id": run_id,
            "session_id": session.session_id,
            "instrument_id": prepared.instrument_id,
            "workflow_id": prepared.workflow.metadata.workflow_id,
            "mode": prepared.mode,
            "grant_id": prepared.grant.grant_id,
            "status": str(session.status.value),
        }

    def cancel_run(self, run_id: str) -> dict[str, Any]:
        """请求取消一个由 MCP 发起的运行。"""

        prepared = self._prepared.get(run_id)
        if prepared is None:
            raise StationToolError("NOT_FOUND", f"run '{run_id}' is unknown", {"run_id": run_id})
        if prepared.session_id is None:
            del self._prepared[run_id]
            return {
                "schema_version": SCHEMA_VERSION,
                "run_id": run_id,
                "session_id": None,
                "cancel_requested": True,
                "note": "run was prepared but never executed; preparation discarded",
            }
        requested = self._facade.request_run_stop(
            prepared.session_id, reason="cancelled by agent via MCP"
        )
        return {
            "schema_version": SCHEMA_VERSION,
            "run_id": run_id,
            "session_id": prepared.session_id,
            "cancel_requested": requested,
        }

    def _precheck(self, workflow: WorkflowContract, profile: AnchorsContract) -> dict[str, Any]:
        """窗口是否存在、每个动作锚点在当前窗口尺寸下是否可解析。"""

        window = self._find_window(profile)
        width = window.width if window is not None else None
        height = window.height if window is not None else None
        unresolvable: list[str] = []
        total = 0
        for step in workflow.steps:
            if step.action in ("wait", "ocr") or not step.anchor_id:
                continue
            anchor = profile.anchor_for_view(step.view_id, step.anchor_id)
            total += 1
            roi = resolve_anchor_roi(
                anchor,
                profile.window_signature,
                current_width=width,
                current_height=height,
                purpose="action",
            )
            if roi is None or roi.width <= 0 or roi.height <= 0:
                unresolvable.append(step.id)
        return {
            "window": {
                "present": window is not None,
                "title": window.title if window is not None else None,
                "width": width,
                "height": height,
            },
            "anchors": {
                "checked": total,
                "resolvable": total - len(unresolvable),
                "unresolvable": unresolvable,
            },
        }

    def _bind_parameters(
        self,
        workflow: WorkflowContract,
        capability: InstrumentCapability | None,
        parameters: Mapping[str, Any] | None,
    ) -> tuple[dict[str, str], dict[str, dict[str, Any]], list[str]]:
        """把调用方给的参数绑定到步骤，产出运行时输入与类型化参数。

        ``parameters`` 以步骤 ID 为键：标量表示该动作唯一的参数，
        字典则按参数名给定。字面量步骤值同样参与能力与授权的范围检查。
        """

        issues: list[str] = []
        provided = dict(parameters or {})
        runtime_inputs: dict[str, str] = {}
        typed: dict[str, dict[str, Any]] = {}
        input_steps = {f.step_id for f in runtime_input_fields(workflow)}

        for step in workflow.steps:
            if step.action in ("wait", "ocr"):
                continue
            action = action_for_step(capability, step) if capability is not None else None
            values: dict[str, Any] = {}
            if step.id in provided:
                raw = provided[step.id]
                if isinstance(raw, Mapping):
                    values = dict(raw)
                elif action is not None and len(action.parameters) == 1:
                    values = {action.parameters[0].name: raw}
                elif raw is None:
                    values = {}
                else:
                    issues.append(
                        f"step {step.id}: parameters must be an object keyed by parameter name"
                    )
            elif (
                action is not None
                and len(action.parameters) == 1
                and step.action == "type"
                and isinstance(step.value, (str, int, float))
                and not (isinstance(step.value, str) and "{" in step.value)
            ):
                values = {action.parameters[0].name: step.value}

            if action is not None and action.parameters:
                if values:
                    issues.extend(check_parameters(action, values))
                    typed[step.id] = _typed_values(action, values)
                elif step.id in input_steps:
                    issues.append(
                        f"step {step.id}: requires a runtime input for parameter "
                        f"'{action.parameters[0].name}'"
                    )

            if step.id in input_steps:
                if step.id not in provided:
                    issues.append(f"step {step.id}: runtime input is missing in parameters")
                else:
                    runtime_inputs[step.id] = _render_input(provided[step.id])

        return runtime_inputs, typed, issues

    def _expire_prepared(self) -> None:
        """丢弃已过期且从未执行的 run。"""

        now = self._now()
        for run_id, prepared in list(self._prepared.items()):
            if prepared.session_id is None and now > prepared.expires_at:
                del self._prepared[run_id]

    # -------------------------------------------------------------------- data
    def _iter_run_assets(self, instrument_id: str | None) -> list[dict[str, Any]]:
        """扫描运行目录里的产物文件，按修改时间倒序返回条目（asset_id 确定性）。"""

        runs_dir = self._workspace / "runs"
        entries: list[tuple[float, dict[str, Any]]] = []
        for run_dir in sorted(runs_dir.glob("*")) if runs_dir.exists() else []:
            if not run_dir.is_dir():
                continue
            owner = self._session_instrument(run_dir.name)
            if instrument_id is not None and owner != instrument_id:
                continue
            for path in sorted(run_dir.rglob("*")):
                if not path.is_file() or path.name == "run_trace.jsonl":
                    continue
                relative = path.relative_to(run_dir).as_posix()
                stat = path.stat()
                entries.append(
                    (
                        stat.st_mtime,
                        {
                            "asset_id": run_artifact_asset_id(run_dir.name, relative),
                            "session_id": run_dir.name,
                            "instrument_id": owner,
                            "kind": _asset_kind(relative),
                            "path": str(path),
                            "relative_path": relative,
                            "bytes": stat.st_size,
                            "modified_at": datetime.fromtimestamp(
                                stat.st_mtime, tz=timezone.utc
                            ).isoformat(),
                        },
                    )
                )
        entries.sort(key=lambda item: (-item[0], item[1]["asset_id"]))
        return [entry for _, entry in entries]

    @staticmethod
    def _manifest_view(manifest: Any, entry: dict[str, Any]) -> dict[str, Any]:
        """把 manifest 事实合并到资产条目上。"""

        entry.update(
            {
                "ingested": True,
                "sha256": manifest.raw.sha256,
                "bytes": manifest.raw.bytes,
                "original_name": manifest.raw.original_name,
                "acquired_at": manifest.raw.acquired_at.isoformat(),
                "sample_id": manifest.sample_id,
                "experiment_id": manifest.experiment_id,
                "data_product": manifest.data_product,
                "format": manifest.format,
                "qc": manifest.worst_qc(),
                "derived": [
                    {
                        "parser": item.parser,
                        "config_hash": item.config_hash,
                        "output_hash": item.output_hash,
                        "qc": item.qc.status,
                    }
                    for item in manifest.derived
                ],
            }
        )
        return entry

    def list_data_assets(
        self,
        instrument_id: str | None = None,
        limit: int = DEFAULT_ASSET_PAGE,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """列出数据资产：运行目录里的产物（可能尚未入库）+ 已入库的外部文件。

        每个条目都带稳定的 ``asset_id``；已入库的条目附带 manifest 事实
        （sha256、样品、QC 结论、已解析的 parser 版本），未入库的 ``ingested=false``。
        """

        if instrument_id is not None:
            self._instrument(instrument_id)
        if limit < 1 or limit > 500:
            raise StationToolError(
                "INVALID_ARGUMENT", "limit must be between 1 and 500", {"limit": limit}
            )
        offset = _decode_cursor(cursor)
        manifests = {item.asset_id: item for item in self._data.list_manifests(instrument_id)}
        entries: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in self._iter_run_assets(instrument_id):
            manifest = manifests.get(entry["asset_id"])
            if manifest is not None:
                self._manifest_view(manifest, entry)
                seen.add(entry["asset_id"])
            else:
                entry["ingested"] = False
            entries.append(entry)
        for asset_id, manifest in manifests.items():
            if asset_id in seen:
                continue
            entries.append(
                self._manifest_view(
                    manifest,
                    {
                        "asset_id": asset_id,
                        "session_id": manifest.run_session_id,
                        "instrument_id": manifest.instrument_id,
                        "kind": "file",
                        "path": manifest.source.path if manifest.source else None,
                        "relative_path": manifest.source.relative_path if manifest.source else None,
                        "modified_at": manifest.ingested_at.isoformat(),
                    },
                )
            )
        page = entries[offset : offset + limit]
        next_offset = offset + len(page)
        return {
            "schema_version": SCHEMA_VERSION,
            "assets": page,
            "total": len(entries),
            "next_cursor": (
                _encode_cursor(next_offset) if next_offset < len(entries) else None
            ),
        }

    def _locate_run_asset(self, asset_id: str) -> dict[str, Any] | None:
        """按确定性 asset_id 反查运行目录里的产物文件。"""

        for entry in self._iter_run_assets(None):
            if entry["asset_id"] == asset_id:
                return entry
        return None

    def _parser_hint(
        self, manifest: Any, parser_id: str | None, version: str | None
    ) -> tuple[str | None, str | None]:
        """确定用哪个 parser：显式参数 → 能力描述里的 data_products → 按扩展名。"""

        if parser_id is not None or version is not None:
            if parser_id is None or not _PARSER_ID.match(parser_id):
                raise StationToolError(
                    "INVALID_ARGUMENT",
                    "parser_id must be a lowercase format key like 'spectrum.csv'",
                    {"parser_id": parser_id},
                )
            if version is not None and not _PARSER_VERSION.match(version):
                raise StationToolError(
                    "INVALID_ARGUMENT",
                    "version must be semver like '1.0.0'",
                    {"version": version},
                )
            return parser_id, version
        capability = self._capabilities.get(manifest.instrument_id)
        if capability is not None:
            for product in capability.data_products:
                if not product.parser:
                    continue
                matches = manifest.data_product is not None and product.id == manifest.data_product
                by_format = product.format.lower() == manifest.format
                if matches or by_format:
                    try:
                        return parse_hint(product.parser)
                    except ParserError as exc:
                        raise StationToolError(
                            "INTERNAL",
                            "capability declares an invalid parser reference",
                            {"instrument_id": manifest.instrument_id, "data_product": product.id, **exc.details},
                        ) from exc
        return None, None

    def parse_data_asset(
        self,
        asset_id: str,
        parser_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, Any]:
        """用版本化 parser 解析一个数据资产，返回输出、QC 与来源。

        运行目录里尚未入库的产物会先自动入库（仪器取自所属会话）；
        原始对象摘要不符、parser 不匹配、文件本身不符合 parser 预期都走结构化错误。
        """

        if not isinstance(asset_id, str) or not _ASSET_ID.match(asset_id):
            raise StationToolError(
                "INVALID_ARGUMENT", "asset_id is required and must look like asset_…", {"asset_id": asset_id}
            )
        try:
            manifest = self._data.get_manifest(asset_id)
            if manifest is None:
                located = self._locate_run_asset(asset_id)
                if located is None:
                    raise StationToolError(
                        "NOT_FOUND",
                        f"no data asset {asset_id!r} on this station",
                        {"asset_id": asset_id},
                    )
                if not located["instrument_id"]:
                    raise StationToolError(
                        "PRECONDITION_FAILED",
                        "cannot determine the instrument that produced this file; "
                        "ingest it explicitly with an instrument_id",
                        {"asset_id": asset_id, "path": located["path"]},
                    )
                session = self._facade.get_session(str(located["session_id"]))
                workflow = (
                    self._facade.get_workflow(session.workflow_id)
                    if session is not None
                    else None
                )
                ingested = self._data.ingest_file(
                    Path(located["path"]),
                    instrument_id=str(located["instrument_id"]),
                    run_session_id=str(located["session_id"]),
                    relative_path=str(located["relative_path"]),
                    experiment_id=session.context.experiment_id if session is not None else None,
                    workflow_id=workflow.workflow_id if workflow is not None else None,
                )
                manifest = ingested.manifest
            hint_id, hint_version = self._parser_hint(manifest, parser_id, version)
            try:
                result = self._data.parse(
                    asset_id, parser_id=hint_id, version=hint_version
                )
            except ParserError as exc:
                if exc.code == "no_parser_for_format":
                    raise StationToolError(
                        "UNAVAILABLE",
                        f"no parser registered for format {manifest.format!r}",
                        {"reason": "no_parser_for_format", "format": manifest.format, **exc.details},
                    ) from exc
                if exc.code in {"unknown_parser", "invalid_parser_hint", "ambiguous_parser"}:
                    raise StationToolError("INVALID_ARGUMENT", str(exc), dict(exc.details)) from exc
                raise StationToolError("INTERNAL", str(exc), dict(exc.details)) from exc
        except DataAssetError as exc:
            if exc.code == "asset_not_found":
                raise StationToolError("NOT_FOUND", str(exc), dict(exc.details)) from exc
            raise StationToolError("PRECONDITION_FAILED", str(exc), dict(exc.details)) from exc
        except RawStoreError as exc:
            raise StationToolError("PRECONDITION_FAILED", str(exc), dict(exc.details)) from exc

        if not result.ok:
            error = result.error or {}
            raise StationToolError(
                "PRECONDITION_FAILED",
                f"parser {result.parser} could not parse this asset: {error.get('message', '')}",
                {"reason": error.get("code"), "parser": result.parser, **(error.get("details") or {})},
            )
        assert result.qc is not None
        return {
            "schema_version": SCHEMA_VERSION,
            "asset_id": asset_id,
            "instrument_id": manifest.instrument_id,
            "sample_id": manifest.sample_id,
            "experiment_id": manifest.experiment_id,
            "run_session_id": manifest.run_session_id,
            "raw": {
                "sha256": manifest.raw.sha256,
                "bytes": manifest.raw.bytes,
                "original_name": manifest.raw.original_name,
                "acquired_at": manifest.raw.acquired_at.isoformat(),
            },
            "parser": {
                "id": result.parser_id,
                "version": result.version,
                "key": result.parser,
                "config_hash": result.config_hash,
            },
            "schema_ref": result.schema_ref,
            "output_hash": result.output_hash,
            "qc": result.qc.to_dict(),
            "output": result.output,
            "provenance": {
                "raw_path": manifest.raw.path,
                "source_path": manifest.source.path if manifest.source else None,
                "output_path": str(result.output_path) if result.output_path else None,
                "cached": not result.created,
            },
        }

    def _session_instrument(self, session_id: str) -> str | None:
        """返回某会话所属的仪器 ID。"""

        session = self._facade.get_session(session_id)
        if session is not None:
            return session.device_id
        for line in self._facade.providers()["artifacts"].read_jsonl(
            session_id, "run_trace.jsonl"
        )[:1]:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            workflow = self._facade.get_workflow(str(record.get("workflow_id") or ""))
            if workflow is not None:
                return workflow.metadata.anchor_profile
        return None

    # ---------------------------------------------------------------- evidence
    def get_run_trace(
        self,
        session_id: str,
        after_seq: int | None = None,
        limit: int = DEFAULT_TRACE_PAGE,
    ) -> dict[str, Any]:
        """按游标读取运行轨迹；支持断连后补齐。"""

        if after_seq is not None and after_seq < 0:
            raise StationToolError(
                "INVALID_ARGUMENT", "after_seq must be >= 0", {"after_seq": after_seq}
            )
        if limit < 1 or limit > 1000:
            raise StationToolError(
                "INVALID_ARGUMENT", "limit must be between 1 and 1000", {"limit": limit}
            )
        records = self._facade.read_trace_records(session_id)
        session = self._facade.get_session(session_id)
        if not records and session is None:
            raise StationToolError(
                "NOT_FOUND", f"session '{session_id}' has no trace", {"session_id": session_id}
            )
        start = after_seq or 0
        page = records[start : start + limit]
        next_seq = start + len(page)
        return {
            "schema_version": SCHEMA_VERSION,
            "session_id": session_id,
            "session": (
                {
                    "status": str(session.status.value),
                    "workflow_id": session.workflow_id,
                    "instrument_id": session.device_id,
                    "mode": session.context.mode,
                }
                if session is not None
                else None
            ),
            "records": [
                {"seq": start + index, **record.model_dump(mode="json", exclude_none=True)}
                for index, record in enumerate(page)
            ],
            "next_after_seq": next_seq,
            "has_more": next_seq < len(records),
            "total": len(records),
        }

    def get_evidence_bundle(self, session_id: str) -> dict[str, Any]:
        """把一次运行打成内容寻址的证据包。"""

        records = self._facade.read_trace_records(session_id)
        session = self._facade.get_session(session_id)
        try:
            bundle = export_session_bundle(
                self._workspace,
                session_id,
                records,
                mode=session.context.mode if session is not None else None,
            )
        except ValueError as exc:
            raise StationToolError(
                "NOT_FOUND",
                str(exc),
                {"session_id": session_id},
            ) from exc
        return {
            "schema_version": SCHEMA_VERSION,
            "session_id": session_id,
            "bundle_hash": bundle.bundle_hash,
            "path": str(bundle.path),
            "file_count": bundle.file_count,
            "total_bytes": bundle.total_bytes,
            "manifest": bundle.manifest,
        }

    def submit_proposal(self, proposal: Mapping[str, Any]) -> dict[str, Any]:
        """校验 AI Agent（RSI Intelligence 侧，如 ScienceDiscovery）提交的 Improvement Proposal 并落盘；不改变任何产物。

        形状 / 枚举错误 → ``INVALID_ARGUMENT``（不落盘）；语义拒绝是 ``ok: true`` 的业务结果
        （``status: rejected`` + ``issues[]``）；同 id 不同内容 → ``CONFLICT``；存储不可写 → ``UNAVAILABLE``。
        """

        if not isinstance(proposal, Mapping):
            raise StationToolError("INVALID_ARGUMENT", "proposal must be an object")
        try:
            parsed = ImprovementProposal.model_validate(dict(proposal))
        except ValidationError as exc:
            raise StationToolError(
                "INVALID_ARGUMENT",
                "proposal does not satisfy the improvement_proposal contract",
                {"errors": exc.errors(include_url=False)},
            ) from exc
        try:
            result = self._facade.evolution.submit(parsed)
        except ProposalConflict as exc:
            raise StationToolError(
                "CONFLICT",
                f"proposal '{parsed.proposal_id}' already exists with different content",
                {
                    "proposal_id": parsed.proposal_id,
                    "existing_target_revision": exc.existing_target_revision,
                },
            ) from exc
        except ProposalUnavailable as exc:
            raise StationToolError(
                "UNAVAILABLE",
                f"proposal store is not writable: {exc}",
                {"proposal_id": parsed.proposal_id},
            ) from exc
        return result.to_response()

    def get_evaluation_result(self, proposal_id: str) -> dict[str, Any]:
        """读取一条提案的 Edge Evaluation 结果与生命周期状态（只读）。

        评测按 ``evaluation.json`` 原样返回（契约 ``EvaluationResult`` + 配对统计 + 逐 case 事实）；
        尚未评测时 ``evaluation`` 为 ``null``，``evaluation_status`` 为 ``pending`` / ``running`` / ``not_found``。
        """

        from smartaccess.runtime.evolution import ProposalNotFound

        if not isinstance(proposal_id, str) or not proposal_id.strip():
            raise StationToolError("INVALID_ARGUMENT", "proposal_id must be a non-empty string")
        try:
            return self._facade.evolution.evaluation_summary(proposal_id)
        except ProposalNotFound as exc:
            raise StationToolError(
                "NOT_FOUND", str(exc), {"proposal_id": proposal_id}
            ) from exc

    def _proposal_intake(self) -> ProposalIntake:
        """惰性构造 Proposal intake（兼容旧调用；新代码走 ``facade.evolution``）。"""

        if self._intake is None:
            self._intake = ProposalIntake(
                store=ProposalStore(self._workspace),
                resolver=WorkspaceArtifactResolver(
                    self._facade,
                    capability_lookup=self._capabilities.get,
                ),
                evidence=EvidenceVerifier(self._workspace),
                clock=self._now,
            )
        return self._intake


def _typed_values(action: CapabilityAction, values: Mapping[str, Any]) -> dict[str, Any]:
    """按参数规格把字符串数字转成数值，其余保持原样。"""

    specs = {spec.name: spec for spec in action.parameters}
    typed: dict[str, Any] = {}
    for name, value in values.items():
        spec = specs.get(name)
        if spec is not None and spec.type == "number" and isinstance(value, str):
            try:
                typed[name] = float(value)
                continue
            except ValueError:
                pass
        typed[name] = value
    return typed


def _lifecycle_warnings(capability: InstrumentCapability | None) -> list[str]:
    """草稿 / 已废弃的能力描述对 validate_workflow 只是警告，对 prepare_run 是硬拒绝。"""

    if capability is not None and capability.lifecycle != "active":
        return [
            f"instrument capability is '{capability.lifecycle}': prepare_run will refuse "
            "until it is activated"
        ]
    return []


def _render_input(value: Any) -> str:
    """把运行时输入渲染成占位符替换用的字符串。"""

    if isinstance(value, Mapping):
        if len(value) == 1:
            return str(next(iter(value.values())))
        return json.dumps(dict(value), ensure_ascii=False)
    return str(value)


def _region_payload(region: Any) -> dict[str, Any] | None:
    if region is None:
        return None
    if hasattr(region, "model_dump"):
        return region.model_dump(mode="json")
    return dict(region)


def _png_size(data: bytes) -> tuple[int, int] | None:
    """从 PNG IHDR 读尺寸；非 PNG 返回 None。"""

    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        return width, height
    return None


def _crop_png(
    data: bytes, width: int, height: int, region: Mapping[str, Any]
) -> tuple[bytes, int, int, bool]:
    """按归一化区域裁剪 PNG；没有 cv2 或区域非法时返回原图。"""

    try:
        x = float(region.get("x", 0.0))
        y = float(region.get("y", 0.0))
        w = float(region.get("width", 1.0))
        h = float(region.get("height", 1.0))
    except (TypeError, ValueError):
        return data, width, height, False
    if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1 and x + w <= 1 + 1e-9 and y + h <= 1 + 1e-9):
        raise StationToolError(
            "INVALID_ARGUMENT",
            "region must be normalized {x, y, width, height} within [0, 1]",
            {"region": dict(region)},
        )
    try:
        import cv2  # noqa: PLC0415 - 可选依赖，缺失时退回整图
        import numpy as np  # noqa: PLC0415
    except Exception:  # noqa: BLE001 - 缺少 cv2 时整图返回
        return data, width, height, False
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return data, width, height, False
    left, top = int(round(x * width)), int(round(y * height))
    right, bottom = int(round((x + w) * width)), int(round((y + h) * height))
    cropped = image[top:bottom, left:right]
    if cropped.size == 0:
        raise StationToolError("INVALID_ARGUMENT", "region crops to nothing", {"region": dict(region)})
    ok, encoded = cv2.imencode(".png", cropped)
    if not ok:
        return data, width, height, False
    return encoded.tobytes(), cropped.shape[1], cropped.shape[0], True


def _asset_kind(relative: str) -> str:
    top = relative.split("/", 1)[0]
    return {"screenshots": "screenshot", "ocr": "ocr", "derived": "derived"}.get(top, "file")


def _encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode("ascii")).decode("ascii")


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        return max(0, int(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("ascii")))
    except (ValueError, UnicodeDecodeError) as exc:
        raise StationToolError(
            "INVALID_ARGUMENT", "cursor is not valid; omit it to start from the beginning"
        ) from exc
