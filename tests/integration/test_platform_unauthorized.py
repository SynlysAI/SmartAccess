"""后台任务遇到平台 401 时的可见性测试：心跳上报与云端模板同步。"""

from __future__ import annotations

import logging

import pytest

from smartaccess.bootstrap.heartbeat import HeartbeatReporter
from smartaccess.runtime.application.ports import PlatformUnauthorized
from smartaccess.runtime.application.template_service import TemplateService
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.events import EventBus
from smartaccess.shared.platform_auth import platform_auth_state


class _UnauthorizedPlatform:
    """所有请求都被平台以 401 拒绝的测试平台，行为与真实客户端一致。"""

    def __init__(self) -> None:
        self.calls = 0

    def _reject(self, method: str, path: str) -> None:
        """记录共享状态并抛出平台 401 异常。

        Args:
            method: HTTP 方法。
            path: 请求路径。

        Raises:
            PlatformUnauthorized: 始终抛出。
        """

        self.calls += 1
        newly_detected = platform_auth_state.mark_unauthorized(
            source=f"{method} {path}",
            detail='{"detail":"认证信息无效。"}',
        )
        raise PlatformUnauthorized(
            f"{method} {path} failed: HTTP 401",
            authenticated=True,
            newly_detected=newly_detected,
        )

    def report_heartbeat(self, payload: dict) -> bool:  # noqa: ARG002 - 固定抛错
        self._reject("POST", "/api/smartaccess/nodes/heartbeat")
        return True

    def list_templates(self, *, device_id=None, source_device_id=None):  # noqa: ARG002 - 固定抛错
        self._reject("GET", "/api/smartaccess/templates")
        return []


@pytest.fixture(autouse=True)
def _reset_platform_auth_state():
    """每个用例前后清空平台认证状态，避免用例之间互相影响。"""

    platform_auth_state.clear()
    yield
    platform_auth_state.clear()


class _RecordCollector(logging.Handler):
    """把日志记录收进列表的测试 handler。"""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        """收集一条日志记录。

        Args:
            record: 日志记录。
        """

        self.records.append(record)


@pytest.fixture
def log_records():
    """收集 smartaccess 日志器的全部记录。

    直接挂在 smartaccess 日志器上，不依赖根日志器：
    其他用例调用 configure_logging 后会关掉向上传播，caplog 收不到记录。

    Yields:
        记录收集 handler；handler.records 是按顺序收到的日志记录。
    """

    collector = _RecordCollector()
    logger = logging.getLogger("smartaccess")
    previous_level = logger.level
    logger.addHandler(collector)
    logger.setLevel(logging.DEBUG)
    try:
        yield collector
    finally:
        logger.removeHandler(collector)
        logger.setLevel(previous_level)


def test_heartbeat_warns_once_when_platform_rejects_auth(log_records) -> None:
    """心跳遇到 401：记入共享状态，首次打 WARNING，后续只打 DEBUG，不崩溃。"""
    platform = _UnauthorizedPlatform()
    # 心跳发送前要求有平台凭证（静态 Key 或登录令牌），没有就不发，这里给一个静态 Key
    reporter = HeartbeatReporter(
        platform=platform,
        settings=AppSettings(device_id="pc-test", speclabos_api_key="static-key"),
    )

    assert reporter.beat_once() is False
    assert reporter.beat_once() is False

    warnings = [record for record in log_records.records if record.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert "401" in warnings[0].getMessage()
    assert platform.calls == 2
    assert platform_auth_state.snapshot().unauthorized is True


def test_template_sync_warns_and_flags_platform_401(tmp_path, log_records) -> None:
    """启动时的模板同步遇到 401：记入共享状态并打 WARNING，不影响本地模板。"""
    platform = _UnauthorizedPlatform()

    service = TemplateService(
        platform=platform,
        workspace_dir=tmp_path,
        event_bus=EventBus(),
    )
    stats = service.refresh_cloud_index()

    warnings = [record for record in log_records.records if record.levelno >= logging.WARNING]
    assert len(warnings) == 1
    assert "401" in warnings[0].getMessage()
    assert stats.cloud_available is False
    assert platform_auth_state.snapshot().unauthorized is True


def test_user_initiated_template_sync_raises_platform_401(tmp_path) -> None:
    """用户主动点「同步云端」遇到 401：向上抛出，由本地 API 转成「登录已过期」。"""
    platform = _UnauthorizedPlatform()
    service = TemplateService(
        platform=platform,
        workspace_dir=tmp_path,
        event_bus=EventBus(),
    )

    with pytest.raises(PlatformUnauthorized):
        service.refresh_cloud_index(raise_unauthorized=True)

    assert service.stats().cloud_available is False
