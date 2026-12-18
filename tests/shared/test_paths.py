"""用户数据目录定位测试：打包版放用户目录，开发版放仓库根。"""

from __future__ import annotations

from pathlib import Path

import pytest

from smartaccess.shared.config import paths


def test_dev_mode_uses_project_root() -> None:
    assert paths.is_packaged() is False
    assert paths.data_dir() == paths.project_root()
    assert paths.default_workspace_dir() == paths.project_root() / "workspace"
    assert (paths.project_root() / "pyproject.toml").is_file()


def test_packaged_mode_uses_install_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """安装版数据放安装目录，与便携版一致；升级后数据位置不变。"""
    # Nuitka 产物里没有 smartaccess 包目录（已编译进 exe），只以 run_desktop.exe 为准
    fake_install = tmp_path / "Program Files" / "SmartAccess"
    fake_install.mkdir(parents=True)
    (fake_install / "run_desktop.exe").write_bytes(b"")
    monkeypatch.setattr(paths.sys, "executable", str(fake_install / "python.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))

    assert paths.is_packaged() is True
    assert paths.data_dir() == fake_install
    assert paths.default_workspace_dir() == fake_install / "workspace"
    assert paths.default_env_path() == fake_install / ".env"
    # 不能落到 Program Files 这一层
    assert paths.default_workspace_dir().parent == fake_install


def test_packaged_mode_falls_back_when_install_dir_not_writable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """安装目录不可写（如 C:\Program Files 普通账号）时回退到用户目录。"""
    fake_install = tmp_path / "Program Files" / "SmartAccess"
    fake_install.mkdir(parents=True)
    (fake_install / "run_desktop.exe").write_bytes(b"")
    monkeypatch.setattr(paths.sys, "executable", str(fake_install / "python.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    monkeypatch.setattr(paths, "_writable", lambda directory: False)

    data = tmp_path / "AppData" / "Local" / "SmartAccess"
    assert paths.data_dir() == data
    assert paths.default_workspace_dir() == data / "workspace"
    assert paths.default_env_path() == data / ".env"


def test_user_data_dir_falls_back_to_home_without_localappdata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert paths.user_data_dir() == Path.home() / "AppData" / "Local" / "SmartAccess"


def test_env_path_prefers_existing_cwd_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".env").write_text("X=1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert paths.default_env_path() == tmp_path / ".env"


def test_ensure_data_dir_creates_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path / "SmartAccess")
    created = paths.ensure_data_dir()
    assert created == tmp_path / "SmartAccess"
    assert (created / "workspace").is_dir()


def test_seed_env_example_copies_template_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "SmartAccess"
    template = tmp_path / ".envexample"
    template.write_text("SMARTACCESS_DEVICE_ID=\n", encoding="utf-8")
    monkeypatch.setattr(paths, "data_dir", lambda: data)

    seeded = paths.seed_env_example(source=template)
    assert seeded == data / ".env"
    assert seeded.read_text(encoding="utf-8") == "SMARTACCESS_DEVICE_ID=\n"
    # 已有 .env 时不覆盖
    seeded.write_text("OVERWRITE=1\n", encoding="utf-8")
    assert paths.seed_env_example(source=template) is None
    assert seeded.read_text(encoding="utf-8") == "OVERWRITE=1\n"


def test_seed_env_example_without_template_returns_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path / "SmartAccess")
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path / "nowhere")
    monkeypatch.setattr(paths.sys, "executable", str(tmp_path / "python.exe"))
    assert paths.seed_env_example() is None
