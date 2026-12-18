"""API 契约测试公共夹具。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from smartaccess.bootstrap import build_runtime_facade
from smartaccess.runtime.api.app import create_app
from smartaccess.runtime.api.deps import attach_runtime
from smartaccess.runtime.api.shell_bridge import BrowserShellBridge
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.shared.config.settings import AppSettings

TOKEN = "test-token"
TRUSTED = ("testserver", "127.0.0.1", "localhost", "[::1]")


@pytest.fixture
def settings(tmp_path: Path) -> AppSettings:
    return AppSettings(workspace_dir=tmp_path)


@pytest.fixture
def facade(settings: AppSettings):
    return build_runtime_facade(settings)


@pytest.fixture
def broker() -> ConfirmationBroker:
    return ConfirmationBroker()


@pytest.fixture
def app(settings, facade, broker, tmp_path: Path):
    application = create_app(
        token=TOKEN,
        static_dir=tmp_path / "static",
        trusted_hosts=TRUSTED,
        subscribe=facade.subscribe,
    )
    attach_runtime(
        application,
        settings=settings,
        facade=facade,
        broker=broker,
        shell=BrowserShellBridge(),
    )
    return application


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth(client: TestClient) -> TestClient:
    client.headers.update({"Authorization": f"Bearer {TOKEN}"})
    return client
