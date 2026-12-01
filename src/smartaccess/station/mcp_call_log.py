"""Unified MCP 调用记录：只记元数据，不记内容。

ScienceDiscovery 每调用一次 SA 工具都经过 ``mcp_server._envelope()``。这里把
「何时、哪个工具、成功与否、错误码、耗时、trace_id」记下来，给桌面端「AI 接管」面板看。

约束：

- 不记录请求体、响应体、token、grant 等任何业务内容，一行记录里只有元数据；
- 内存环形缓冲（默认 200 条）供 UI 读取最近 N 条，启动时从文件尾部回填；
- 同步追加到 ``<workspace>/station/mcp_calls.jsonl``，超过大小阈值轮转为 ``.jsonl.1``；
- 读取时跳过损坏行；写入加锁，MCP 线程与 UI 线程可并发。
"""

from __future__ import annotations

import json
import logging
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

LOG_FILENAME = "mcp_calls.jsonl"
DEFAULT_CAPACITY = 200
DEFAULT_MAX_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class McpCallRecord:
    """一次工具调用的元数据。"""

    timestamp: str
    tool: str
    ok: bool
    trace_id: str
    duration_ms: int
    error_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Any) -> "McpCallRecord | None":
        """从 JSON 对象恢复记录；形状不对时返回 None。"""

        if not isinstance(payload, dict):
            return None
        try:
            return cls(
                timestamp=str(payload["timestamp"]),
                tool=str(payload["tool"]),
                ok=bool(payload["ok"]),
                trace_id=str(payload["trace_id"]),
                duration_ms=int(payload.get("duration_ms") or 0),
                error_code=(
                    str(payload["error_code"])
                    if payload.get("error_code") is not None
                    else None
                ),
            )
        except (KeyError, TypeError, ValueError):
            return None


class McpCallLog:
    """工具调用元数据的环形缓冲 + JSONL 追加日志。"""

    def __init__(
        self,
        workspace_dir: str | Path,
        *,
        capacity: int = DEFAULT_CAPACITY,
        max_bytes: int = DEFAULT_MAX_BYTES,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化调用日志。

        Args:
            workspace_dir: 工作区目录；日志落在 ``<workspace>/station/mcp_calls.jsonl``。
            capacity: 内存环形缓冲容量。
            max_bytes: 单个文件超过该大小后轮转。
            clock: 可注入的当前时间（测试用）。
        """

        self._path = Path(workspace_dir) / "station" / LOG_FILENAME
        self._capacity = max(1, int(capacity))
        self._max_bytes = max(1024, int(max_bytes))
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._records: deque[McpCallRecord] = deque(maxlen=self._capacity)
        self._load_tail()

    @property
    def path(self) -> Path:
        """返回 JSONL 文件路径。"""

        return self._path

    @property
    def rotated_path(self) -> Path:
        """返回轮转后的上一份日志路径。"""

        return self._path.with_name(self._path.name + ".1")

    def record(
        self,
        *,
        tool: str,
        ok: bool,
        trace_id: str,
        duration_ms: float,
        error_code: str | None = None,
    ) -> McpCallRecord:
        """记录一次调用并追加到磁盘。

        Args:
            tool: 工具名。
            ok: 是否成功。
            trace_id: 信封里的 trace_id。
            duration_ms: 耗时（毫秒）。
            error_code: 失败时的错误码。

        Returns:
            已记录的条目。
        """

        item = McpCallRecord(
            timestamp=self._clock().isoformat(),
            tool=str(tool),
            ok=bool(ok),
            trace_id=str(trace_id),
            duration_ms=max(0, int(duration_ms)),
            error_code=error_code,
        )
        line = json.dumps(item.to_dict(), ensure_ascii=False) + "\n"
        with self._lock:
            self._records.append(item)
            self._append_locked(line)
        return item

    def recent(self, limit: int = 10) -> list[McpCallRecord]:
        """返回最近的调用，newest 在前。"""

        if limit <= 0:
            return []
        with self._lock:
            items = list(self._records)
        return list(reversed(items[-limit:]))

    def all(self) -> list[McpCallRecord]:
        """返回内存中的全部记录，oldest 在前。"""

        with self._lock:
            return list(self._records)

    def _append_locked(self, line: str) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if (
                self._path.exists()
                and self._path.stat().st_size >= self._max_bytes
            ):
                rotated = self.rotated_path
                rotated.unlink(missing_ok=True)
                self._path.replace(rotated)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError as exc:  # noqa: PERF203 - 记录失败不能影响工具调用
            logger.warning("MCP 调用日志写入失败: %s", exc)

    def _load_tail(self) -> None:
        """从文件尾部回填环形缓冲，损坏行跳过。"""

        if not self._path.is_file():
            return
        try:
            lines = self._path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            logger.warning("MCP 调用日志读取失败: %s", exc)
            return
        for line in lines[-self._capacity :]:
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            item = McpCallRecord.from_dict(payload)
            if item is not None:
                self._records.append(item)
