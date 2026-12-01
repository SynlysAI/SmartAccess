"""运行证据打包。

一次运行的全部证据（trace、截图、OCR 结果、解析结果）打成一个内容寻址的目录：

```text
<bundle_hash>/
├── manifest.json        # 会话、revision、文件清单与摘要
├── trace.jsonl
├── screenshots/*.png
├── ocr/*.json
└── derived/*.json
```

`bundle_hash` 是对 manifest **规范化投影**（不含 `bundle_hash` / `created_at` / `stats`）
计算的 sha256，与文件字节格式无关：改 JSON 缩进不会改变哈希，改任何一个字节都会。

设计约束：
- 原始产物只读，打包只做复制，不修改工作区里的任何文件；
- artifact 键必须是安全的相对路径，禁止 `..`、绝对路径和反斜杠；
- `manifest.json` 与 `trace.jsonl` 是保留名，不能作为 artifact 键。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from smartaccess.runtime.application.run_session_service import TRACE_FILE as WORKSPACE_TRACE_NAME
from smartaccess.shared.contracts.revision import compute_revision, is_revision
from smartaccess.shared.contracts.run_trace import RunTraceRecord, TraceRevisions

SCHEMA_VERSION = 1
MANIFEST_NAME = "manifest.json"
TRACE_NAME = "trace.jsonl"
RESERVED_NAMES = frozenset({MANIFEST_NAME, TRACE_NAME})

_KIND_BY_TOP_DIR = {
    "screenshots": "screenshot",
    "ocr": "ocr",
    "derived": "derived",
}


@dataclass(frozen=True, slots=True)
class EvidenceBundle:
    """打包结果。"""

    path: Path
    bundle_hash: str
    file_count: int
    total_bytes: int
    manifest: dict[str, Any]


@dataclass(frozen=True, slots=True)
class BundleVerification:
    """校验结果。"""

    ok: bool
    bundle_hash: str | None
    errors: tuple[str, ...]
    files: tuple[str, ...]


def _safe_key(key: str) -> PurePosixPath:
    """校验 artifact 键是安全的相对路径。"""

    if not isinstance(key, str) or not key or key.strip() != key:
        raise ValueError(f"invalid artifact key: {key!r}")
    if "\\" in key:
        raise ValueError(f"artifact key must use '/': {key!r}")
    pure = PurePosixPath(key)
    if pure.is_absolute():
        raise ValueError(f"artifact key must be relative: {key!r}")
    parts = pure.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"artifact key must not escape the bundle: {key!r}")
    normalized = pure.as_posix()
    if normalized != key:
        raise ValueError(f"artifact key must be canonical: {key!r}")
    if normalized in RESERVED_NAMES:
        raise ValueError(f"artifact key is reserved: {key!r}")
    return pure


def _kind(path: PurePosixPath) -> str:
    """按顶层目录推断文件类别。"""

    if len(path.parts) <= 1:
        return "artifact"
    return _KIND_BY_TOP_DIR.get(path.parts[0], "artifact")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _serialize_trace(records: Iterable[RunTraceRecord]) -> bytes:
    lines = [record.model_dump_json(exclude_none=True) for record in records]
    return ("\n".join(lines) + "\n").encode("utf-8") if lines else b""


def _infer_mode(records: list[RunTraceRecord]) -> str | None:
    for record in records:
        if record.mode:
            return record.mode
    return None


def _infer_revisions(records: list[RunTraceRecord]) -> dict[str, str]:
    for record in records:
        if record.revisions is not None:
            return record.revisions.model_dump(mode="json", exclude_none=True)
    return {}


def _normalize_revisions(
    revisions: TraceRevisions | Mapping[str, str] | None,
) -> dict[str, str]:
    if revisions is None:
        return {}
    if isinstance(revisions, TraceRevisions):
        return revisions.model_dump(mode="json", exclude_none=True)
    return {str(key): str(value) for key, value in revisions.items() if value is not None}


def _manifest_core(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """返回参与哈希的 manifest 投影。"""

    return {
        key: manifest[key]
        for key in ("schema_version", "session_id", "mode", "revisions", "trace", "files")
        if key in manifest
    }


def pack_evidence_bundle(
    *,
    session_id: str,
    trace: Iterable[RunTraceRecord],
    artifacts: Mapping[str, bytes] | None = None,
    revisions: TraceRevisions | Mapping[str, str] | None = None,
    mode: str | None = None,
    output_dir: Path,
    created_at: datetime | None = None,
) -> EvidenceBundle:
    """打包一次运行的证据。

    Args:
        session_id: 运行会话 ID。
        trace: 该会话的 trace 记录。
        artifacts: 附加产物，键为 bundle 内相对路径（如 ``screenshots/a.png``）。
        revisions: 三处产物版本；缺省时从 trace 推断。
        mode: 运行模式；缺省时从 trace 推断。
        output_dir: bundle 根目录，实际目录为 ``output_dir/<bundle_hash>``。
        created_at: 打包时间；仅用于展示，不参与哈希。

    Returns:
        打包结果。

    Raises:
        ValueError: artifact 键非法或与保留名冲突。
    """

    if not session_id or not session_id.strip():
        raise ValueError("session_id is required")

    records = list(trace)
    for record in records:
        if record.session_id != session_id:
            raise ValueError(
                f"trace record {record.step_id} belongs to session "
                f"{record.session_id}, expected {session_id}"
            )

    safe_artifacts: list[tuple[PurePosixPath, bytes]] = []
    seen: set[str] = set()
    for key, data in (artifacts or {}).items():
        pure = _safe_key(key)
        normalized = pure.as_posix()
        if normalized in seen:
            raise ValueError(f"duplicate artifact key: {key!r}")
        seen.add(normalized)
        if not isinstance(data, (bytes, bytearray)):
            raise ValueError(f"artifact {key!r} must be bytes")
        safe_artifacts.append((pure, bytes(data)))

    trace_bytes = _serialize_trace(records)

    files: list[dict[str, Any]] = [
        {
            "path": TRACE_NAME,
            "kind": "trace",
            "sha256": _digest(trace_bytes),
            "bytes": len(trace_bytes),
        }
    ]
    for pure, data in safe_artifacts:
        files.append(
            {
                "path": pure.as_posix(),
                "kind": _kind(pure),
                "sha256": _digest(data),
                "bytes": len(data),
            }
        )

    resolved_revisions = _normalize_revisions(revisions) or _infer_revisions(records)
    resolved_mode = mode or _infer_mode(records)

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "bundle_hash": "",
        "session_id": session_id,
        "created_at": (created_at or datetime.now(timezone.utc)).isoformat(),
        "mode": resolved_mode,
        "revisions": resolved_revisions,
        "trace": {
            "path": TRACE_NAME,
            "records": len(records),
            "sha256": _digest(trace_bytes),
            "bytes": len(trace_bytes),
        },
        "files": files,
        "stats": {
            "file_count": len(files),
            "total_bytes": sum(item["bytes"] for item in files),
        },
    }

    bundle_hash = compute_revision(_manifest_core(manifest), domain="evidence_bundle")
    manifest["bundle_hash"] = bundle_hash

    bundle_dir = Path(output_dir) / bundle_hash.removeprefix("sha256:")
    bundle_dir.mkdir(parents=True, exist_ok=True)

    (bundle_dir / TRACE_NAME).write_bytes(trace_bytes)
    for pure, data in safe_artifacts:
        target = bundle_dir.joinpath(*pure.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (bundle_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )

    stats = manifest["stats"]
    return EvidenceBundle(
        path=bundle_dir,
        bundle_hash=bundle_hash,
        file_count=int(stats["file_count"]),
        total_bytes=int(stats["total_bytes"]),
        manifest=manifest,
    )


def read_bundle_manifest(bundle_dir: Path) -> dict[str, Any]:
    """读取 bundle 清单。

    Args:
        bundle_dir: bundle 目录。

    Returns:
        manifest 字典。

    Raises:
        FileNotFoundError: manifest 不存在。
        ValueError: manifest 不是合法 JSON 对象。
    """

    path = Path(bundle_dir) / MANIFEST_NAME
    if not path.is_file():
        raise FileNotFoundError(f"missing {MANIFEST_NAME} in {bundle_dir}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{MANIFEST_NAME} must be a JSON object")
    return payload


def verify_evidence_bundle(bundle_dir: Path) -> BundleVerification:
    """校验 bundle 完整性。

    检查三件事：manifest 哈希自洽、清单内每个文件存在且摘要一致、
    目录内没有清单之外的文件。

    Args:
        bundle_dir: bundle 目录。

    Returns:
        校验结果。
    """

    bundle_dir = Path(bundle_dir)
    errors: list[str] = []
    try:
        manifest = read_bundle_manifest(bundle_dir)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        return BundleVerification(False, None, (str(exc),), ())

    stored = manifest.get("bundle_hash")
    if not is_revision(stored):
        errors.append(f"invalid bundle_hash: {stored!r}")
        stored = None
    else:
        recomputed = compute_revision(_manifest_core(manifest), domain="evidence_bundle")
        if recomputed != stored:
            errors.append(
                f"bundle_hash mismatch: manifest says {stored}, recomputed {recomputed}"
            )

    listed: set[str] = set()
    for entry in manifest.get("files") or []:
        path = str(entry.get("path") or "")
        if not path:
            errors.append("manifest file entry missing path")
            continue
        listed.add(path)
        target = bundle_dir.joinpath(*PurePosixPath(path).parts)
        if not target.is_file():
            errors.append(f"missing file: {path}")
            continue
        data = target.read_bytes()
        if entry.get("bytes") != len(data):
            errors.append(f"size mismatch: {path}")
        if entry.get("sha256") != _digest(data):
            errors.append(f"digest mismatch: {path}")

    for extra in sorted(p for p in bundle_dir.rglob("*") if p.is_file()):
        relative = extra.relative_to(bundle_dir).as_posix()
        if relative not in listed and relative != MANIFEST_NAME:
            errors.append(f"unexpected file: {relative}")

    return BundleVerification(
        ok=not errors,
        bundle_hash=stored,
        errors=tuple(errors),
        files=tuple(sorted(listed)),
    )


def collect_session_artifacts(workspace_dir: Path, session_id: str) -> dict[str, bytes]:
    """从工作区收集一次运行的附加产物（截图、OCR、解析结果）。

    trace 本身由调用方从 ``run_sessions`` 读取，这里只收集文件型产物。

    Args:
        workspace_dir: 工作区根目录。
        session_id: 运行会话 ID。

    Returns:
        bundle 内相对路径到字节的映射。
    """

    session_dir = Path(workspace_dir) / "runs" / session_id
    artifacts: dict[str, bytes] = {}
    if not session_dir.is_dir():
        return artifacts
    for path in sorted(session_dir.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(session_dir).as_posix()
        # 工作区 trace 由调用方从 run_sessions 读取后重新序列化，
        # 不作为 artifact 复制，避免 bundle 里出现两份 trace。
        if relative in RESERVED_NAMES or relative == WORKSPACE_TRACE_NAME:
            continue
        artifacts[relative] = path.read_bytes()
    return artifacts


def export_session_bundle(
    workspace_dir: str | Path,
    session_id: str,
    records: Iterable[RunTraceRecord],
    *,
    mode: str | None = None,
) -> EvidenceBundle:
    """把一次运行的 trace 与工作区产物打成证据包。

    MCP 工具 ``get_evidence_bundle`` 与桌面「导出证据包」共用这一条路径：
    trace 由调用方从运行会话服务读取（内存优先、磁盘兜底），
    产物由 :func:`collect_session_artifacts` 从 ``runs/<session_id>`` 收集。

    Args:
        workspace_dir: 工作区根目录；bundle 写到 ``<workspace>/bundles/<hash>/``。
        session_id: 运行会话 ID。
        records: 该会话的 trace 记录。
        mode: 运行模式；缺省时从 trace 推断。

    Returns:
        打包结果。

    Raises:
        ValueError: 没有任何 trace 可打包。
    """

    items = list(records)
    if not items:
        raise ValueError(f"session '{session_id}' has no trace to bundle")
    revisions = next((item.revisions for item in items if item.revisions is not None), None)
    return pack_evidence_bundle(
        session_id=session_id,
        trace=items,
        artifacts=collect_session_artifacts(Path(workspace_dir), session_id),
        revisions=revisions,
        mode=mode,
        output_dir=Path(workspace_dir) / "bundles",
    )
