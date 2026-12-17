"""进程内 API 服务线程。"""

from __future__ import annotations

import socket
import threading
import time

import uvicorn
from fastapi import FastAPI

_STARTUP_TIMEOUT_SECONDS = 5.0


class ApiServer:
    """在守护线程中运行 uvicorn，只绑定 127.0.0.1。"""

    def __init__(self, app: FastAPI) -> None:
        """初始化 API 服务。

        Args:
            app: FastAPI 应用。
        """

        self._app = app
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def start(self) -> int:
        """启动服务并等待监听就绪。

        Returns:
            实际监听端口。
        """

        self.port = _free_port()
        config = uvicorn.Config(
            self._app,
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run, name="smartaccess-api", daemon=True
        )
        self._thread.start()
        _wait_for_port(self.port)
        return self.port

    def stop(self) -> None:
        """停止服务并等待线程退出（最多 3 秒）。"""

        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        self._server = None
        self._thread = None


def _free_port() -> int:
    """挑选一个当前空闲的本机回环端口。"""

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _wait_for_port(port: int) -> None:
    """轮询直到端口可连接或超时。

    Args:
        port: 端口。

    Raises:
        RuntimeError: 服务未在超时时间内监听。
    """

    deadline = time.monotonic() + _STARTUP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"本地 API 服务未能在 {_STARTUP_TIMEOUT_SECONDS}s 内启动")
