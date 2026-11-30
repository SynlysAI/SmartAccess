"""内容寻址只读原始库（M2-1）。

```text
<workspace>/data_assets/sha256/<ab>/<digest>
```

- 路径就是内容：同一字节序列永远落到同一个文件，重复入库不产生新对象；
- 写入后设为只读（Windows 上是只读属性，POSIX 上去掉写位）；
- 任何读取都重新计算摘要并与路径比对，被改过的文件读不出来。

原始库里只存字节；文件名、来源、运行会话这些事实在 ``manifest`` 里。
"""

from __future__ import annotations

import hashlib
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

DATA_ASSETS_DIR = "data_assets"
OBJECT_ROOT = "sha256"
_HEX = frozenset("0123456789abcdef")


class RawStoreError(RuntimeError):
    """原始库错误；``code`` 是稳定的机器可读原因。"""

    def __init__(
        self,
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})


@dataclass(frozen=True, slots=True)
class RawObject:
    """入库结果。"""

    sha256: str
    path: Path
    relative_path: str
    bytes: int
    created: bool


@dataclass(frozen=True, slots=True)
class RawVerification:
    """单个对象的完整性校验结果。"""

    sha256: str
    path: Path
    ok: bool
    errors: tuple[str, ...]


def digest_bytes(data: bytes) -> str:
    """返回字节序列的 sha256 十六进制摘要。"""

    return hashlib.sha256(data).hexdigest()


def validate_digest(digest: Any) -> str:
    """校验摘要形状，返回小写十六进制；不合法抛 ``RawStoreError``。"""

    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(char not in _HEX for char in digest)
    ):
        raise RawStoreError(
            "invalid_digest", "digest must be 64 lowercase hex characters", {"digest": digest}
        )
    return digest


def relative_path_for(digest: str) -> str:
    """返回对象在工作区内的相对路径（POSIX 分隔符）。"""

    digest = validate_digest(digest)
    return f"{DATA_ASSETS_DIR}/{OBJECT_ROOT}/{digest[:2]}/{digest}"


class RawStore:
    """按内容寻址的只读对象库。"""

    def __init__(self, root: Path) -> None:
        """初始化原始库。

        Args:
            root: 工作区目录；对象落在 ``<root>/data_assets/sha256/`` 下。
        """

        self._workspace = Path(root)
        self._root = self._workspace / DATA_ASSETS_DIR

    @property
    def workspace_dir(self) -> Path:
        return self._workspace

    @property
    def root(self) -> Path:
        """返回 ``data_assets`` 目录。"""

        return self._root

    def path_for(self, digest: str) -> Path:
        """返回某摘要对应的对象路径。"""

        relative = relative_path_for(digest)
        return self._workspace.joinpath(*relative.split("/"))

    def put(self, data: bytes) -> RawObject:
        """写入字节；已存在则校验后复用，不重写。

        Args:
            data: 原始字节。

        Returns:
            入库结果；``created`` 表示本次是否真正落盘。

        Raises:
            RawStoreError: 同路径已存在但内容被改过（``object_corrupted``）。
        """

        if not isinstance(data, (bytes, bytearray)):
            raise RawStoreError("invalid_payload", "raw payload must be bytes")
        payload = bytes(data)
        digest = digest_bytes(payload)
        path = self.path_for(digest)
        relative = relative_path_for(digest)
        if path.exists():
            verification = self.verify(digest)
            if not verification.ok:
                raise RawStoreError(
                    "object_corrupted",
                    f"object {digest[:12]} exists but failed verification",
                    {"sha256": digest, "path": str(path), "errors": list(verification.errors)},
                )
            return RawObject(digest, path, relative, path.stat().st_size, created=False)

        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f".{digest}.{uuid.uuid4().hex}.tmp")
        try:
            temp.write_bytes(payload)
            os.replace(temp, path)
        finally:
            if temp.exists():
                temp.unlink()
        try:
            path.chmod(0o444)
        except OSError:
            # 个别文件系统不支持只读位；校验仍然能发现篡改，所以只降级不失败。
            pass
        return RawObject(digest, path, relative, len(payload), created=True)

    def read(self, digest: str) -> bytes:
        """读取并校验对象字节。

        Raises:
            RawStoreError: 摘要非法、对象缺失或内容与摘要不符。
        """

        digest = validate_digest(digest)
        verification = self.verify(digest)
        if not verification.ok:
            code = "object_missing" if not verification.path.is_file() else "digest_mismatch"
            raise RawStoreError(
                code,
                f"cannot read object {digest[:12]}: {'; '.join(verification.errors)}",
                {"sha256": digest, "path": str(verification.path)},
            )
        return verification.path.read_bytes()

    def verify(self, digest: str) -> RawVerification:
        """校验单个对象：存在、内容与摘要一致。"""

        digest = validate_digest(digest)
        path = self.path_for(digest)
        errors: list[str] = []
        if not path.is_file():
            errors.append("object file is missing")
            return RawVerification(digest, path, False, tuple(errors))
        data = path.read_bytes()
        actual = digest_bytes(data)
        if actual != digest:
            errors.append(f"digest mismatch: expected {digest}, got {actual}")
        return RawVerification(digest, path, not errors, tuple(errors))

    def iter_digests(self) -> Iterator[str]:
        """遍历库内全部对象摘要（按目录名反推）。"""

        object_root = self._root / OBJECT_ROOT
        if not object_root.is_dir():
            return
        for bucket in sorted(object_root.iterdir()):
            if not bucket.is_dir() or len(bucket.name) != 2:
                continue
            for path in sorted(bucket.iterdir()):
                if path.is_file() and len(path.name) == 64 and path.name[:2] == bucket.name:
                    yield path.name

    def verify_all(self) -> list[RawVerification]:
        """校验库内全部对象。"""

        return [self.verify(digest) for digest in self.iter_digests()]
