"""契约内容哈希。

为 `anchors.yaml`、`workflow.yaml` 这类产物提供稳定的版本标识：

- 同一语义内容（键序、空白、注释不同）必须得到同一哈希；
- 任一语义值变化必须改变哈希；
- 自引用字段（`metadata.revision`）与证据字段（`validation`）不参与哈希，
  否则 revision 永远不稳定。

哈希对象是**规范化后的语义内容**，不是文件字节。所以：
- 改注释、改缩进、改键顺序 → 哈希不变；
- 加字段、改值、调换步骤顺序 → 哈希改变。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

from pydantic import BaseModel

REVISION_PREFIX = "sha256:"
_HEX_LENGTH = 64


def canonical_payload(
    payload: Any,
    *,
    exclude_keys: Iterable[str] = (),
) -> Any:
    """返回用于哈希的规范化结构。

    规则：字典按键排序、丢弃值为 None 的键、按 ``exclude_keys`` 剔除指定键名
    （匹配任意层级，列表内的字典同样生效）；列表保持顺序。

    Args:
        payload: 契约模型、字典、列表或标量。
        exclude_keys: 不参与哈希的键名集合。

    Returns:
        可直接 JSON 序列化的规范化结构。
    """

    excluded = frozenset(exclude_keys)
    if isinstance(payload, BaseModel):
        payload = payload.model_dump(mode="json", exclude_none=True)
    return _normalize(payload, excluded)


def _normalize(value: Any, excluded: frozenset[str]) -> Any:
    if isinstance(value, dict):
        normalized = {
            str(key): _normalize(item, excluded)
            for key, item in value.items()
            if str(key) not in excluded and item is not None
        }
        return dict(sorted(normalized.items()))
    if isinstance(value, (list, tuple)):
        return [_normalize(item, excluded) for item in value]
    return value


def compute_revision(
    payload: Any,
    *,
    domain: str | None = None,
    exclude_keys: Iterable[str] = (),
) -> str:
    """计算内容哈希，返回 ``sha256:<64 位十六进制>``。

    Args:
        payload: 契约模型、字典、列表或标量。
        domain: 可选命名空间，避免不同类型产物内容相同时撞哈希。
        exclude_keys: 不参与哈希的键名集合。

    Returns:
        带 ``sha256:`` 前缀的十六进制摘要。
    """

    canonical = canonical_payload(payload, exclude_keys=exclude_keys)
    body: Any = {"domain": domain, "payload": canonical} if domain else canonical
    encoded = json.dumps(
        body,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
        sort_keys=True,
    ).encode("utf-8")
    return REVISION_PREFIX + hashlib.sha256(encoded).hexdigest()


def is_revision(value: Any) -> bool:
    """判断值是否是本模块产出的完整 revision 字符串。

    Args:
        value: 待检查值。

    Returns:
        形如 ``sha256:<64 hex>`` 时返回 True。
    """

    if not isinstance(value, str) or not value.startswith(REVISION_PREFIX):
        return False
    digest = value[len(REVISION_PREFIX) :]
    return len(digest) == _HEX_LENGTH and all(
        char in "0123456789abcdef" for char in digest
    )
