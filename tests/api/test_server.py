"""ApiServer 线程启动/停止测试。"""

from __future__ import annotations

import urllib.request

from smartaccess.runtime.api.app import create_app
from smartaccess.runtime.api.server import ApiServer

from .conftest import TOKEN


def test_server_serves_bootstrap(tmp_path) -> None:
    application = create_app(
        token=TOKEN, static_dir=tmp_path, trusted_hosts=("127.0.0.1", "localhost")
    )
    server = ApiServer(application)
    port = server.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/bootstrap",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 200
    finally:
        server.stop()
    assert server.port == port
