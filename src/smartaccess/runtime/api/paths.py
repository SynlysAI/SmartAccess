"""静态资源目录解析。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_WEB_DIR_ENV = "SMARTACCESS_WEB_DIR"


def resolve_static_dir() -> Path:
    """解析前端构建产物目录。

    优先级：环境变量 `SMARTACCESS_WEB_DIR` > 可执行文件同级 `frontend_dist`（Nuitka 打包）
    > 仓库 `frontend/dist`（开发）。

    Returns:
        静态目录路径；不存在时返回开发路径以便给出提示。
    """

    override = os.environ.get(_WEB_DIR_ENV)
    if override:
        return Path(override)
    candidates = [
        Path(sys.argv[0]).resolve().parent / "frontend_dist",
        Path(__file__).resolve().parents[4] / "frontend" / "dist",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[-1]
