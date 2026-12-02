"""Proposal 落盘：write-once、可审计、按 proposal_id 寻址。

```text
<workspace>/evolution/proposals/<proposal_id>/
├── proposal.json     # 原始提案 + content_hash（幂等比对用）
└── validation.json   # intake 结论：status / 12 项 check / issues / target_revision
```

两个文件都只写一次：提案是不可变输入，结论是不可变事实。后续状态迁移（M3-6）
以追加的审计记录表达，不覆盖这里的内容。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROPOSAL_FILE = "proposal.json"
VALIDATION_FILE = "validation.json"
STORE_SCHEMA_VERSION = 1
_PROPOSAL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class ProposalStoreError(Exception):
    """存储层错误（目录不可写、文件损坏等）。"""


@dataclass(frozen=True, slots=True)
class StoredProposal:
    """一条已落盘提案及其 intake 结论。"""

    proposal_id: str
    proposal: dict[str, Any]
    validation: dict[str, Any]
    directory: Path

    @property
    def content_hash(self) -> str:
        return str(self.proposal.get("content_hash") or "")

    @property
    def status(self) -> str:
        return str(self.validation.get("status") or "")


class ProposalStore:
    """write-once 的提案存储。"""

    def __init__(self, workspace_dir: str | Path) -> None:
        self._workspace = Path(workspace_dir)
        self.root = self._workspace / "evolution" / "proposals"

    @property
    def workspace_dir(self) -> Path:
        """提案存储所属的工作区目录。"""

        return self._workspace

    def directory(self, proposal_id: str) -> Path:
        """返回提案目录；ID 形状不合法直接拒绝，杜绝路径穿越。"""

        if not _PROPOSAL_ID.match(proposal_id or ""):
            raise ProposalStoreError(f"invalid proposal_id: {proposal_id!r}")
        return self.root / proposal_id

    def exists(self, proposal_id: str) -> bool:
        """提案是否已落盘（两个文件都在才算）。"""

        directory = self.directory(proposal_id)
        return (directory / PROPOSAL_FILE).is_file() and (directory / VALIDATION_FILE).is_file()

    def load(self, proposal_id: str) -> StoredProposal | None:
        """读取已落盘提案；不存在返回 None，文件损坏抛 ``ProposalStoreError``。"""

        directory = self.directory(proposal_id)
        proposal_path = directory / PROPOSAL_FILE
        validation_path = directory / VALIDATION_FILE
        if not proposal_path.is_file() or not validation_path.is_file():
            return None
        try:
            proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
            validation = json.loads(validation_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ProposalStoreError(f"stored proposal '{proposal_id}' is unreadable: {exc}") from exc
        if not isinstance(proposal, dict) or not isinstance(validation, dict):
            raise ProposalStoreError(f"stored proposal '{proposal_id}' is not a JSON object")
        return StoredProposal(
            proposal_id=proposal_id,
            proposal=proposal,
            validation=validation,
            directory=directory,
        )

    def save(
        self,
        proposal_id: str,
        proposal_record: dict[str, Any],
        validation_record: dict[str, Any],
    ) -> Path:
        """首次写入提案与结论；目录已存在视为重复提交。"""

        directory = self.directory(proposal_id)
        try:
            directory.mkdir(parents=True, exist_ok=False)
        except FileExistsError as exc:
            raise ProposalStoreError(f"proposal '{proposal_id}' already stored") from exc
        except OSError as exc:
            raise ProposalStoreError(f"cannot create proposal directory: {exc}") from exc
        try:
            self._write_once(directory / PROPOSAL_FILE, proposal_record)
            self._write_once(directory / VALIDATION_FILE, validation_record)
        except OSError as exc:
            raise ProposalStoreError(f"cannot persist proposal '{proposal_id}': {exc}") from exc
        return directory

    def list(self) -> list[StoredProposal]:
        """列出全部已落盘提案，按 proposal_id 排序。"""

        if not self.root.is_dir():
            return []
        items: list[StoredProposal] = []
        for directory in self._iter_dirs():
            proposal_id = directory.name
            if not _PROPOSAL_ID.match(proposal_id):
                continue
            try:
                stored = self.load(proposal_id)
            except ProposalStoreError:
                continue
            if stored is not None:
                items.append(stored)
        return sorted(items, key=lambda item: item.proposal_id)

    def _iter_dirs(self) -> Iterator[Path]:
        for entry in sorted(self.root.iterdir()):
            if entry.is_dir():
                yield entry

    @staticmethod
    def _write_once(path: Path, payload: dict[str, Any]) -> None:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
            handle.write("\n")

