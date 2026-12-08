"""设备发布载荷：设备信息加锚点配置。"""

from __future__ import annotations

import hashlib
import json

from smartaccess.shared.contracts import AnchorsContract


def compute_anchors_revision(anchors: dict) -> str:
    """计算锚点配置的版本号。

    Args:
        anchors: 锚点配置的 JSON 导出结果。

    Returns:
        规范化 JSON 的 SHA-256，格式为 ``sha256:<hex>``。
    """
    canonical = json.dumps(
        anchors,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def build_device_sync_payload(
    profile: AnchorsContract,
    *,
    node_id: str,
    window_title: str,
    published_by: str,
) -> dict:
    """构造设备发布到 SpecLabOS 的请求体。

    Args:
        profile: 设备锚点配置。
        node_id: 当前执行端 ID。
        window_title: 绑定的窗口标题。
        published_by: 发布人。

    Returns:
        含设备信息、锚点配置全量与锚点版本号的请求体。
    """
    anchors = profile.model_dump(mode="json")
    return {
        "device_id": profile.profile_id,
        "node_id": node_id,
        "name": profile.profile_id,
        "window_title": window_title,
        "published_by": published_by,
        "anchors_revision": compute_anchors_revision(anchors),
        "anchors": anchors,
    }
