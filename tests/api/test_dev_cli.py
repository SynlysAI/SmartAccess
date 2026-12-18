"""python -m smartaccess serve 子命令测试。"""

from __future__ import annotations

from pathlib import Path

from smartaccess.__main__ import build_dev_app


def test_build_dev_app_skips_token_and_uses_browser_shell(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SMARTACCESS_WORKSPACE_DIR", str(tmp_path))
    monkeypatch.setenv("SPECLABOS_BASE_URL", "")
    app = build_dev_app(static_dir=tmp_path, trusted_hosts=("127.0.0.1", "localhost"))
    assert app.state.dev is True
    assert app.state.shell.host == "browser"
    assert app.state.facade is not None
    assert app.state.broker is not None
