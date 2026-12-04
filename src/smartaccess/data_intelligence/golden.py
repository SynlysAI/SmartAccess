"""Parser golden 集：一个 parser 版本的「样例 + 钉住的期望输出」（M3-8）。

位置：``<parsers root>/<id>/<version>/golden/*.json``，样例在同级 ``samples/``。一个版本只认一个目录：
工作区里安装了该版本就用工作区的，否则回落到仓库样例目录（``docs/contracts/examples/parsers/<id>/<version>/``）。

golden 文件字段：

- ``sample``：相对版本目录的样例路径（必填）；
- ``raw_sha256``：样例原始字节的哈希（必填；不符即视为证据被篡改，评测走安全门）；
- ``qc_status``：期望的 QC 状态（必填）；
- 其余字段都是「钉住的输出字段」：候选输出的同名字段必须相等。``parser / config_hash / schema_ref /
  output_hash`` 是生成这份 golden 时的元数据，不参与比较——``output_hash`` 含 ``config_hash``，
  候选配置一变必然不同。

评测口径：基线 / 候选各自用同一份样例字节解析，逐字段对 golden；两边都过 = 平，候选过基线不过 = 胜，
反之 = 负。golden 由人维护（JSON），这里只负责加载与比对，不做任何解析。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .parser_registry import PARSERS_DIR, ParserSpec

GOLDEN_DIRNAME = "golden"
SAMPLES_DIRNAME = "samples"
REPO_ROOT = Path(__file__).resolve().parents[3]
REPO_PARSERS_DIR = REPO_ROOT / "docs/contracts/examples/parsers"

# 生成 golden 时的元数据：不参与字段比对。
GOLDEN_META_KEYS: frozenset[str] = frozenset(
    {"sample", "raw_sha256", "qc_status", "parser", "config_hash", "schema_ref", "output_hash"}
)


class GoldenError(ValueError):
    """golden 集不可用：文件损坏、字段缺失、样例路径越界。"""


@dataclass(frozen=True, slots=True)
class Golden:
    """一条 golden：样例 + 钉住的输出字段。"""

    case_id: str
    path: Path
    sample: Path
    raw_sha256: str
    qc_status: str
    pinned: Mapping[str, Any]

    def sample_intact(self, data: bytes) -> bool:
        """样例字节是否仍是 golden 记录的那一份。"""

        return hashlib.sha256(data).hexdigest() == self.raw_sha256

    def mismatches(self, output: Mapping[str, Any], qc_status: str) -> list[str]:
        """返回钉住字段里与输出不一致的项（空列表 = 全部一致）。"""

        failed = [
            f"{key}: {output.get(key)!r} != {expected!r}"
            for key, expected in self.pinned.items()
            if output.get(key) != expected
        ]
        if qc_status != self.qc_status:
            failed.append(f"qc_status: {qc_status!r} != {self.qc_status!r}")
        return failed


def version_directories(
    spec: ParserSpec,
    *,
    workspace_dir: Path | None,
    repo_root: Path = REPO_PARSERS_DIR,
) -> list[Path]:
    """这个版本存放 golden 的目录：工作区安装目录优先，没有安装则回落仓库样例目录。"""

    if workspace_dir is not None:
        installed = Path(workspace_dir) / PARSERS_DIR / spec.id / spec.version
        if installed.is_dir():
            return [installed]
    bundled = Path(repo_root) / spec.id / spec.version
    return [bundled] if bundled.is_dir() else []


def load_goldens(
    spec: ParserSpec,
    *,
    workspace_dir: Path | None,
    repo_root: Path = REPO_PARSERS_DIR,
) -> list[Golden]:
    """加载这个版本全部 golden（按 case_id 排序）；任何一条损坏都抛 ``GoldenError``，不静默少评。"""

    goldens: dict[str, Golden] = {}
    for directory in version_directories(spec, workspace_dir=workspace_dir, repo_root=repo_root):
        root = directory / GOLDEN_DIRNAME
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*.json")):
            goldens[path.stem] = _load_golden(path, directory)
    return [goldens[key] for key in sorted(goldens)]


def _load_golden(path: Path, version_dir: Path) -> Golden:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GoldenError(f"golden {path} is unreadable: {exc}") from exc
    if not isinstance(payload, dict):
        raise GoldenError(f"golden {path} must be a JSON object")
    sample = str(payload.get("sample") or "")
    raw_sha256 = str(payload.get("raw_sha256") or "")
    qc_status = str(payload.get("qc_status") or "")
    if not sample or not raw_sha256 or not qc_status:
        raise GoldenError(f"golden {path} needs sample, raw_sha256 and qc_status")
    sample_path = (version_dir / sample).resolve()
    if not sample_path.is_relative_to(version_dir.resolve()):
        raise GoldenError(f"golden {path} points outside the version directory: {sample}")
    if not sample_path.is_file():
        raise GoldenError(f"golden {path} sample is missing: {sample_path}")
    pinned = {key: value for key, value in payload.items() if key not in GOLDEN_META_KEYS}
    return Golden(
        case_id=path.stem,
        path=path,
        sample=sample_path,
        raw_sha256=raw_sha256,
        qc_status=qc_status,
        pinned=pinned,
    )
