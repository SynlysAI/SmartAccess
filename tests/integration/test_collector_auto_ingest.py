"""数据采集监听器落盘后自动入账：监听器 / 控制器 / 视图模型三条路径。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.data_collection.config import (
    CollectionConfig,
    CollectorIdentity,
    QueueConfig,
    ServerConfig,
    WatcherConfig,
)
from smartaccess.data_collection.controller import CollectionController
from smartaccess.data_collection.queue import SQLiteUploadQueue
from smartaccess.data_collection.watcher import CollectorFileWatcher
from smartaccess.data_intelligence.collector_sink import CollectionAssetIngester
from smartaccess.data_intelligence.service import DataIntelligenceService
from smartaccess.shared.config.settings import AppSettings

SPECTRUM_CSV = (
    "# Sample: S-1\n"
    "Raman Shift,Intensity\n"
    "100,10\n"
    "300,520\n"
    "500,12\n"
).encode("utf-8")


@pytest.fixture
def service(tmp_path: Path) -> DataIntelligenceService:
    return DataIntelligenceService(tmp_path)


def _wait_for_manifest(service, count: int, timeout: float = 10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        manifests = service.list_manifests()
        if len(manifests) >= count:
            return manifests
        time.sleep(0.05)
    raise AssertionError(f"expected {count} manifest(s), got {len(service.list_manifests())}")


def test_watcher_offers_settled_files_to_the_sink(service, tmp_path: Path) -> None:
    watch_dir = tmp_path / "results"
    watch_dir.mkdir()
    (watch_dir / "a.csv").write_bytes(SPECTRUM_CSV)
    (watch_dir / "notes.txt").write_text("ignored by pattern", "utf-8")
    queue = SQLiteUploadQueue(tmp_path / "queue.sqlite3")
    watcher = CollectorFileWatcher(
        CollectorIdentity(collector_id="pc-collector", device_id="pc-workstation"),
        WatcherConfig(
            name="results",
            type="file",
            path=watch_dir,
            patterns=["*.csv"],
            data_type="result_data",
            settle_seconds=0,
            site="inst-01",
        ),
        queue,
        asset_sink=CollectionAssetIngester(service),
    )

    assert watcher.upload_existing() == 1
    manifests = service.list_manifests("inst-01")
    assert len(manifests) == 1
    assert manifests[0].raw.original_name == "a.csv"
    assert manifests[0].source is not None and manifests[0].source.watcher_name == "results"
    assert queue.count_by_status().get("pending", 0) == 1

    # 事件路径：新文件落盘 → settle → 入队 → 入账
    (watch_dir / "b.csv").write_bytes(SPECTRUM_CSV)
    watcher.handle_event(watch_dir / "b.csv", is_directory=False, is_update=False)
    manifests = _wait_for_manifest(service, 2)
    assert {item.raw.original_name for item in manifests} == {"a.csv", "b.csv"}
    # 再扫一遍：幂等
    assert watcher.upload_existing() == 2
    assert len(service.list_manifests()) == 2


def test_sink_errors_do_not_break_the_upload_queue(service, tmp_path: Path) -> None:
    watch_dir = tmp_path / "results"
    watch_dir.mkdir()
    (watch_dir / "a.csv").write_bytes(SPECTRUM_CSV)
    queue = SQLiteUploadQueue(tmp_path / "queue.sqlite3")

    def boom(_record) -> None:
        raise RuntimeError("sink exploded")

    watcher = CollectorFileWatcher(
        CollectorIdentity(collector_id="pc-collector", device_id="pc-workstation"),
        WatcherConfig(
            name="results", type="file", path=watch_dir, patterns=["*.csv"], settle_seconds=0
        ),
        queue,
        asset_sink=boom,
    )
    assert watcher.upload_existing() == 1
    assert queue.count_by_status().get("pending", 0) == 1
    assert service.list_manifests() == []


def test_controller_and_view_model_wire_the_sink(tmp_path: Path) -> None:
    facade = build_runtime_facade(AppSettings(workspace_dir=tmp_path, ocr_mode="stub"))
    service = facade.data_intelligence
    watch_dir = tmp_path / "results"
    watch_dir.mkdir()
    (watch_dir / "run1.csv").write_bytes(SPECTRUM_CSV)
    config = CollectionConfig(
        collector=CollectorIdentity(collector_id="pc-collector", device_id="pc-workstation"),
        server=ServerConfig(base_url="http://127.0.0.1:9", api_token="test-token", timeout_seconds=1),
        queue=QueueConfig(
            sqlite_path=tmp_path / "queue.sqlite3",
            retry_interval_seconds=3600,
            max_retry_count=1,
        ),
        watchers=[
            WatcherConfig(
                name="results",
                type="file",
                path=watch_dir,
                patterns=["*.csv"],
                data_type="result_data",
                settle_seconds=0,
                site="inst-01",
            )
        ],
    )
    controller = CollectionController(asset_sink=CollectionAssetIngester(service))
    try:
        controller.start(config, upload_existing=True, force_upload_existing=False)
        manifests = _wait_for_manifest(service, 1)
        assert manifests[0].instrument_id == "inst-01"
        status = controller.status()
        assert status.initial_scan_files == 1 and status.state == "running"
    finally:
        controller.stop()

    # 视图模型默认就把门面的数据智能服务接到控制器上
    from smartaccess.desktop.viewmodels.data_collection_vm import DataCollectionViewModel

    vm = DataCollectionViewModel(facade)
    assert isinstance(vm._controller._asset_sink, CollectionAssetIngester)
