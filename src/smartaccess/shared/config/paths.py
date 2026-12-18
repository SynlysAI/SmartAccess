"""用户数据目录定位：打包版放安装目录，开发版放仓库根。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "SmartAccess"
ENV_FILE_NAME = ".env"
WORKSPACE_DIR_NAME = "workspace"
EXE_NAME = "run_desktop.exe"


def is_packaged() -> bool:
    """判断是否运行在打包产物中。

    Nuitka standalone 把包编译进可执行文件，不设置 sys.frozen，也不保留 smartaccess 包目录；
    PyInstaller 会设置 sys.frozen。两种情况都以「可执行文件同级是否有 run_desktop.exe」为准。

    Returns:
        打包运行返回 True；源码运行返回 False。
    """
    if getattr(sys, "frozen", False):
        return True
    exe_dir = Path(sys.executable).resolve().parent
    return (exe_dir / EXE_NAME).is_file()


def install_dir() -> Path:
    """返回安装目录（run_desktop.exe 所在目录）。

    Returns:
        安装目录路径。
    """
    return Path(sys.executable).resolve().parent


def user_data_dir() -> Path:
    """返回用户数据目录（安装目录不可写时的回退位置）。

    位置为 %LOCALAPPDATA%\\SmartAccess。装在 C:\\Program Files 下时普通账号没有写权限，
    此时数据改放这里。

    Returns:
        用户数据目录路径，不保证已创建。
    """
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_DIR_NAME


def project_root() -> Path:
    """返回源码仓库根目录（仅开发版有意义）。

    Returns:
        pyproject.toml 所在目录。
    """
    return Path(__file__).resolve().parents[4]


def _writable(directory: Path) -> bool:
    """判断目录是否可写（不存在时按可写处理，由调用方创建）。"""
    if not directory.is_dir():
        return True
    probe = directory / ".smartaccess-write-probe"
    try:
        probe.write_bytes(b"")
    except OSError:
        return False
    probe.unlink(missing_ok=True)
    return True


def data_dir() -> Path:
    """返回应用数据目录。

    打包版默认放安装目录，与便携版一致，升级后数据位置不变；
    安装目录不可写（如 C:\\Program Files）时回退到用户目录。
    开发版放仓库根。

    Returns:
        数据目录路径，不保证已创建。
    """
    if not is_packaged():
        return project_root()
    target = install_dir()
    return target if _writable(target) else user_data_dir()


def default_env_path() -> Path:
    """返回默认 .env 路径。

    开发版优先使用当前工作目录下已有的 .env（测试与脚本会用到），否则用仓库根的；
    打包版固定用数据目录下的，不受启动时所在目录影响。

    Returns:
        默认 .env 文件路径。
    """
    if is_packaged():
        return data_dir() / ENV_FILE_NAME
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
    if is_packaged():
        candidates.append(install_dir() / ".envexample")
    else:
        candidates.append(project_root() / ".envexample")
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            ensure_data_dir()
            target.write_text(candidate.read_text(encoding="utf-8"), encoding="utf-8")
            return target
    return None
