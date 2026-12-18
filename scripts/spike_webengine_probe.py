"""Nuitka + QtWebEngine 打包探针：加载页面成功后写标记文件并退出。

用法见 docs/RELEASE.zh-CN.md「打包注意事项」。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QApplication

_MARKER = Path(sys.argv[0]).resolve().parent / "webengine-probe.ok"
_TIMEOUT_MS = 30000


def main() -> int:
    """运行探针。

    Returns:
        进程退出码。
    """

    app = QApplication(sys.argv)
    view = QWebEngineView()

    def _on_load(ok: bool) -> None:  # noqa: ANN001
        if ok:
            _MARKER.write_text("ok", encoding="utf-8")
        app.quit()

    view.loadFinished.connect(_on_load)
    view.load(QUrl("data:text/html,<title>probe</title><h1>ok</h1>"))
    QTimer.singleShot(_TIMEOUT_MS, app.quit)
    view.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
