"""数据资产清单存储（M2-2）。

```text
<workspace>/data_assets/manifests/<asset_id>.yaml
```

入库必写 manifest：原始库里只有字节，没有 manifest 的字节对上层不存在。
清单文件按 ``asset_id`` 命名，写入用临时文件 + 原子替换，避免半截 YAML。

``asset_id`` 规则：

- 运行产物（``runs/<session>/<relative>``）用确定性 ID：同一会话同一相对路径永远是同一个资产，
  这样 MCP 的 ``list_data_assets`` 与 ``parse_data_asset`` 可以用同一个 ID 对话；
- 外部文件用时间有序的 ULID 风格 ID（``asset_01J…``）。
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from smartaccess.shared.contracts.data_asset import DataAssetManifest
from smartaccess.shared.contracts.io import dump_yaml_contract, load_yaml_contract

MANIFESTS_DIR = "manifests"
MANIFEST_SUFFIX = ".yaml"
_ASSET_ID = re.compile(r"^asset_[A-Za-z0-9_-]{8,64}$")
_ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class DataAssetError(ValueError):
    """数据资产层错误；``code`` 是稳定的机器可读原因。"""

    def __init__(
        self,
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})


def validate_asset_id(asset_id: Any) -> str:
    """校验资产 ID 形状；不合法抛 ``DataAssetError``。"""

    if not isinstance(asset_id, str) or not _ASSET_ID.match(asset_id):
        raise DataAssetError(
            "invalid_asset_id",
            "asset_id must look like asset_<8-64 alphanumerics>",
            {"asset_id": asset_id},
        )
    return asset_id


def run_artifact_asset_id(session_id: str, relative_path: str) -> str:
    """返回运行产物的确定性资产 ID。"""

    return _deterministic(f"run:{session_id}/{relative_path}")


def collected_asset_id(
    collector_id: str, watcher_name: str, relative_path: str, file_hash: str
) -> str:
    """返回采集监听器资产的确定性 ID：同路径同内容永远是同一资产，内容变了就是新资产。"""

    return _deterministic(f"collected:{collector_id}/{watcher_name}/{relative_path}@{file_hash}")


def _deterministic(seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"asset_{digest[:16]}"


def new_asset_id(now: datetime | None = None) -> str:
    """生成时间有序的资产 ID（``asset_`` + 26 位 Crockford base32）。"""

    moment = now or datetime.now(timezone.utc)
    millis = int(moment.timestamp() * 1000)
    randomness = secrets.randbits(80)
    chars: list[str] = []
    value = millis
    for _ in range(10):
        chars.append(_ULID_ALPHABET[value & 31])
        value >>= 5
    chars.reverse()
    value = randomness
    tail: list[str] = []
    for _ in range(16):
        tail.append(_ULID_ALPHABET[value & 31])
        value >>= 5
    tail.reverse()
    return "asset_" + "".join(chars + tail)


class ManifestStore:
    """``data_asset_manifest.yaml`` 的读写。"""

    def __init__(self, root: Path) -> None:
        """初始化清单存储。

        Args:
            root: 工作区目录；清单落在 ``<root>/data_assets/manifests/`` 下。
        """

        self._workspace = Path(root)
        self._root = self._workspace / "data_assets" / MANIFESTS_DIR

    @property
    def root(self) -> Path:
        """返回清单目录。"""

        return self._root

    def path_for(self, asset_id: str) -> Path:
        """返回某资产的清单路径。"""

        return self._root / f"{validate_asset_id(asset_id)}{MANIFEST_SUFFIX}"

    def save(self, manifest: DataAssetManifest) -> Path:
        """原子写入一份清单。

        Args:
            manifest: 已校验的清单模型。

        Returns:
            写入路径。
        """

        if not isinstance(manifest, DataAssetManifest):
            raise DataAssetError("invalid_manifest", "manifest must be a DataAssetManifest")
        target = self.path_for(manifest.asset_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            dump_yaml_contract(manifest, temp)
            os.replace(temp, target)
        finally:
            if temp.exists():
                temp.unlink()
        return target

    def get(self, asset_id: str) -> DataAssetManifest | None:
        """读取清单；不存在返回 None，存在但不合法抛 ``DataAssetError``。"""

        path = self.path_for(asset_id)
        if not path.is_file():
            return None
        return self._load(path)

    def list_all(self) -> list[DataAssetManifest]:
        """读取全部清单，按入库时间倒序。"""

        if not self._root.is_dir():
            return []
        manifests = [
            self._load(path)
            for path in sorted(self._root.glob(f"*{MANIFEST_SUFFIX}"))
            if path.is_file()
        ]
        manifests.sort(key=lambda item: (item.ingested_at, item.asset_id), reverse=True)
        return manifests

    @staticmethod
    def _load(path: Path) -> DataAssetManifest:
        try:
            manifest = load_yaml_contract(path, DataAssetManifest)
        except ValueError as exc:
            raise DataAssetError(
                "invalid_manifest",
                f"manifest {path.name} failed contract validation",
                {"path": str(path), "error": str(exc)},
            ) from exc
        stem = path.name[: -len(MANIFEST_SUFFIX)]
        if manifest.asset_id != stem:
            raise DataAssetError(
                "invalid_manifest",
                f"manifest file {path.name} declares asset_id {manifest.asset_id!r}",
                {"path": str(path), "asset_id": manifest.asset_id},
            )
        return manifest
