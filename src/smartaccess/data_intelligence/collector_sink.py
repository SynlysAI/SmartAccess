"""数据采集监听器 → 数据资产自动入库。

文件在监听目录里稳定下来（watchdog settle）之后，除了进上传队列，还进数据资产账本：

- ``asset_id`` 由 ``(collector_id, watcher_name, relative_path, 内容哈希)`` 决定：
  同路径同内容重复扫描不产生新资产；内容变了才是新资产，旧资产原样保留；
- ``instrument_id`` 取采集记录的 ``device_id``——采集站点就是设备接入页里保存的仪器 ID；
- 平台任务 run_id 写进 ``experiment_id``；采集器 / 监听器 / 数据分类写进 ``source``。

任何失败只记日志、计数，**绝不影响上传队列**。
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any

from smartaccess.data_intelligence.manifest import DataAssetError, collected_asset_id
from smartaccess.data_collection.models import FileAssetRecord

if TYPE_CHECKING:  # pragma: no cover - 仅用于类型标注
    from smartaccess.data_intelligence.service import DataIntelligenceService, IngestResult


class CollectionAssetIngester:
    """把采集记录变成数据资产；作为 ``CollectorFileWatcher`` 的 ``asset_sink``。"""

    def __init__(self, service: "DataIntelligenceService", *, logger: logging.Logger | None = None) -> None:
        self._service = service
        self._logger = logger or logging.getLogger(__name__)
        self._lock = threading.Lock()
        self._created = 0
        self._reused = 0
        self._failed = 0
        self._last_error: str | None = None

    @property
    def stats(self) -> dict[str, Any]:
        """返回启动以来的入库计数。"""

        with self._lock:
            return {
                "created": self._created,
                "reused": self._reused,
                "failed": self._failed,
                "last_error": self._last_error,
            }

    def ingest_record(self, record: FileAssetRecord) -> "IngestResult | None":
        """把一条采集记录入库；失败返回 None 并记录原因。"""

        try:
            result = self._service.ingest_file(
                record.file_path,
                instrument_id=record.device_id,
                experiment_id=record.metadata.get("device_run_id") or None,
                relative_path=record.relative_path,
                asset_id=collected_asset_id(
                    record.collector_id,
                    record.watcher_name,
                    record.relative_path,
                    record.file_hash,
                ),
                collector_id=record.collector_id,
                watcher_name=record.watcher_name,
                data_type=record.data_type,
            )
        except (DataAssetError, OSError, ValueError) as exc:
            with self._lock:
                self._failed += 1
                self._last_error = f"{getattr(exc, 'code', type(exc).__name__)}: {exc}"
            self._logger.warning(
                "采集文件未入账 watcher=%s path=%s error=%s",
                record.watcher_name,
                record.file_path,
                exc,
            )
            return None
        with self._lock:
            if result.created:
                self._created += 1
            else:
                self._reused += 1
        return result

    def __call__(self, record: FileAssetRecord) -> "IngestResult | None":
        return self.ingest_record(record)
