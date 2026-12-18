"""WebWindow 原生行为测试：每个用例在独立子进程里运行。

QtWebEngine 与同进程内其它 Qt 测试组合时会在页面创建/销毁阶段崩溃，
因此把窗口相关检查放进 web_window_probe.py 子进程执行。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PyQt6.QtWebEngineWidgets")

_PROBE = Path(__file__).with_name("web_window_probe.py")


def _run_probe(case: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    return subprocess.run(
        [sys.executable, str(_PROBE), case],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
        check=False,
    )


@pytest.mark.parametrize("case", ["banner", "quit", "confirm", "confirm-dismiss", "quit-force", "collecting"])
def test_web_window_probe(case: str) -> None:
    result = _run_probe(case)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout
