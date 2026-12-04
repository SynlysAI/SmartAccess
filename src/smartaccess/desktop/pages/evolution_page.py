"""进化页：左侧提案列表 + 右侧评审工作区。

所有状态判断、指标格式化与生命周期推断都在 ``EvolutionViewModel``；页面只负责排版、
交互与人工确认。页面内没有 RSI 智能，也没有 AI 生成文字。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from smartaccess.desktop.viewmodels.evolution_vm import (
    EvolutionViewModel,
    humanize_lifecycle_error,
)
from smartaccess.desktop.widgets.background_worker import BackgroundTask
from smartaccess.desktop.widgets.evolution.detail_panel import DetailPanel
from smartaccess.desktop.widgets.evolution.dialogs import (
    ConfirmDialog,
    ReasonDialog,
    Toast,
)
from smartaccess.desktop.widgets.evolution.proposal_list import ProposalListPanel
from smartaccess.desktop.widgets.status_pill import StatusPill
from smartaccess.runtime.application.facade import RuntimeFacade
from smartaccess.runtime.evolution.lifecycle import LifecycleError


class EvolutionPage(QWidget):
    """Edge Evolution Runtime 的桌面入口。"""

    def __init__(self, facade: RuntimeFacade, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._vm = EvolutionViewModel(facade, self)
        self._vm.changed.connect(self.refresh)
        self._task: BackgroundTask | None = None
        self._selected: str | None = None
        self._filter = "all"
        self._shutdown = False
        self._narrow_splitter: bool | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addLayout(self._build_header())

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.setChildrenCollapsible(False)
        self._list = ProposalListPanel(self._splitter)
        self._list.filter_changed.connect(self._on_filter)
        self._list.proposal_selected.connect(self._on_select)
        self._detail = DetailPanel(self._vm, self._splitter)
        self._detail.primary_clicked.connect(self._on_primary)
        self._detail.reject_requested.connect(self._on_reject)
        self._detail.evaluate_requested.connect(self._on_evaluate)
        self._detail.open_evaluation_requested.connect(self._on_open_evaluation)
        self._splitter.addWidget(self._list)
        self._splitter.addWidget(self._detail)
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([320, 1000])
        root.addWidget(self._splitter, 1)

        self._toast = Toast(self)
        self.refresh()

    # ------------------------------------------------------------------ build
    def _build_header(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        layout.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("进化")
        title.setObjectName("PageTitle")
        titles.addWidget(title)
        subtitle = QLabel("审核改进提案，确认后灰度生效")
        subtitle.setObjectName("PageHint")
        titles.addWidget(subtitle)
        layout.addLayout(titles)
        layout.addStretch(1)
        self._rollout_pill = StatusPill("")
        self._rollout_pill.setVisible(False)
        self._rollout_pill.clicked.connect(self._on_rollout_banner)
        layout.addWidget(self._rollout_pill)
        self._refresh_btn = QPushButton("刷新")
        self._refresh_btn.setObjectName("Secondary")
        self._refresh_btn.clicked.connect(self.refresh)
        layout.addWidget(self._refresh_btn)
        return layout

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        all_rows = self._vm.proposals()
        rows = self._vm.proposal_rows(self._filter)
        ids = {row.proposal_id for row in rows}
        if self._selected not in ids:
            self._selected = rows[0].proposal_id if rows else None
        self._list.set_rows(rows, self._selected, total=len(all_rows))
        if not rows:
            if not all_rows:
                self._detail.show_empty(
                    "还没有可评审的提案",
                    "ScienceDiscovery 会基于本站评测用例与失败归因提交改进提案；"
                    "这里负责校验、评测、审批、灰度与回滚。",
                )
                self._detail._empty.set_action("刷新", self.refresh, primary=False)
            else:
                self._detail.show_empty(
                    "没有符合筛选条件的提案",
                    "换一个筛选条件，或清除筛选查看全部提案。",
                )
                self._detail._empty.set_action("清除筛选", self._list.clear_filter, primary=False)
        self._refresh_rollout_banner()

    def _refresh_rollout_banner(self) -> None:
        banner = self._vm.rollout_banner()
        if banner is None:
            self._rollout_pill.setVisible(False)
            return
        self._rollout_pill.setVisible(True)
        self._rollout_pill.set_state(banner.text, banner.kind)
        self._rollout_pill.setToolTip("点击查看正在灰度 / 已转正 / 已回滚的提案")

    def _on_filter(self, key: str) -> None:
        self._filter = key
        self.refresh()

    def _on_select(self, proposal_id: str) -> None:
        self._selected = proposal_id
        self._load_detail(proposal_id)

    def _load_detail(self, proposal_id: str) -> None:
        detail = self._vm.detail(proposal_id)
        if detail is None:
            self._detail.show_empty("提案不存在或已被移除", "请刷新列表后重试。")
            return
        self._detail.set_detail(detail)

    def _on_rollout_banner(self) -> None:
        banner = self._vm.rollout_banner()
        if banner is None or not banner.proposal_id:
            return
        if self._filter != "all":
            self._filter = "all"
            self._list.set_filter("all")
        self._list.select_proposal(banner.proposal_id)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_splitter"):
            narrow = self.width() < 760
            if narrow != self._narrow_splitter:
                self._narrow_splitter = narrow
                left = 260 if narrow else 320
                self._splitter.setSizes([left, max(300, self.width() - left - 48)])
        if hasattr(self, "_toast"):
            self._toast.reposition()

    # ------------------------------------------------------------------ actions
    def _on_primary(self) -> None:
        detail = self._detail.detail()
        if not detail:
            return
        action = self._vm.primary_action(detail)
        if not action.enabled or action.target is None:
            return
        reason = ""
        if action.needs_reason:
            reason = self._ask_reason(action.target)
            if not reason:
                return
        message, title, confirm_text = self._confirm_copy(action.target, detail)
        if not ConfirmDialog(
            title,
            message,
            self,
            detail=self._risk_detail(detail),
            high_risk=action.confirm_high_risk,
            confirm_text=confirm_text,
        ).exec():
            return
        self._transition(action.target, reason=reason, confirmed=action.confirm_high_risk)

    def _on_reject(self) -> None:
        reason = self._ask_reason("rejected")
        if not reason:
            return
        if not ConfirmDialog(
            "确认拒绝？",
            "拒绝后提案终止，不可复活；需要重试时请提交新的 proposal_id。",
            self,
            confirm_text="确认拒绝",
        ).exec():
            return
        self._transition("rejected", reason=reason)

    def _on_evaluate(self) -> None:
        if not self._selected:
            return
        if not ConfirmDialog(
            "重新评测？",
            "将重新执行离线评测，并更新评测结果。评测历史会保留。",
            self,
            confirm_text="开始评测",
        ).exec():
            return
        proposal_id = self._selected
        self._run(
            lambda: self._vm.evaluate(proposal_id),
            self._on_evaluated,
            busy_text="评测中…",
        )

    def _on_evaluated(self, result: dict[str, Any]) -> None:
        self.refresh()
        decision = str(result.get("decision") or "")
        status = str(result.get("status") or "")
        if status == "failed":
            self._toast.show_message("评测失败 · 请查看错误信息", "error")
        elif status == "superseded":
            self._toast.show_message("评测已取代 · 基线已更新", "warning")
        elif status == "not_applicable":
            self._toast.show_message("当前状态不需要评测", "info")
        elif decision == "PASS":
            self._toast.show_message("评测完成 · 通过")
        elif decision == "FAIL":
            self._toast.show_message("评测完成 · 不通过", "error")
        elif decision == "REQUIRES_HUMAN_REVIEW":
            self._toast.show_message("评测完成 · 需人工判断", "warning")
        elif decision == "INSUFFICIENT_EVIDENCE":
            self._toast.show_message("评测完成 · 证据不足", "warning")
        else:
            self._toast.show_message("评测完成", "info")

    def _on_open_evaluation(self) -> None:
        evaluation = (self._detail.detail() or {}).get("evaluation") or {}
        path = evaluation.get("path") if evaluation else None
        if path and Path(path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
        else:
            self._toast.show_message("评测文件不存在或已被移动", "warning")

    def _ask_reason(self, target: str) -> str:
        copy = {
            "validated": (
                "人工放行理由",
                "样本不足或结论不明确，需要人工判断。理由会写入审计；提案仍需批准后才能进入灰度。",
                "确认放行",
            ),
            "rolled_back": (
                "回滚原因",
                "回滚会把基线写回正式配置；原因写入审计。",
                "确认回滚",
            ),
            "rejected": (
                "拒绝原因",
                "拒绝后提案终止，不可复活；原因写入审计。",
                "确认拒绝",
            ),
        }.get(target, ("理由", "理由会写入审计。", "确认"))
        dialog = ReasonDialog(copy[0], copy[1], self, confirm_text=copy[2])
        if dialog.exec() != ReasonDialog.DialogCode.Accepted:
            return ""
        return dialog.reason()

    @staticmethod
    def _confirm_copy(target: str, detail: dict[str, Any]) -> tuple[str, str, str]:
        if target == "validated":
            if str((detail.get("evaluation") or {}).get("decision")) == "REQUIRES_HUMAN_REVIEW":
                return (
                    "你正在以人工判断放行该提案；理由会写入审计。提案仍需批准后才能进入灰度。",
                    "确认人工放行？",
                    "确认人工放行",
                )
            return (
                (
                    "评测通过仅表示你确认离线评测结论，提案仍处于「待批准」，不会写入正式配置。"
                    "下一步需要人工批准。"
                ),
                "确认评测结果？",
                "确认标记通过",
            )
        if target == "approved":
            return (
                "批准后提案进入「待灰度」，仍不会直接生效。开始灰度后候选才会写入正式配置。",
                "批准这条提案？",
                "确认批准",
            )
        if target == "canary":
            if str((detail.get("proposal") or {}).get("artifact_type") or "") == "parser":
                return (
                    (
                        "候选会装成下一个 patch 版本并立即成为正式版本，随后用基线版本的 golden 集"
                        "离线复算；全部通过即生效，任一失败会自动退役候选并回到基线。不等待真实流量。"
                    ),
                    "激活并校验？",
                    "开始灰度",
                )
            return (
                (
                    "候选将写入正式配置，接下来 5 次真实运行会被监控。任一回滚触发"
                    "（成功率下降 10pp、未授权 R2+ 动作、证据不完整）将自动恢复基线。"
                ),
                "开始灰度？",
                "开始灰度",
            )
        if target == "rolled_back":
            return (
                "将把基线写回正式配置，并记录回滚原因。",
                "确认回滚？",
                "确认回滚",
            )
        return ("继续？", "确认", "确认")

    @staticmethod
    def _risk_detail(detail: dict[str, Any]) -> str:
        risk = str(detail.get("effective_risk_level") or "R1")
        if risk in {"R2", "R3"}:
            return f"有效风险 {risk}（{'中风险' if risk == 'R2' else '高风险'}）：批准前需二次确认。"
        return ""

    def _transition(self, target: str, *, reason: str = "", confirmed: bool = False) -> None:
        pid = self._selected
        if not pid:
            return

        def task():
            try:
                return self._vm.transition(pid, target, reason=reason, confirmed_high_risk=confirmed)
            except LifecycleError as exc:
                raise RuntimeError(humanize_lifecycle_error(exc.code, str(exc))) from exc

        self._run(task, lambda _result: self._on_transitioned(target), busy_text="提交中…")

    def _on_transitioned(self, target: str) -> None:
        self.refresh()
        messages = {
            "validated": ("已确认评测通过 · 提案进入待批准", "ok"),
            "approved": ("已批准 · 提案进入待灰度", "ok"),
            "canary": ("已开始灰度 · 候选已写入正式配置", "ok"),
            "rolled_back": ("已回滚 · 基线已恢复", "error"),
            "rejected": ("已拒绝 · 提案终止", "error"),
        }
        text, kind = messages.get(target, ("操作已完成", "info"))
        self._toast.show_message(text, kind)

    # ------------------------------------------------------------------ tasks
    def _run(self, task: Callable[[], Any], on_done: Callable[[Any], None], *, busy_text: str) -> None:
        if self._task is not None and self._task.isRunning():
            self._toast.show_message("上一个操作还在执行，请稍候", "warning")
            return
        self._detail.set_busy(True, busy_text)
        self._task = BackgroundTask(task, self)
        def _done(result: Any) -> None:
            self._detail.set_busy(False)
            on_done(result)

        self._task.done.connect(_done)
        self._task.error.connect(self._on_task_error)
        self._task.start()

    def _on_task_error(self, message: str) -> None:
        self._detail.set_busy(False)
        self.refresh()
        self._toast.show_message(message, "error")
        QMessageBox.warning(self, "操作未完成", message)

    def shutdown(self) -> None:
        if self._shutdown:
            return
        self._shutdown = True
        self._vm.close()

    def closeEvent(self, event) -> None:
        self.shutdown()
        super().closeEvent(event)
