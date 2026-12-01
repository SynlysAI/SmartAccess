"""M-UI：MCP 调用日志只记元数据，环形缓冲 + JSONL 持久化 + 轮转。"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from smartaccess.station.mcp_call_log import (
    DEFAULT_CAPACITY,
    McpCallLog,
    McpCallRecord,
)


def test_record_persists_metadata_only_and_keeps_newest_in_memory(tmp_path: Path) -> None:
    log = McpCallLog(tmp_path, capacity=3)

    first = log.record(tool="list_instruments", ok=True, trace_id="mcp_a", duration_ms=1.4)
    log.record(tool="prepare_run", ok=False, trace_id="mcp_b", duration_ms=12, error_code="INVALID_ARGUMENT")
    log.record(tool="get_run_trace", ok=True, trace_id="mcp_c", duration_ms=0.2)
    log.record(tool="capture_screen", ok=True, trace_id="mcp_d", duration_ms=3)

    assert first.duration_ms == 1
    assert [item.tool for item in log.recent(10)] == [
        "capture_screen",
        "get_run_trace",
        "prepare_run",
    ]
    # 环形缓冲容量 3：最旧的一条已被挤出内存，但磁盘上仍保留全部 4 条
    assert [item.tool for item in log.all()] == ["prepare_run", "get_run_trace", "capture_screen"]
    assert log.recent(0) == []

    lines = log.path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4
    payloads = [json.loads(line) for line in lines]
    assert set(payloads[0]) == {
        "timestamp",
        "tool",
        "ok",
        "trace_id",
        "duration_ms",
        "error_code",
    }
    assert payloads[1]["error_code"] == "INVALID_ARGUMENT"
    assert payloads[0]["ok"] is True


def test_reload_from_disk_skips_corrupt_lines(tmp_path: Path) -> None:
    path = tmp_path / "station" / "mcp_calls.jsonl"
    path.parent.mkdir(parents=True)
    good = {"timestamp": "t", "tool": "x", "ok": True, "trace_id": "mcp_1", "duration_ms": 2}
    path.write_text(
        json.dumps(good) + "\n" + "{not json\n" + "\n" + json.dumps({"tool": "no-trace"}) + "\n",
        encoding="utf-8",
    )

    log = McpCallLog(tmp_path, capacity=10)

    assert [item.tool for item in log.all()] == ["x"]


def test_rotates_when_file_exceeds_threshold(tmp_path: Path) -> None:
    log = McpCallLog(tmp_path, max_bytes=1024)
    for index in range(60):
        log.record(tool=f"tool_{index}", ok=True, trace_id=f"mcp_{index}", duration_ms=1)

    assert log.rotated_path.exists()
    assert log.path.stat().st_size < 1024
    assert log.rotated_path.stat().st_size >= 1024
    # 重启后只回填当前文件（轮转文件只做归档），条数与文件行数一致
    reloaded = McpCallLog(tmp_path)
    lines = log.path.read_text(encoding="utf-8").splitlines()
    assert 0 < len(lines) < 60
    assert len(reloaded.all()) == len(lines)


def test_default_capacity_is_two_hundred(tmp_path: Path) -> None:
    assert DEFAULT_CAPACITY == 200
    log = McpCallLog(tmp_path, capacity=DEFAULT_CAPACITY)
    for index in range(230):
        log.record(tool="t", ok=True, trace_id=f"mcp_{index}", duration_ms=0)
    assert len(log.all()) == 200
    assert log.recent(10)[0].trace_id == "mcp_229"


def test_concurrent_records_are_all_persisted(tmp_path: Path) -> None:
    log = McpCallLog(tmp_path, capacity=1000)

    def worker(offset: int) -> None:
        for index in range(50):
            log.record(tool="t", ok=True, trace_id=f"mcp_{offset}_{index}", duration_ms=1)

    threads = [threading.Thread(target=worker, args=(offset,)) for offset in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(log.all()) == 400
    lines = log.path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 400
    assert all(McpCallRecord.from_dict(json.loads(line)) is not None for line in lines)
