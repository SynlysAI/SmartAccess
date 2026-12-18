"""用户数据目录定位：打包版放系统用户目录，开发版放仓库根。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "SmartAccess"
ENV_FILE_NAME = ".env"
WORKSPACE_DIR_NAME = "workspace"


def is_packaged() -> bool:
    """判断是否运行在 Nuitka 打包产物中。

    Nuitka 独立打包不会设置 sys.frozen，但会把运行时放到可执行文件同级，
    且可执行文件名由入口脚本决定。以 run_desktop.exe 同级目录是否含
    smartaccess 包目录为准。

    Returns:
        打包运行返回 True；源码运行返回 False。
    """
    if getattr(sys, "frozen", False):
        return True
    exe_dir = Path(sys.executable).resolve().parent
    return (exe_dir / "run_desktop.exe").is_file() and (exe_dir / "smartaccess").is_dir()


def user_data_dir() -> Path:
    """返回用户数据目录（打包版）。

    位置为 %LOCALAPPDATA%\\SmartAccess，与安装目录分离：
    安装到 Program Files 时普通用户对安装目录没有写权限，且更新器覆盖安装目录时不能碰到用户数据。

    Returns:
        用户数据目录路径，不保证已创建。
    """
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_DIR_NAME


def project_root() -> Path:
    """返回源码仓库根目录（开发版）。

    Returns:
        pyproject.toml 所在目录。
    """
    return Path(__file__).resolve().parents[4]


def data_dir() -> Path:
    """返回应用数据目录：打包版为用户目录，开发版为仓库根。

    Returns:
        数据目录路径，不保证已创建。
    """
    return user_data_dir() if is_packaged() else project_root()


def default_env_path() -> Path:
    """返回默认 .env 路径。

    开发版优先使用当前工作目录下已有的 .env（测试与脚本会用到），否则用仓库根的；
    打包版固定用用户数据目录下的，不受启动时所在目录影响。

    Returns:
        默认 .env 文件路径。
    """
    if is_packaged():
        return user_data_dir() / ENV_FILE_NAME
    cwd_env = Path.cwd() / ENV_FILE_NAME
    if cwd_env.exists():
        return cwd_env
    return data_dir() / ENV_FILE_NAME


def default_workspace_dir() -> Path:
    """返回默认工作区目录（位于数据目录下）。

    Returns:
        默认工作区路径，不保证已创建。
    """
    return data_dir() / WORKSPACE_DIR_NAME


def ensure_data_dir() -> Path:
    """创建数据目录（含工作区）并返回。

    Returns:
        已创建的数据目录。
    """
    target = data_dir()
    target.mkdir(parents=True, exist_ok=True)
    (target / WORKSPACE_DIR_NAME).mkdir(parents=True, exist_ok=True)
    return target


def seed_env_example(source: Path | None = None) -> Path | None:
    """数据目录没有 .env 时，从模板复制一份供用户填写。

    Args:
        source: 模板路径；为空时用安装目录或仓库根的 .envexample。

    Returns:
        新建的 .env 路径；模板不存在或已有 .env 时返回 None。
    """
    target = data_dir() / ENV_FILE_NAME
    if target.exists():
        return None
    candidates = [source] if source else []
    exe_dir = Path(sys.executable).resolve().parent
    candidates.extend([exe_dir / ".envexample", project_root() / ".envexample"])
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            ensure_data_dir()
            target.write_text(candidate.read_text(encoding="utf-8"), encoding="utf-8")
            return target
    return None
