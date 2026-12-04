"""仪器认知：能力访谈向导与能力详情对话框。

向导只是 ``RuntimeFacade`` 已有能力访谈链路的界面：

```text
facade.scan_instrument_capability  →  InterviewScan（窗口 / 锚点裁剪 / OCR / UIA，失败只降级）
facade.draft_capability            →  CapabilityDraft（归一化 + 硬编码安全夹紧）
逐条人工确认（接受 / 修改 / 拒绝 / 排除）
facade.save_capability_draft       →  instrument_capability.yaml（lifecycle=draft）
facade.activate_capability         →  active（人工确认回归，系统不自动统计）
```

不在这里重新做能力生成，也不绕过 ``apply_decisions`` 的「未处理完不能保存」与安全复核。
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.widgets import rich_text
from smartaccess.desktop.widgets.background_worker import BackgroundTask
from smartaccess.desktop.widgets.collapsible_section import CollapsibleSection
from smartaccess.desktop.widgets.status_pill import StatusPill
from smartaccess.desktop.widgets.table_style import NoWheelComboBox, configure_data_table
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.shared.contracts.capability import InstrumentCapability
from smartaccess.station.capability import CapabilityError
from smartaccess.station.capability_interview import (
    REVIEW_CONFIDENCE_THRESHOLD,
    ActionDecision,
    CapabilityDraft,
    InterviewScan,
)
from smartaccess.desktop.shell.theme import DANGER, SUCCESS, WARNING

_PENDING = "待处理"
_CHOICES = (_PENDING, "接受", "修改…", "拒绝", "排除")
_DECISION_BY_CHOICE = {
    "接受": "accept",
    "修改…": "modify",
    "拒绝": "reject",
    "排除": "exclude",
}
_CONFIRM_HEADERS = ("锚点", "建议动作", "风险", "置信度", "处理", "依据")
_LIFECYCLE_LABEL = {"active": "已激活", "draft": "草稿", "deprecated": "已废弃"}


def _lifecycle_pill(pill: StatusPill, lifecycle: str | None) -> None:
    pill.set_state(_LIFECYCLE_LABEL.get(lifecycle or "", lifecycle or "未编写"), lifecycle)


def _parameter_summary(action: dict[str, Any]) -> str:
    parts: list[str] = []
    for spec in action.get("parameters") or []:
        bits = [str(spec.get("name"))]
        if spec.get("unit"):
            bits.append(f"[{spec['unit']}]")
        if spec.get("range"):
            bits.append(f"{spec['range'][0]}–{spec['range'][1]}")
        if spec.get("allowed_values"):
            bits.append("/".join(str(v) for v in spec["allowed_values"]))
        parts.append("".join(bits))
    return ", ".join(parts)


def _confirm_activation(parent: QWidget, device_id: str) -> bool:
    """人工确认回归已通过；明确说明系统没有自动统计。"""

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle("激活能力描述")
    box.setText(
        f"把 {device_id} 的能力草稿激活为 active？\n\n"
        "激活前需完成 3 次回归运行并人工确认通过。\n"
        "当前版本不会自动统计回归次数（validated_runs 不随运行累加），"
        "这是一个人工确认，不是系统已自动验证。"
    )
    yes = box.addButton("已人工验证，激活", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(yes)
    return box.exec() and box.clickedButton() is yes


class ActionEditDialog(QDialog):
    """修改一个候选动作的安全相关字段；最终由 ``apply_decisions`` 复核。"""

    def __init__(self, action: dict[str, Any], parent: QWidget | None) -> None:
        super().__init__(parent)
        self.setWindowTitle("修改动作")
        self.setMinimumWidth(420)
        self._action = action
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self._id_label = QLabel(f"{action.get('id')}  ·  {action.get('anchor_id')}")
        self._id_label.setObjectName("PageHint")
        form.addRow("动作", self._id_label)
        self._summary = QLineEdit(str(action.get("summary") or ""))
        form.addRow("说明", self._summary)
        self._risk = NoWheelComboBox()
        for risk in ("R0", "R1", "R2"):
            self._risk.addItem(risk, risk)
        current = str(action.get("risk_class") or "R1")
        index = self._risk.findData(current)
        self._risk.setCurrentIndex(index if index >= 0 else 1)
        form.addRow("风险级", self._risk)
        self._confirm = QCheckBox("执行前需要人工确认")
        self._confirm.setChecked(bool(action.get("requires_confirmation")))
        self._reversible = QCheckBox("可撤销")
        self._reversible.setChecked(bool(action.get("reversible", True)))
        form.addRow("", self._confirm)
        form.addRow("", self._reversible)
        layout.addLayout(form)
        hint = QLabel(
            "R3 不在自主集内；风险级不得低于锚点自身；R2 必须需要人工确认。"
            "保存时由 apply_decisions 重新做安全复核，违规会被拒绝。"
        )
        hint.setObjectName("PageHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        row = QHBoxLayout()
        row.addStretch(1)
        ok = QPushButton("确定")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.setObjectName("Secondary")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        row.addWidget(ok)
        layout.addLayout(row)

    def overrides(self) -> dict[str, Any]:
        return {
            "summary": self._summary.text().strip() or None,
            "risk_class": str(self._risk.currentData()),
            "requires_confirmation": self._confirm.isChecked(),
            "reversible": self._reversible.isChecked(),
        }


class CapabilityInterviewDialog(QDialog):
    """两阶段向导：扫描与生成 → 逐条确认并保存草稿 / 激活。"""

    def __init__(
        self,
        facade: RuntimeFacade,
        device_id: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._facade = facade
        self._device_id = device_id
        self._scan: InterviewScan | None = None
        self._draft: CapabilityDraft | None = None
        self._decisions: dict[str, ActionDecision] = {}
        self._task: BackgroundTask | None = None
        self._overrides: dict[str, dict[str, Any]] = {}
        self._busy = False
        self.saved: InstrumentCapability | None = None
        self.activated: InstrumentCapability | None = None

        self.setWindowTitle(f"AI 识别能力 · {device_id}")
        self.resize(960, 680)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)
        self._step_label = QLabel("")
        self._step_label.setObjectName("PageHint")
        root.addWidget(self._step_label)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_scan_page())
        self._stack.addWidget(self._build_confirm_page())
        root.addWidget(self._stack, 1)
        self._status = QLabel("")
        self._status.setObjectName("PageHint")
        self._status.setWordWrap(True)
        root.addWidget(self._status)
        root.addLayout(self._build_footer())
        self._show_step(0)
        self._start_scan()

    # ------------------------------------------------------------- builders
    def _build_scan_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._scan_summary = QLabel("")
        self._scan_summary.setWordWrap(True)
        self._scan_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._scan_summary)
        self._scan_details = QLabel("")
        self._scan_details.setWordWrap(True)
        self._scan_details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(CollapsibleSection("扫描详情", self._scan_details, expanded=False))
        self._prompt = QPlainTextEdit()
        self._prompt.setPlaceholderText(
            "例如：这是 X 品牌的上位机，左侧是方法列表，右侧是状态栏；"
            "不要碰「删除方法」和「复位」。"
        )
        self._prompt_section = CollapsibleSection(
            "补充说明（可选）", self._prompt, expanded=False
        )
        layout.addWidget(self._prompt_section)
        layout.addStretch(1)
        return page

    def _build_confirm_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        self._progress = QLabel("")
        self._progress.setObjectName("PageHint")
        head.addWidget(self._progress, 1)
        self._accept_high_btn = QPushButton(f"接受全部高置信度（≥ {REVIEW_CONFIDENCE_THRESHOLD:g}）")
        self._accept_high_btn.setObjectName("Secondary")
        self._accept_high_btn.clicked.connect(self._accept_high_confidence)
        head.addWidget(self._accept_high_btn)
        layout.addLayout(head)
        self._save_summary = QLabel("")
        self._save_summary.setObjectName("PageHint")
        self._save_summary.setWordWrap(True)
        layout.addWidget(self._save_summary)
        self._confirm_table = QTableWidget(0, len(_CONFIRM_HEADERS))
        self._confirm_table.setHorizontalHeaderLabels(_CONFIRM_HEADERS)
        configure_data_table(self._confirm_table, row_height=34)
        self._confirm_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._confirm_table.horizontalHeader().resizeSection(0, 150)
        self._confirm_table.horizontalHeader().resizeSection(2, 90)
        self._confirm_table.horizontalHeader().resizeSection(3, 90)
        self._confirm_table.horizontalHeader().resizeSection(4, 110)
        self._confirm_table.setColumnWidth(5, 300)
        layout.addWidget(self._confirm_table, 1)
        self._draft_warnings = QLabel("")
        self._draft_warnings.setObjectName("PageHint")
        self._draft_warnings.setWordWrap(True)
        layout.addWidget(self._draft_warnings)
        self._save_result = QLabel("")
        self._save_result.setWordWrap(True)
        self._save_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._save_result)
        return page

    def _build_footer(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self._rescan_btn = QPushButton("重新扫描")
        self._rescan_btn.setObjectName("Secondary")
        self._rescan_btn.clicked.connect(self._start_scan)
        row.addWidget(self._rescan_btn)
        row.addStretch(1)
        self._back_btn = QPushButton("上一步")
        self._back_btn.setObjectName("Secondary")
        self._back_btn.clicked.connect(self._go_back)
        row.addWidget(self._back_btn)
        self._next_btn = QPushButton("生成草稿")
        self._next_btn.clicked.connect(self._go_next)
        row.addWidget(self._next_btn)
        self._save_draft_btn = QPushButton("保存草稿")
        self._save_draft_btn.clicked.connect(lambda: self._save(activate=False))
        row.addWidget(self._save_draft_btn)
        self._save_activate_btn = QPushButton("保存并激活…")
        self._save_activate_btn.setObjectName("Secondary")
        self._save_activate_btn.clicked.connect(lambda: self._save(activate=True))
        row.addWidget(self._save_activate_btn)
        self._close_btn = QPushButton("关闭")
        self._close_btn.setObjectName("Secondary")
        self._close_btn.clicked.connect(self._on_close)
        row.addWidget(self._close_btn)
        return row

    def _on_close(self) -> None:
        """已保存则按「完成」关闭（accept 让页面刷新列表），否则视为取消。"""

        self.accept() if self.saved is not None else self.reject()

    # ------------------------------------------------------------ step logic
    def _show_step(self, index: int) -> None:
        self._stack.setCurrentIndex(index)
        self._step_label.setText(
            "第 1 / 2 步 · 扫描与生成" if index == 0 else "第 2 / 2 步 · 确认与保存"
        )
        self._refresh_actions()

    def _go_back(self) -> None:
        if self._stack.currentIndex() == 1:
            self._show_step(0)

    def _go_next(self) -> None:
        if self._stack.currentIndex() == 0:
            self._start_draft()

    def _refresh_actions(self) -> None:
        step = self._stack.currentIndex()
        self._rescan_btn.setVisible(step == 0)
        self._back_btn.setVisible(step == 1)
        self._next_btn.setVisible(step == 0)
        self._save_draft_btn.setVisible(step == 1)
        self._save_activate_btn.setVisible(step == 1)
        self._rescan_btn.setEnabled(not self._busy)
        self._back_btn.setEnabled(not self._busy)
        can_generate = (
            self._scan is not None
            and bool(self._scan.anchors)
            and self._ai_available()
        )
        self._next_btn.setEnabled(not self._busy and step == 0 and can_generate)
        complete = (
            self._draft is not None
            and len(self._draft.actions) > 0
            and len(self._decisions) == len(self._draft.actions)
        )
        self._save_draft_btn.setEnabled(not self._busy and complete)
        self._save_activate_btn.setEnabled(not self._busy and complete)
        self._prompt.setEnabled(not self._busy)
        self._close_btn.setText("完成" if self.saved is not None else "关闭")

    def _set_busy(self, busy: bool, text: str) -> None:
        self._busy = busy
        self._status.setText(text)
        self._refresh_actions()

    def _run(self, task, on_done, on_error) -> bool:
        if self._task is not None and self._task.isRunning():
            return False
        self._task = BackgroundTask(task, self)
        self._task.done.connect(on_done)
        self._task.error.connect(on_error)
        self._task.start()
        return True

    def _start_scan(self) -> None:
        if self._task is not None and self._task.isRunning():
            return
        self._show_step(0)
        self._scan = None
        self._draft = None
        self._decisions.clear()
        self._overrides.clear()
        self._status.setText("")
        self._set_busy(True, "正在扫描：窗口截图、锚点裁剪、观测区 OCR 与 UIA 控件树（失败会自动降级）…")
        if not self._run(
            lambda: self._facade.scan_instrument_capability(self._device_id),
            self._on_scan_done,
            self._on_task_error,
        ):
            self._set_busy(False, "")

    def _on_scan_done(self, scan: InterviewScan) -> None:
        self._scan = scan
        self._set_busy(False, "")
        self._scan_summary.setText(
            f"已扫描：{scan.window_title or scan.instrument_id} · "
            f"{len(scan.anchors)} 个锚点 · "
            f"UIA {'可用' if scan.uia_available else '不可用（已降级）'}"
        )
        rows = [
            ("设备: ", scan.instrument_id),
            ("窗口: ", scan.window_title or "-"),
            (
                "尺寸: ",
                f"{scan.window_width}×{scan.window_height}" if scan.window_width else "未捕获",
            ),
            ("锚点: ", len(scan.anchors)),
            ("UIA 控件树: ", "可用" if scan.uia_available else "不可用（已降级）"),
            ("当前 AI: ", self._facade.ai_label()),
        ]
        warning_lines = "".join(
            rich_text.paragraph(f"· {item}") for item in scan.warnings
        )
        status = "warning" if scan.warnings or not scan.anchors else "success"
        self._scan_details.setText(
            rich_text.panel(
                "扫描结果",
                rich_text.field_list(rows)
                + (f"<div style='color:{WARNING};margin-top:4px;'>扫描提示：</div>{warning_lines}" if warning_lines else ""),
                status=status,
            )
        )
        self._prompt_section.setVisible(bool(scan.anchors))
        if not scan.anchors:
            self._status.setText("没有可访谈的锚点：请先在本页保存设备的锚点配置。")
        elif not self._ai_available():
            self._status.setText(
                "AI 多模态能力未配置（template provider 或缺少 API Key），无法生成能力草稿。"
            )
        self._refresh_actions()

    def _ai_available(self) -> bool:
        generator = self._facade.providers().get("ai_generator")
        return callable(getattr(generator, "draft_capability_profile", None))

    def _start_draft(self) -> None:
        if self._scan is None:
            return
        if not self._ai_available():
            QMessageBox.warning(
                self,
                "无法生成草稿",
                "AI 多模态能力未配置：请在系统设置里配置多模态模型与 API Key 后重试。",
            )
            return
        prompt = self._prompt.toPlainText().strip()
        self._set_busy(True, "AI 正在根据扫描结果生成能力草稿…")
        if not self._run(
            lambda: self._facade.draft_capability(self._scan, prompt),
            self._on_draft_done,
            self._on_task_error,
        ):
            self._set_busy(False, "")

    def _on_draft_done(self, draft: CapabilityDraft) -> None:
        self._draft = draft
        self._decisions.clear()
        self._overrides.clear()
        self._set_busy(False, "")
        self._fill_confirm_table(draft)
        self._show_step(1)
        notes = list(draft.warnings)
        if draft.display_name:
            notes.insert(0, f"模型建议的显示名：{draft.display_name}")
        if draft.excluded_actions:
            notes.append("模型已排除：" + "、".join(draft.excluded_actions))
        if draft.model_reasoning:
            notes.append(f"模型说明：{draft.model_reasoning.strip()}")
        self._draft_warnings.setText("\n".join(f"· {item}" for item in notes))
        if not draft.actions:
            self._status.setText("草稿没有可确认的动作（模型未识别到可用动作）。")
        self._render_save_summary()

    def _on_task_error(self, message: str) -> None:
        self._set_busy(False, "")
        self._status.setText(f"失败：{message}")
        QMessageBox.critical(self, "AI 识别能力失败", message)

    # ------------------------------------------------------------ confirm
    def _fill_confirm_table(self, draft: CapabilityDraft) -> None:
        table = self._confirm_table
        rows = draft.to_confirm_table()
        table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            action = row["action"]
            anchor_id = str(action["anchor_id"])
            anchor = self._scan.anchor(anchor_id) if self._scan is not None else None
            risk = str(action.get("risk_class") or "R1")
            if action.get("requires_confirmation"):
                risk += " · 需确认"
            confidence = float(row["confidence"])
            confidence_text = f"{confidence:.2f}" + ("  待复核" if row["needs_review"] else "")
            rationale = "；".join(row["rationale"]) or "-"
            values = (
                anchor_id,
                f"{action.get('id')} · {action.get('kind')}\n{action.get('summary') or ''}",
                risk,
                confidence_text,
                "",
                rationale,
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 2 and row["needs_review"]:
                    item.setForeground(QColor(WARNING))
                if column == 3 and confidence < REVIEW_CONFIDENCE_THRESHOLD:
                    item.setForeground(QColor(WARNING))
                table.setItem(row_index, column, item)
            tip_parts = [f"锚点: {anchor_id}"]
            if anchor is not None:
                if anchor.label:
                    tip_parts.append(f"标签: {anchor.label}")
                if anchor.ocr_text:
                    tip_parts.append(f"OCR: {anchor.ocr_text}")
                if anchor.uia is not None:
                    tip_parts.append(
                        f"UIA: {anchor.uia.control_type} {anchor.uia.name or ''}".strip()
                    )
                tip_parts.append(f"锚点风险级: {anchor.risk_class}")
            params = _parameter_summary(action)
            if params:
                tip_parts.append(f"参数: {params}")
            tip = "\n".join(tip_parts)
            for column in range(table.columnCount()):
                table.item(row_index, column).setToolTip(tip)
            combo = NoWheelComboBox()
            for choice in _CHOICES:
                combo.addItem(choice)
            combo.currentIndexChanged.connect(
                lambda index, r=row_index, a=anchor_id: self._on_choice(r, a, index)
            )
            table.setCellWidget(row_index, 4, combo)
        self._refresh_progress()

    def _combo(self, row: int) -> NoWheelComboBox | None:
        widget = self._confirm_table.cellWidget(row, 4)
        return widget if isinstance(widget, NoWheelComboBox) else None

    def _on_choice(self, row: int, anchor_id: str, index: int) -> None:
        combo = self._combo(row)
        if combo is None or self._draft is None:
            return
        choice = combo.itemText(index)
        if choice == _PENDING:
            self._decisions.pop(anchor_id, None)
            self._overrides.pop(anchor_id, None)
            self._refresh_progress()
            return
        if choice == "修改…":
            action = next(
                (item.action for item in self._draft.actions if item.action.anchor_id == anchor_id),
                None,
            )
            if action is None:
                combo.blockSignals(True)
                combo.setCurrentIndex(0)
                combo.blockSignals(False)
                return
            dialog = ActionEditDialog(action.model_dump(mode="json"), self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                combo.blockSignals(True)
                combo.setCurrentIndex(0)
                combo.blockSignals(False)
                return
            self._overrides[anchor_id] = dialog.overrides()
            self._decisions[anchor_id] = ActionDecision("modify", dialog.overrides())
        else:
            self._decisions[anchor_id] = ActionDecision(_DECISION_BY_CHOICE[choice])
        self._refresh_progress()

    def _accept_high_confidence(self) -> None:
        if self._draft is None:
            return
        for row, item in enumerate(self._draft.actions):
            if item.action.anchor_id in self._decisions:
                continue
            if item.confidence >= REVIEW_CONFIDENCE_THRESHOLD and not item.needs_review:
                combo = self._combo(row)
                if combo is not None:
                    combo.blockSignals(True)
                    combo.setCurrentIndex(_CHOICES.index("接受"))
                    combo.blockSignals(False)
                self._decisions[item.action.anchor_id] = ActionDecision("accept")
        self._refresh_progress()

    def _refresh_progress(self) -> None:
        total = len(self._draft.actions) if self._draft is not None else 0
        done = len(self._decisions)
        self._progress.setText(f"已处理 {done} / {total}")
        self._render_save_summary()
        self._refresh_actions()

    # ---------------------------------------------------------------- save
    def _render_save_summary(self) -> None:
        draft = self._draft
        if draft is None:
            return
        counts = {"accept": 0, "modify": 0, "reject": 0, "exclude": 0}
        for decision in self._decisions.values():
            counts[decision.decision] = counts.get(decision.decision, 0) + 1
        kept = [
            a.action
            for a in draft.actions
            if (decision := self._decisions.get(a.action.anchor_id)) is not None
            and decision.decision in ("accept", "modify")
        ]
        accepted_ids = {a.id for a in kept}
        products = [p for p in draft.data_products if p.produced_by in accepted_ids]
        self._save_summary.setText(
            f"将写入 {len(kept)} 个动作 · {len(products)} 个数据产物"
        )
        self._save_summary.setToolTip(
            f"接受 {counts['accept']} · 修改 {counts['modify']} · "
            f"拒绝 {counts['reject']} · 排除 {counts['exclude']}"
        )
        self._save_result.setText("")
        self._refresh_actions()

    def _save(self, *, activate: bool) -> None:
        if self._draft is None:
            return
        if activate and not _confirm_activation(self, self._device_id):
            return
        self._save_draft_btn.setEnabled(False)
        self._save_activate_btn.setEnabled(False)
        try:
            saved = self._facade.save_capability_draft(self._draft, dict(self._decisions))
            self.saved = saved
            result = saved
            if activate:
                result = self._facade.activate_capability(self._device_id)
                self.activated = result
        except (CapabilityError, ValueError) as exc:
            issues = getattr(exc, "issues", None)
            detail = "；".join(issues) if issues else str(exc)
            self._save_result.setStyleSheet(f"color: {DANGER};")
            self._save_result.setText(f"未保存：{detail}")
            self._refresh_actions()
            return
        self._save_result.setStyleSheet(f"color: {SUCCESS};")
        self._save_result.setText(
            f"已写入 {result.instrument_id}：lifecycle={result.lifecycle}，"
            f"revision={result.revision}\n"
            "共享 CapabilityStore 已重新加载，MCP 工具面立即可见。"
            + ("\n激活是人工确认，不代表系统已自动完成 3 次回归。" if activate else "")
        )
        self._refresh_actions()


class CapabilityDetailDialog(QDialog):
    """只读展示一份能力描述；draft 可在此人工确认后激活。"""

    def __init__(
        self,
        facade: RuntimeFacade,
        device_id: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._facade = facade
        self._device_id = device_id
        self.activated: InstrumentCapability | None = None
        self.setWindowTitle(f"能力详情 · {device_id}")
        self.resize(880, 620)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)
        head = QHBoxLayout()
        self._pill = StatusPill("")
        self._pill.setCursor(Qt.CursorShape.ArrowCursor)
        head.addWidget(self._pill)
        self._meta = QLabel("")
        self._meta.setObjectName("PageHint")
        self._meta.setWordWrap(True)
        self._meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        head.addWidget(self._meta, 1)
        root.addLayout(head)
        actions_title = QLabel("动作")
        actions_title.setObjectName("PageHint")
        root.addWidget(actions_title)
        self._actions = QTableWidget(0, 7)
        self._actions.setHorizontalHeaderLabels(
            ("动作", "锚点", "类型", "风险", "需确认", "参数", "验证次数")
        )
        configure_data_table(self._actions, row_height=32, stretch_last=True)
        self._actions.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        root.addWidget(self._actions, 3)
        products_title = QLabel("数据产物")
        products_title.setObjectName("PageHint")
        root.addWidget(products_title)
        self._products = QTableWidget(0, 4)
        self._products.setHorizontalHeaderLabels(("产物", "格式", "由动作产生", "parser"))
        configure_data_table(self._products, row_height=30, stretch_last=True)
        self._products.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        root.addWidget(self._products, 1)
        self._extra = QLabel("")
        self._extra.setObjectName("PageHint")
        self._extra.setWordWrap(True)
        root.addWidget(self._extra)
        row = QHBoxLayout()
        row.addStretch(1)
        self._activate_btn = QPushButton("激活")
        self._activate_btn.clicked.connect(self._activate)
        row.addWidget(self._activate_btn)
        close = QPushButton("关闭")
        close.setObjectName("Secondary")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        root.addLayout(row)
        self.reload()

    def reload(self) -> None:
        store = self._facade.capabilities
        capability = store.get(self._device_id) if store is not None else None
        if capability is None:
            _lifecycle_pill(self._pill, None)
            self._pill.setText("未编写")
            self._meta.setText("该设备还没有能力描述。请在「设备接入与校准」里运行能力访谈。")
            self._actions.setRowCount(0)
            self._products.setRowCount(0)
            self._extra.setText("")
            self._activate_btn.setEnabled(False)
            return
        _lifecycle_pill(self._pill, capability.lifecycle)
        info = (
            capability.instrument.model_dump(exclude_none=True)
            if capability.instrument is not None
            else {}
        )
        self._meta.setText(
            f"{capability.display_name or capability.instrument_id}\n"
            f"revision: {capability.revision or '-'}\n"
            f"仪器: {format_instrument_info(info)}"
        )
        self._actions.setRowCount(len(capability.actions))
        for row_index, action in enumerate(capability.actions):
            values = (
                action.id,
                action.anchor_id,
                action.kind,
                action.risk_class,
                "是" if action.requires_confirmation else "否",
                _parameter_summary(action.model_dump(mode="json")) or "-",
                str(action.evidence.validated_runs),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if column == 3 and action.risk_class == "R2":
                    item.setForeground(QColor(WARNING))
                self._actions.setItem(row_index, column, item)
        self._products.setRowCount(len(capability.data_products))
        for row_index, product in enumerate(capability.data_products):
            values = (product.id, product.format, product.produced_by, product.parser or "-")
            for column, value in enumerate(values):
                self._products.setItem(row_index, column, QTableWidgetItem(str(value)))
        excluded = capability.safety.excluded_actions if capability.safety else []
        self._extra.setText(
            ("排除在自主集之外：" + "、".join(excluded) if excluded else "没有显式排除的动作")
            + "\n验证次数来自 ActionEvidence.validated_runs，当前没有运行器自动累加。"
        )
        self._activate_btn.setEnabled(capability.lifecycle == "draft")

    def _activate(self) -> None:
        if not _confirm_activation(self, self._device_id):
            return
        try:
            self.activated = self._facade.activate_capability(self._device_id)
        except (CapabilityError, ValueError) as exc:
            issues = getattr(exc, "issues", None)
            QMessageBox.warning(self, "激活失败", "；".join(issues) if issues else str(exc))
            return
        self.reload()
        QMessageBox.information(
            self,
            "已激活",
            f"lifecycle=active\nrevision={self.activated.revision}\n\n"
            "MCP 工具面已可见。激活是人工确认，不代表系统已自动完成 3 次回归。",
        )


def format_instrument_info(info: dict[str, Any]) -> str:
    """把 ``InstrumentInfo`` 渲染成可读的一行（而不是原始 JSON）。"""

    labels = {
        "vendor": "厂商",
        "model": "型号",
        "serial": "序列号",
        "software": "上位机",
        "software_version": "上位机版本",
        "firmware": "固件",
        "category": "类别",
    }
    parts: list[str] = []
    for key, value in info.items():
        if value in (None, "", [], {}):
            continue
        if isinstance(value, dict):
            inner = format_instrument_info(value)
            if inner != "-":
                parts.append(f"{labels.get(key, key)}（{inner}）")
            continue
        parts.append(f"{labels.get(key, key)}: {value}")
    return "、".join(parts) if parts else "-"
