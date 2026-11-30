"""AI 能力访谈引擎：扫描 → 草稿 → 人工确认 → 落盘。

解决的问题：`instrument_capability.yaml` 是 ScienceDiscovery 的设备视图，但不能要求
每台仪器都由工程师手写。访谈让一台已校准的仪器「自己说出自己能做什么」：

```text
anchors.yaml + 活窗口
   │ scan_instrument        锚点表 + 整窗截图 + 每锚点裁剪 + 观测区 OCR + UIA 控件提示
   ▼
InterviewScan ──(LLM)──▶  raw JSON
   │ normalize_capability_draft   丢未知锚点、夹紧风险级、修参数形状、补置信度
   ▼
CapabilityDraft（逐条 + 置信度 + 依据）
   │ apply_decisions       接受 / 修改 / 拒绝 / 排除，全部处理后才生成契约
   ▼
InstrumentCapability(lifecycle="draft") ──save_capability──▶ instrument_capability.yaml
   │ activate_capability（人工跑通回归后）
   ▼
active → prepare_run 才会接受
```

安全约束是硬编码的，不交给模型：

- 永远不生成 R3；动作风险级不得低于锚点自身风险级；R2 必须 ``requires_confirmation``；
- 只能引用扫描到的锚点，一个锚点最多一个动作；
- 草稿状态的能力描述不能用于执行（``prepare_run`` 拒绝 ``draft`` / ``deprecated``）；
- 每一条都必须经人确认，未处理的动作会让 ``apply_decisions`` 拒绝生成。
"""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError

from smartaccess.runtime.application.ports import OcrReading, WindowInfo
from smartaccess.runtime.application.roi_resolver import resolve_anchor_roi
from smartaccess.shared.contracts.anchors import AnchorDefinition, AnchorsContract
from smartaccess.shared.contracts.capability import (
    AnchorStateRef,
    ActionEvidence,
    CapabilityAction,
    DataProduct,
    InstrumentCapability,
    ParameterSpec,
    Postcondition,
)
from smartaccess.station.capability import (
    RISK_ORDER,
    CapabilityError,
    validate_capability,
)

REVIEW_CONFIDENCE_THRESHOLD = 0.6
DecisionKind = Literal["accept", "modify", "reject", "exclude"]
_KIND_BY_STEP_ACTION: dict[str, str] = {
    "type": "parameter",
    "click": "command",
    "double_click": "command",
    "hotkey": "command",
    "press_enter": "command",
    "ocr": "query",
}
_KIND_BY_CONTROL_TYPE: dict[str, str] = {
    "Edit": "parameter",
    "ComboBox": "parameter",
    "Spinner": "parameter",
    "Slider": "parameter",
    "Button": "command",
    "MenuItem": "command",
    "Hyperlink": "command",
    "CheckBox": "command",
    "RadioButton": "command",
    "TabItem": "command",
    "Text": "query",
    "Label": "query",
    "DataGrid": "query",
    "List": "query",
    "StatusBar": "query",
}


# --------------------------------------------------------------------- scan
@dataclass(frozen=True, slots=True)
class UiAControl:
    """UIA 读到的一个控件。坐标是**窗口截图坐标系**，由读取器负责换算。"""

    control_type: str
    name: str | None = None
    automation_id: str | None = None
    enabled: bool | None = None
    offscreen: bool | None = None
    left: float = 0.0
    top: float = 0.0
    width: float = 0.0
    height: float = 0.0


@dataclass(frozen=True, slots=True)
class UiAHint:
    """锚点与最匹配控件的对照结果。"""

    control_type: str
    name: str | None
    automation_id: str | None
    enabled: bool | None
    overlap_ratio: float
    suggested_kind: str | None


@dataclass(frozen=True, slots=True)
class AnchorScan:
    """扫描得到的单个锚点画像。"""

    anchor_id: str
    view_id: str
    label: str | None
    notes: str | None
    supported_actions: tuple[str, ...]
    has_observe_region: bool
    risk_class: str
    binding_requires_confirmation: bool
    normalized_region: dict[str, float]
    ocr_text: str | None
    ocr_confidence: float | None
    uia: UiAHint | None
    crop_base64: str | None

    @property
    def suggested_kind(self) -> str:
        """按 UIA 控件类型 → 锚点支持的动作 → 默认 command 推断动作类型。"""

        if self.uia is not None and self.uia.suggested_kind:
            return self.uia.suggested_kind
        for action in ("type", "click", "double_click", "hotkey", "press_enter", "ocr"):
            if action in self.supported_actions:
                return _KIND_BY_STEP_ACTION[action]
        return "command"


@dataclass(frozen=True, slots=True)
class InterviewScan:
    """一次访谈的扫描结果。"""

    instrument_id: str
    display_name: str | None
    window_title: str | None
    window_width: int | None
    window_height: int | None
    window_image_base64: str | None
    anchors: tuple[AnchorScan, ...]
    uia_available: bool
    warnings: tuple[str, ...]

    @property
    def anchor_ids(self) -> frozenset[str]:
        """扫描到的全部锚点 ID。"""

        return frozenset(item.anchor_id for item in self.anchors)

    def anchor(self, anchor_id: str | None) -> AnchorScan | None:
        """按 ID 取锚点画像。"""

        return next((item for item in self.anchors if item.anchor_id == anchor_id), None)

    def to_prompt_payload(self) -> dict[str, Any]:
        """返回给模型的紧凑上下文（不含图片 base64）。"""

        return {
            "instrument_id": self.instrument_id,
            "display_name": self.display_name,
            "window": {
                "title": self.window_title,
                "width": self.window_width,
                "height": self.window_height,
                "screenshot_attached": self.window_image_base64 is not None,
            },
            "uia_available": self.uia_available,
            "anchors": [
                {
                    "anchor_id": item.anchor_id,
                    "view_id": item.view_id,
                    "label": item.label,
                    "notes": item.notes,
                    "supported_actions": list(item.supported_actions),
                    "has_observe_region": item.has_observe_region,
                    "risk_class": item.risk_class,
                    "region_normalized": item.normalized_region,
                    "ocr_text": item.ocr_text,
                    "suggested_kind": item.suggested_kind,
                    "uia": (
                        {
                            "control_type": item.uia.control_type,
                            "name": item.uia.name,
                            "automation_id": item.uia.automation_id,
                            "enabled": item.uia.enabled,
                            "overlap_ratio": round(item.uia.overlap_ratio, 3),
                        }
                        if item.uia is not None
                        else None
                    ),
                }
                for item in self.anchors
            ],
            "warnings": list(self.warnings),
        }


def scan_instrument(
    profile: AnchorsContract,
    *,
    capture: bytes | None = None,
    window: WindowInfo | None = None,
    ocr: Callable[[bytes, AnchorDefinition], OcrReading] | None = None,
    uia: Callable[[WindowInfo], Sequence[UiAControl]] | None = None,
) -> InterviewScan:
    """扫描一台已校准的仪器，产出访谈上下文。

    Args:
        profile: 锚点配置（已校准）。
        capture: 整窗截图 PNG；为空时跳过裁剪与 OCR。
        window: 当前窗口信息（标题、尺寸、句柄）。
        ocr: 读取某锚点观测区文本的回调；为空时跳过。
        uia: 返回窗口 UIA 控件树的回调；为空或失败时标记 ``uia_available=False``。

    Returns:
        扫描结果；任何一步失败都只降级并记入 ``warnings``，不抛异常。
    """

    warnings: list[str] = []
    if capture is None:
        warnings.append("no window capture: crops and OCR are skipped")
    controls: list[UiAControl] = []
    uia_available = False
    if uia is not None:
        try:
            controls = list(uia(window)) if window is not None else []
            uia_available = window is not None
            if window is None:
                warnings.append("window not found: UIA tree is skipped")
        except Exception as exc:  # noqa: BLE001 - UIA 是可选增强，失败只降级
            warnings.append(f"UIA unavailable: {exc.__class__.__name__}: {exc}")
    else:
        warnings.append("UIA reader not provided")

    width = window.width if window is not None and window.width else None
    height = window.height if window is not None and window.height else None
    if capture is not None:
        png_size = _png_size(capture)
        if png_size is not None:
            width, height = png_size

    anchors: list[AnchorScan] = []
    for view in profile.views:
        for anchor in view.anchors:
            region = resolve_anchor_roi(
                anchor,
                view.window_signature,
                current_width=width,
                current_height=height,
                purpose="action",
            )
            crop = (
                _crop_png_base64(capture, region, width, height)
                if capture is not None and region is not None
                else None
            )
            ocr_text: str | None = None
            ocr_confidence: float | None = None
            if capture is not None and ocr is not None:
                try:
                    reading = ocr(capture, anchor)
                    ocr_text = reading.text or None
                    ocr_confidence = reading.confidence
                except Exception as exc:  # noqa: BLE001 - OCR 失败只降级
                    warnings.append(f"OCR failed on anchor '{anchor.id}': {exc}")
            hint = _match_control(region, controls)
            anchors.append(
                AnchorScan(
                    anchor_id=anchor.id,
                    view_id=view.view_id,
                    label=getattr(anchor, "label", None),
                    notes=anchor.notes,
                    supported_actions=tuple(getattr(anchor, "supported_actions", []) or []),
                    has_observe_region=getattr(anchor, "observe_region", None) is not None,
                    risk_class=anchor.risk_class,
                    binding_requires_confirmation=_binding_requires_confirmation(anchor),
                    normalized_region={
                        "x": anchor.action_region.normalized.x,
                        "y": anchor.action_region.normalized.y,
                        "width": anchor.action_region.normalized.width,
                        "height": anchor.action_region.normalized.height,
                    },
                    ocr_text=ocr_text,
                    ocr_confidence=ocr_confidence,
                    uia=hint,
                    crop_base64=crop,
                )
            )
    if not anchors:
        warnings.append("profile has no anchors: calibrate the instrument first")
    return InterviewScan(
        instrument_id=profile.profile_id,
        display_name=None,
        window_title=window.title if window is not None else profile.window_signature.title_contains,
        window_width=width,
        window_height=height,
        window_image_base64=(
            base64.b64encode(capture).decode("ascii")
            if capture is not None and _png_size(capture) is not None
            else None
        ),
        anchors=tuple(anchors),
        uia_available=uia_available,
        warnings=tuple(warnings),
    )


def read_uia_controls(window: WindowInfo) -> list[UiAControl]:
    """用 pywinauto（可选依赖）读取窗口的 UIA 控件树，坐标换算到窗口截图坐标系。

    注意：依赖 ``pywinauto``，且需要真机验证；没有依赖时抛 ``RuntimeError``，
    由 ``scan_instrument`` 捕获并降级。
    """

    try:
        import pywinauto  # noqa: F401
    except ImportError as exc:  # pragma: no cover - 取决于运行环境
        raise RuntimeError("pywinauto is not installed") from exc
    if window.hwnd is None:
        raise RuntimeError("window has no handle")
    from pywinauto import Desktop  # noqa: PLC0415

    dialog = Desktop(backend="uia").window(handle=window.hwnd)
    origin = dialog.rectangle()
    controls: list[UiAControl] = []
    for element in dialog.descendants():
        rect = element.rectangle()
        info = element.element_info
        controls.append(
            UiAControl(
                control_type=str(getattr(info, "control_type", "") or ""),
                name=getattr(info, "name", None),
                automation_id=getattr(info, "automation_id", None),
                enabled=bool(element.is_enabled()),
                offscreen=not bool(element.is_visible()),
                left=float(rect.left - origin.left),
                top=float(rect.top - origin.top),
                width=float(rect.width()),
                height=float(rect.height()),
            )
        )
    return controls


def _binding_requires_confirmation(anchor: AnchorDefinition) -> bool:
    """锚点旧字段 ``action_bindings`` 里是否有任一动作要求确认。"""

    for binding in getattr(anchor, "action_bindings", None) or []:
        if isinstance(binding, Mapping) and binding.get("requires_confirmation"):
            return True
    return False


def _match_control(
    region: Any,
    controls: Sequence[UiAControl],
) -> UiAHint | None:
    """按面积重叠把锚点对到最匹配的控件上。"""

    if region is None or not controls or region.width <= 0 or region.height <= 0:
        return None
    best: tuple[float, UiAControl] | None = None
    for control in controls:
        if control.width <= 0 or control.height <= 0:
            continue
        overlap_w = max(
            0.0,
            min(region.x + region.width, control.left + control.width)
            - max(region.x, control.left),
        )
        overlap_h = max(
            0.0,
            min(region.y + region.height, control.top + control.height)
            - max(region.y, control.top),
        )
        ratio = (overlap_w * overlap_h) / float(region.width * region.height)
        if ratio > 0 and (best is None or ratio > best[0]):
            best = (ratio, control)
    if best is None:
        return None
    ratio, control = best
    return UiAHint(
        control_type=control.control_type,
        name=control.name,
        automation_id=control.automation_id,
        enabled=control.enabled,
        overlap_ratio=ratio,
        suggested_kind=_KIND_BY_CONTROL_TYPE.get(control.control_type),
    )


# -------------------------------------------------------------------- draft
@dataclass(slots=True)
class DraftAction:
    """草稿里的一个候选动作。"""

    action: CapabilityAction
    confidence: float
    rationale: tuple[str, ...]
    needs_review: bool
    anchor_crop_base64: str | None = None


@dataclass(slots=True)
class CapabilityDraft:
    """一次访谈生成的完整草稿。"""

    instrument_id: str
    display_name: str | None
    actions: list[DraftAction] = field(default_factory=list)
    data_products: list[DataProduct] = field(default_factory=list)
    excluded_actions: list[str] = field(default_factory=list)
    warnings: tuple[str, ...] = ()
    model_reasoning: str = ""

    @property
    def proposed_anchor_ids(self) -> frozenset[str]:
        """草稿覆盖的锚点。"""

        return frozenset(item.action.anchor_id for item in self.actions)

    def to_confirm_table(self) -> list[dict[str, Any]]:
        """返回 UI 确认表所需的行：锚点、裁剪图、建议动作、置信度、依据、待确认标记。"""

        return [
            {
                "anchor_id": item.action.anchor_id,
                "crop_base64": item.anchor_crop_base64,
                "action": item.action.model_dump(mode="json", exclude_none=True),
                "confidence": item.confidence,
                "rationale": list(item.rationale),
                "needs_review": item.needs_review,
            }
            for item in self.actions
        ]


def normalize_capability_draft(raw: Mapping[str, Any], scan: InterviewScan) -> CapabilityDraft:
    """把模型输出归一化为可确认的草稿，并施加硬编码的安全夹紧。

    Args:
        raw: 模型返回的 JSON 对象。
        scan: 产生它的扫描结果。

    Returns:
        草稿；所有被丢弃/修正的条目都记在 ``warnings`` 里。
    """

    warnings: list[str] = []
    if not isinstance(raw, Mapping):
        raise ValueError("capability draft must be a JSON object")
    raw_actions = raw.get("actions")
    if not isinstance(raw_actions, list):
        raw_actions = []
        warnings.append("model returned no 'actions' list")

    actions: list[DraftAction] = []
    used_ids: set[str] = set()
    seen_anchors: set[str] = set()
    for index, item in enumerate(raw_actions):
        if not isinstance(item, Mapping):
            warnings.append(f"actions[{index}] is not an object: dropped")
            continue
        anchor_id = str(item.get("anchor_id") or "").strip()
        anchor = scan.anchor(anchor_id)
        if anchor is None:
            warnings.append(
                f"actions[{index}]: unknown anchor_id '{anchor_id}': dropped"
            )
            continue
        if anchor.anchor_id in seen_anchors:
            warnings.append(
                f"actions[{index}]: anchor '{anchor_id}' already has an action: dropped"
            )
            continue
        action, clamp_notes = _coerce_action(item, anchor, scan, used_ids)
        seen_anchors.add(anchor.anchor_id)
        used_ids.add(action.id)
        confidence = _confidence(item.get("confidence"))
        rationale = _rationale(item.get("rationale"))
        rationale = (*rationale, *clamp_notes)
        actions.append(
            DraftAction(
                action=action,
                confidence=confidence,
                rationale=rationale,
                needs_review=confidence < REVIEW_CONFIDENCE_THRESHOLD or bool(clamp_notes),
                anchor_crop_base64=anchor.crop_base64,
            )
        )

    accepted_ids = {item.action.id for item in actions}
    products: list[DataProduct] = []
    for index, item in enumerate(raw.get("data_products") or []):
        if not isinstance(item, Mapping):
            continue
        if str(item.get("produced_by") or "") not in accepted_ids:
            warnings.append(
                f"data_products[{index}]: produced_by '{item.get('produced_by')}' "
                "is not a drafted action: dropped"
            )
            continue
        try:
            products.append(DataProduct.model_validate(dict(item)))
        except ValidationError as exc:
            warnings.append(f"data_products[{index}]: invalid: {exc.errors()[0].get('msg')}")

    excluded: list[str] = []
    for item in raw.get("excluded_actions") or []:
        name = str(item).strip()
        if not name:
            continue
        if name in accepted_ids:
            warnings.append(
                f"excluded_actions: '{name}' is also a drafted action: dropped from exclusions"
            )
            continue
        if name not in excluded:
            excluded.append(name)

    return CapabilityDraft(
        instrument_id=scan.instrument_id,
        display_name=_text(raw.get("display_name")) or scan.display_name,
        actions=actions,
        data_products=products,
        excluded_actions=excluded,
        warnings=tuple(warnings),
        model_reasoning=_text(raw.get("notes")) or "",
    )


def _coerce_action(
    item: Mapping[str, Any],
    anchor: AnchorScan,
    scan: InterviewScan,
    used_ids: set[str],
) -> tuple[CapabilityAction, tuple[str, ...]]:
    """把一条模型输出整形成合法动作，返回动作与夹紧说明。"""

    notes: list[str] = []
    kind = str(item.get("kind") or "").strip()
    if kind not in {"parameter", "command", "query"}:
        if kind:
            notes.append(f"kind '{kind}' is invalid: inferred '{anchor.suggested_kind}'")
        kind = anchor.suggested_kind

    risk = str(item.get("risk_class") or "R1").strip().upper()
    if risk not in RISK_ORDER:
        notes.append(f"risk_class '{risk}' is invalid: using R1")
        risk = "R1"
    if risk == "R3":
        notes.append("R3 is outside the autonomous set: clamped to R2")
        risk = "R2"
    if RISK_ORDER[risk] < RISK_ORDER.get(anchor.risk_class, 1):
        notes.append(
            f"risk_class raised from {risk} to anchor risk {anchor.risk_class}"
        )
        risk = anchor.risk_class
    if risk == "R3":  # 锚点自身就是 R3
        notes.append("anchor is R3: clamped to R2")
        risk = "R2"

    requires_confirmation = bool(item.get("requires_confirmation", False))
    if risk == "R2" and not requires_confirmation:
        notes.append("R2 actions require confirmation: forced requires_confirmation=true")
        requires_confirmation = True
    if anchor.binding_requires_confirmation and not requires_confirmation:
        notes.append("anchor binding requires confirmation: forced requires_confirmation=true")
        requires_confirmation = True

    parameters: list[ParameterSpec] = []
    for spec in item.get("parameters") or []:
        if not isinstance(spec, Mapping):
            continue
        try:
            parameters.append(ParameterSpec.model_validate(dict(spec)))
        except ValidationError as exc:
            notes.append(
                f"parameter '{spec.get('name')}' is invalid "
                f"({exc.errors()[0].get('msg')}): dropped"
            )
    if kind == "parameter" and not parameters:
        parameters = [ParameterSpec(name="value", type="string")]
        notes.append("parameter action without a valid parameter: added {value: string}")

    preconditions = _coerce_refs(AnchorStateRef, item.get("preconditions"), scan, "preconditions", notes)
    postconditions = _coerce_refs(Postcondition, item.get("postconditions"), scan, "postconditions", notes)

    action_id = _slug(item.get("id")) or f"{kind}_{_slug(anchor.anchor_id)}" or f"action_{len(used_ids) + 1}"
    if action_id in used_ids:
        suffix = 2
        while f"{action_id}_{suffix}" in used_ids:
            suffix += 1
        notes.append(f"duplicate action id: renamed to {action_id}_{suffix}")
        action_id = f"{action_id}_{suffix}"

    action = CapabilityAction(
        id=action_id,
        kind=kind,  # type: ignore[arg-type]
        summary=_text(item.get("summary")),
        anchor_id=anchor.anchor_id,
        risk_class=risk,  # type: ignore[arg-type]
        reversible=bool(item.get("reversible", risk in {"R0", "R1"})),
        requires_confirmation=requires_confirmation,
        parameters=parameters,
        preconditions=preconditions,
        postconditions=postconditions,
        evidence=ActionEvidence(),
    )
    return action, tuple(notes)


def _coerce_refs(
    model: type[AnchorStateRef] | type[Postcondition],
    raw: Any,
    scan: InterviewScan,
    label: str,
    notes: list[str],
) -> list[Any]:
    """整形前置/后置引用，丢掉引用未知锚点的条目。"""

    results: list[Any] = []
    for item in raw or []:
        if not isinstance(item, Mapping) or str(item.get("anchor_id") or "") not in scan.anchor_ids:
            notes.append(f"{label}: reference to unknown anchor dropped")
            continue
        try:
            results.append(model.model_validate(dict(item)))
        except ValidationError as exc:
            notes.append(f"{label}: invalid reference dropped ({exc.errors()[0].get('msg')})")
    return results


# ---------------------------------------------------------------- decisions
@dataclass(frozen=True, slots=True)
class ActionDecision:
    """人对一个候选动作的处理。"""

    decision: DecisionKind
    overrides: Mapping[str, Any] | None = None


def apply_decisions(
    draft: CapabilityDraft,
    decisions: Mapping[str, ActionDecision | Mapping[str, Any]],
    *,
    profile: AnchorsContract,
) -> InstrumentCapability:
    """按逐条确认结果生成 ``draft`` 状态的能力描述。

    Args:
        draft: 访谈草稿。
        decisions: 以 ``anchor_id`` 为键的决策；``modify`` 用 ``overrides`` 覆盖动作字段。
        profile: 锚点配置，用于最终校验。

    Returns:
        ``lifecycle="draft"`` 的能力描述（未写盘、未盖 revision）。

    Raises:
        ValueError: 有候选动作尚未处理，或修改后的动作不合法。
        CapabilityError: 最终校验不通过。
    """

    resolved: dict[str, ActionDecision] = {}
    for key, value in decisions.items():
        resolved[str(key)] = (
            value
            if isinstance(value, ActionDecision)
            else ActionDecision(
                decision=str(value.get("decision") or ""),  # type: ignore[arg-type]
                overrides=value.get("overrides"),  # type: ignore[union-attr]
            )
        )
    pending = [
        item.action.anchor_id
        for item in draft.actions
        if item.action.anchor_id not in resolved
    ]
    if pending:
        raise ValueError(
            "every drafted action needs a decision before saving; pending anchors: "
            + ", ".join(sorted(pending))
        )

    actions: list[CapabilityAction] = []
    excluded: list[str] = [str(name) for name in draft.excluded_actions]
    for item in draft.actions:
        decision = resolved[item.action.anchor_id]
        if decision.decision not in {"accept", "modify", "reject", "exclude"}:
            raise ValueError(
                f"invalid decision '{decision.decision}' for anchor "
                f"'{item.action.anchor_id}'"
            )
        if decision.decision == "reject":
            continue
        if decision.decision == "exclude":
            if item.action.anchor_id not in excluded:
                excluded.append(item.action.anchor_id)
            continue
        action = item.action
        if decision.decision == "modify":
            payload = action.model_dump(mode="json", exclude={"evidence"})
            payload.update(dict(decision.overrides or {}))
            try:
                action = CapabilityAction.model_validate(payload)
            except ValidationError as exc:
                raise ValueError(
                    f"modified action for anchor '{item.action.anchor_id}' is invalid: "
                    f"{exc.errors()[0].get('msg')}"
                ) from exc
            action, clamp_notes = _reclamp(action, profile)
            if clamp_notes:
                # 修改也可能把风险级改低或改成 R3；静默夹紧并记录在 summary 里不合适，
                # 这里直接拒绝，让修改者看到原因。
                raise ValueError(
                    f"modified action for anchor '{item.action.anchor_id}' violates safety "
                    f"rules: {'; '.join(clamp_notes)}"
                )
        actions.append(action)

    accepted_ids = {action.id for action in actions}
    products = [p for p in draft.data_products if p.produced_by in accepted_ids]
    excluded = [name for name in excluded if name not in accepted_ids]
    capability = InstrumentCapability(
        instrument_id=draft.instrument_id,
        display_name=draft.display_name,
        lifecycle="draft",
        actions=actions,
        data_products=products,
        safety={"excluded_actions": excluded},
    )
    issues = validate_capability(capability, profile)
    if issues:
        raise CapabilityError(issues)
    return capability


def _reclamp(
    action: CapabilityAction, profile: AnchorsContract
) -> tuple[CapabilityAction, tuple[str, ...]]:
    """对人工修改后的动作重做安全检查，返回问题列表（不静默修改）。"""

    problems: list[str] = []
    if action.risk_class == "R3":
        problems.append("R3 is outside the autonomous set")
    anchor = profile.anchor_map().get(action.anchor_id)
    if anchor is not None and RISK_ORDER.get(action.risk_class, 1) < RISK_ORDER.get(
        anchor.risk_class, 1
    ):
        problems.append(
            f"risk_class {action.risk_class} is below the anchor risk {anchor.risk_class}"
        )
    if action.risk_class == "R2" and not action.requires_confirmation:
        problems.append("R2 actions must set requires_confirmation=true")
    if action.kind == "parameter" and not action.parameters:
        problems.append("parameter actions need at least one parameter")
    return action, tuple(problems)


def _confidence(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.5
    return max(0.0, min(1.0, number))


def _rationale(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, Sequence):
        return tuple(str(item) for item in value if str(item).strip())
    return ()


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _slug(value: Any) -> str:
    text = re.sub(r"[^0-9A-Za-z_]+", "_", str(value or "")).strip("_").lower()
    return re.sub(r"_+", "_", text)


def _png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return None


def _crop_png_base64(
    data: bytes, region: Any, width: int | None, height: int | None
) -> str | None:
    """裁剪锚点动作区并编码为 base64 PNG；没有 cv2 或区域非法时返回 None。"""

    if region is None or region.width <= 0 or region.height <= 0:
        return None
    try:
        import cv2  # noqa: PLC0415
        import numpy as np  # noqa: PLC0415
    except Exception:  # noqa: BLE001 - 可选依赖
        return None
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None
    left = max(0, int(round(region.x)))
    top = max(0, int(round(region.y)))
    right = int(round(region.x + region.width))
    bottom = int(round(region.y + region.height))
    cropped = image[top:bottom, left:right]
    if cropped.size == 0:
        return None
    ok, encoded = cv2.imencode(".png", cropped)
    return base64.b64encode(encoded.tobytes()).decode("ascii") if ok else None
