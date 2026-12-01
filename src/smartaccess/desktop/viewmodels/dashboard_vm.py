"""运行概览视图模型。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import pyqtSignal

from smartaccess.desktop.viewmodels.base import EventRelay, ViewModel
from smartaccess.eval.baseline import BaselineCollection, collect_baseline
from smartaccess.eval.runner import CASES_DIR, EvalResult, iter_case_paths, run_all_cases
from smartaccess.runtime.application.workspace_service import DashboardProjection

EVAL_HINT = "离线评测 · 结构校验 + 脚本化 OCR 的 stub 运行，不代表真实仪器能力"


class DashboardViewModel(ViewModel):
    """概览页和运行时门面之间的适配层。"""

    changed = pyqtSignal()

    def __init__(self, facade, parent=None) -> None:
        """初始化概览视图模型。"""

        super().__init__(facade, parent)
        self._relay = EventRelay(facade, self)
        self._relay.event_received.connect(lambda _event: self.changed.emit())

    def close(self) -> None:
        """释放事件订阅。"""

        self._relay.close()

    def dashboard(self) -> DashboardProjection:
        """返回工作区概览投影。"""

        return self._facade.dashboard()

    # ------------------------------------------------------------ 离线评测
    @property
    def baseline_dir(self) -> Path:
        """离线评测基线目录：``<workspace>/rsi/baseline/<instrument_id>/baseline.json``。"""

        return self._facade.workspace_dir() / "rsi" / "baseline"

    def case_count(self) -> int:
        """返回 eval case 数量。"""

        return len(list(iter_case_paths()))

    def run_eval_all(self) -> list[EvalResult]:
        """运行全部 case 各一次；在后台线程调用。"""

        return run_all_cases()

    def collect_baseline(self, repeat: int = 5) -> BaselineCollection:
        """每个 case 重复运行并按 case 所属配置的设备分组写基线；在后台线程调用。"""

        return collect_baseline(
            iter_case_paths(),
            repeat=repeat,
            output_dir=self.baseline_dir,
        )

    def baselines(self) -> list[dict]:
        """读取工作区已有的离线评测基线（按设备分组）。"""

        items: list[dict] = []
        for path in sorted(self.baseline_dir.glob("*/baseline.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(payload, dict):
                payload["_path"] = str(path)
                items.append(payload)
        return items

    @staticmethod
    def format_baseline(payload: dict) -> str:
        """把一份基线渲染成一行摘要。"""

        cases = payload.get("cases") or {}
        created = str(payload.get("created_at") or "")
        try:
            created = datetime.fromisoformat(created).astimezone().strftime("%m-%d %H:%M")
        except ValueError:
            created = created[:16]
        stable = "稳定" if payload.get("stable") else "不稳定"
        return (
            f"{payload.get('instrument_id') or '-'} · {payload.get('repeat') or '-'} 次 · "
            f"{len(cases)} 个场景 · {stable} · {created}"
        )
