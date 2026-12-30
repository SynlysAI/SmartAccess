"""SmartAccess 执行端心跳上报器。

周期向 SpecLabOS 平台上报心跳,让平台知道本节点在线。
失败时静默重试,不影响本地运行;仅在配置了 SpecLabOS 平台地址时启动。
"""

from __future__ import annotations

import logging
import getpass
import hashlib
import platform
import socket
import threading
import time
import uuid
from typing import Any

from smartaccess import __version__
from smartaccess.runtime.application.ports import (
    PlatformClient,
    PlatformOffline,
    PlatformUnauthorized,
)
from smartaccess.shared.config.settings import AppSettings

logger = logging.getLogger(__name__)

DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 30
# 连续这么多次被平台 401 拒绝后进入退避，避免静态 Key 配错时每 30 秒刷一条 401
UNAUTHORIZED_BACKOFF_THRESHOLD = 5
# 退避期间的周期：5 分钟一拍；凭证变化或重新登录成功后恢复默认周期
UNAUTHORIZED_BACKOFF_INTERVAL_SECONDS = 300
# 等待下一拍时的唤醒切片：保证 stop()/resume() 不必等满整个周期
WAIT_SLICE_SECONDS = 1.0


def build_device_info(settings: AppSettings) -> dict[str, Any]:
    """从应用配置构造上报给平台的设备元信息。

    Args:
        settings: 应用配置。

    Returns:
        上报给平台的设备信息字典。
    """
    return {
        "hostname": socket.gethostname(),
        "username": getpass.getuser(),
        "platform": platform.platform(),
        "workspace_dir": str(settings.workspace_dir),
        "automation_provider": settings.automation_provider,
        "vision_provider": settings.vision_provider,
        "ocr_mode": settings.ocr_mode,
        "process_executor_provider": settings.process_executor_provider,
        "rabbitmq_enabled": settings.rabbitmq_enabled,
        "edge_api_host": settings.edge_api_host,
        "edge_api_port": settings.edge_api_port,
        "speclabos_base_url": settings.speclabos_base_url or "",
        "app_version": __version__,
    }


def build_machine_fingerprint(settings: AppSettings) -> str:
    """构造当前 SmartAccess 执行端机器指纹。

    Args:
        settings: 应用配置。

    Returns:
        基于主机信息和工作区路径生成的稳定指纹。
    """

    parts = [
        socket.gethostname(),
        getpass.getuser(),
        platform.node(),
        platform.system(),
        platform.machine(),
        str(uuid.getnode()),
    ]
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class HeartbeatReporter:
    """周期上报执行端心跳到 SpecLabOS 平台。

    仅当 ``node_id`` 非空(即配置了 ``SMARTACCESS_DEVICE_ID``)且平台客户端
    非 Stub 时才会真正上报;否则跳过,避免在未接入平台的本地模式下产生噪音。

    发送前先取平台凭证(静态 ``SPECLABOS_API_KEY`` 优先,其次登录令牌):为空时这一拍
    完全不发,只首次打一条 warning,之后循环继续,凭证出现后自动恢复。连续多次被平台
    401 拒绝后进入退避(5 分钟一拍),凭证变化或重新登录成功后恢复默认周期。
    """

    def __init__(
        self,
        *,
        platform: PlatformClient,
        settings: AppSettings,
        interval_seconds: int = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    ) -> None:
        """初始化心跳上报器。

        Args:
            platform: 平台客户端。
            settings: 应用配置；每次发送前都会重新取一次平台凭证。
            interval_seconds: 上报周期秒数。
        """
        self._platform = platform
        self._settings = settings
        self._node_id = settings.device_id or ""
        self._device_info = build_device_info(settings)
        self._interval = max(5, int(interval_seconds))
        self._backoff_interval = max(self._interval, UNAUTHORIZED_BACKOFF_INTERVAL_SECONDS)
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        # 连续被平台 401 拒绝的次数；成功一次即清零
        self._consecutive_unauthorized = 0
        # 是否处于 401 退避中
        self._in_backoff = False
        # 上一次发送时用的凭证，仅用于识别「凭证变了」，不打印内容
        self._last_credential = ""
        # 无凭证暂停是否已经告警过，避免每拍刷一条 warning
        self._missing_credential_warned = False

    @property
    def is_running(self) -> bool:
        """后台心跳线程是否在跑。"""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """启动后台心跳线程。"""
        if not self._node_id:
            logger.info("未配置 SMARTACCESS_DEVICE_ID,跳过心跳上报")
            return
        if self._thread is not None and self._thread.is_alive():
            return
        # 每个线程用自己的一套事件：stop() 后立刻 start() 时，上一个线程仍按自己的停止信号退出，
        # 不会因为共享事件被清空又活过来
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread = threading.Thread(
            target=self._loop,
            args=(self._stop_event, self._wake_event),
            name="smartaccess-heartbeat",
            daemon=True,
        )
        self._thread.start()
        logger.info(
            "SmartAccess 心跳上报已启动: node_id=%s, 周期=%ds",
            self._node_id,
            self._interval,
        )

    def stop(self) -> None:
        """停止后台心跳线程。"""
        self._stop_event.set()
        self._wake_event.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)

    def resume(self) -> None:
        """凭证恢复后立刻恢复心跳:退出 401 退避,线程已停则重新启动,并立即上报一拍。"""
        if self._in_backoff or self._consecutive_unauthorized:
            self._exit_backoff("凭证已恢复")
        if not self.is_running:
            self.start()
            return
        self._wake_event.set()

    def beat_once(self) -> bool:
        """立即上报一次心跳。

        没有可用凭证(未登录且未配置静态 ``SPECLABOS_API_KEY``)时这一拍完全不发。

        Returns:
            平台接收成功返回 True,否则 False。
        """
        if not self._node_id:
            return False
        credential = self._current_credential()
        if not credential:
            self._note_missing_credential()
            return False
        self._note_credential_change(credential)
        payload = {
            "node_id": self._node_id,
            "device_info": self._device_info,
            "heartbeat_interval_seconds": self._current_interval(),
        }
        try:
            ok = bool(self._platform.report_heartbeat(payload))
        except PlatformUnauthorized as exc:
            self._note_unauthorized(exc)
            return False
        except PlatformOffline as exc:
            logger.debug("心跳上报失败,平台离线: %s", exc)
            return False
        except Exception as exc:  # noqa: BLE001 - 心跳失败不能影响主流程
            logger.debug("心跳上报异常: %s", exc)
            return False
        if ok:
            self._note_success()
            logger.debug("心跳上报成功: node_id=%s", self._node_id)
        return ok

    def _current_credential(self) -> str:
        """取本次心跳要用的平台凭证。

        Returns:
            静态 ``SPECLABOS_API_KEY`` 或登录令牌；两者都没有时返回空字符串。
        """
        return (self._settings.platform_api_key() or "").strip()

    def _current_interval(self) -> int:
        """返回当前生效的上报周期。

        Returns:
            退避期间返回退避周期，否则返回默认周期。
        """
        return self._backoff_interval if self._in_backoff else self._interval

    def _note_missing_credential(self) -> None:
        """无凭证时暂停发送:首次打一条 warning,之后只打 debug,不再刷屏。"""
        if self._missing_credential_warned:
            logger.debug("仍未登录且未配置 SPECLABOS_API_KEY,心跳继续暂停")
            return
        self._missing_credential_warned = True
        logger.warning(
            "未登录且未配置 SPECLABOS_API_KEY,心跳已暂停;登录或配置凭证后自动恢复"
        )

    def _note_credential_change(self, credential: str) -> None:
        """识别凭证变化:变了就退出 401 退避,让新凭证立刻按默认周期重试。

        Args:
            credential: 本次心跳要用的凭证;只比较是否变化,不打印内容。
        """
        if self._missing_credential_warned:
            self._missing_credential_warned = False
            logger.info("已取得平台凭证,心跳恢复上报: node_id=%s", self._node_id)
        if credential == self._last_credential:
            return
        self._last_credential = credential
        if self._in_backoff or self._consecutive_unauthorized:
            self._exit_backoff("平台凭证已更新")

    def _note_unauthorized(self, exc: PlatformUnauthorized) -> None:
        """记录一次平台 401:首次告警(带平台 detail 与是否带了凭证),连续多次后进入退避。

        Args:
            exc: 平台客户端抛出的 401 异常。
        """
        self._consecutive_unauthorized += 1
        if exc.newly_detected:
            logger.warning(
                "心跳上报被平台拒绝（HTTP 401），请重新登录: %s；平台返回: %s；本次请求%s Authorization 凭证",
                exc,
                exc.detail,
                "已带" if exc.authenticated else "未带",
            )
        else:
            logger.debug("心跳上报仍被平台拒绝（HTTP 401）: %s", exc)
        if (
            not self._in_backoff
            and self._consecutive_unauthorized >= UNAUTHORIZED_BACKOFF_THRESHOLD
        ):
            self._in_backoff = True
            logger.warning(
                "心跳连续 %d 次被平台拒绝（HTTP 401），进入退避: 周期调整为 %ds，凭证更新或重新登录后恢复",
                self._consecutive_unauthorized,
                self._backoff_interval,
            )

    def _note_success(self) -> None:
        """心跳成功:清零 401 计数,若在退避中则恢复默认周期。"""
        was_in_backoff = self._in_backoff
        self._consecutive_unauthorized = 0
        if was_in_backoff:
            self._in_backoff = False
            logger.info("心跳已从 401 退避恢复,周期回到 %ds", self._interval)

    def _exit_backoff(self, reason: str) -> None:
        """退出 401 退避并复位计数。

        Args:
            reason: 退出退避的原因,写进日志便于现场判断。
        """
        self._in_backoff = False
        self._consecutive_unauthorized = 0
        logger.info("心跳退出 401 退避（%s）,周期恢复为 %ds", reason, self._interval)

    def _wait_interval(
        self,
        stop_event: threading.Event,
        wake_event: threading.Event,
        seconds: float,
    ) -> bool:
        """等待下一拍;``stop()`` 与 ``resume()`` 都会提前唤醒。

        Args:
            stop_event: 本线程的停止信号。
            wake_event: 本线程的唤醒信号。
            seconds: 需要等待的秒数。

        Returns:
            等待期间被要求停止返回 True;否则 False。
        """
        deadline = time.monotonic() + seconds
        while not stop_event.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            if wake_event.wait(min(remaining, WAIT_SLICE_SECONDS)):
                wake_event.clear()
                return stop_event.is_set()
        return True

    def _loop(self, stop_event: threading.Event, wake_event: threading.Event) -> None:
        """周期上报心跳,启动时立即上报一次,之后按当前生效的周期等待。

        Args:
            stop_event: 本线程的停止信号。
            wake_event: 本线程的唤醒信号。
        """
        while not stop_event.is_set():
            self.beat_once()
            if self._wait_interval(stop_event, wake_event, self._current_interval()):
                break


_ACTIVE_REPORTER: HeartbeatReporter | None = None
_ACTIVE_LOCK = threading.Lock()


def set_active_reporter(reporter: HeartbeatReporter | None) -> None:
    """登记进程内当前生效的心跳上报器,供应用状态与登录/退出登录流程取用。

    Args:
        reporter: 已启动的心跳上报器;没有启动心跳时传 None。
    """
    global _ACTIVE_REPORTER
    with _ACTIVE_LOCK:
        _ACTIVE_REPORTER = reporter


def get_active_reporter() -> HeartbeatReporter | None:
    """返回进程内当前生效的心跳上报器。

    Returns:
        心跳上报器;进程内没有启动过心跳时返回 None。
    """
    with _ACTIVE_LOCK:
        return _ACTIVE_REPORTER


def start_heartbeat_reporter(
    settings: AppSettings,
    *,
    platform: PlatformClient | None = None,
    facade=None,
    interval_seconds: int = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
) -> HeartbeatReporter | None:
    """启动 SmartAccess 心跳上报器。

    优先使用传入的 ``platform``;否则从 ``facade`` 提取;都没有则跳过。

    Args:
        settings: 应用配置。
        platform: 可选平台客户端;为空时从 facade 提取。
        facade: 可选运行时门面,用于提取 platform。
        interval_seconds: 上报周期秒数。

    Returns:
        已启动的心跳上报器;未启动时返回 None。
    """
    if platform is None and facade is not None:
        try:
            platform = facade.providers()["platform"]
        except Exception:  # noqa: BLE001
            platform = None
    if platform is None:
        logger.info("未提供平台客户端,跳过心跳上报")
        return None

    reporter = HeartbeatReporter(
        platform=platform,
        settings=settings,
        interval_seconds=interval_seconds,
    )
    reporter.start()
    return reporter
