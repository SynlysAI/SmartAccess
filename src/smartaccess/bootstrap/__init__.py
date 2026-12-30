"""SmartAccess 启动与依赖装配入口。"""

from __future__ import annotations

from smartaccess.bootstrap.heartbeat import (
    HeartbeatReporter,
    set_active_reporter,
    start_heartbeat_reporter,
)
from smartaccess.bootstrap.runtime import (
    build_edge_app,
    build_experiment_service,
    build_runtime_facade,
    serve_edge_api,
    start_remote_task_listener,
)
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.logging import configure_logging


def run_desktop(settings: AppSettings | None = None) -> int:
    """启动 SmartAccess 桌面工作台。

    Args:
        settings: 可选应用配置；为空时从环境变量和 .env 读取。

    Returns:
        Qt 应用退出码。
    """

    import sys

    settings = settings or AppSettings.from_env()
    configure_logging(settings)

    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication

    from smartaccess.desktop.shell.app import run_app
    from smartaccess.desktop.shell.single_instance import SingleInstanceGuard
    from smartaccess.shared.logging import get_logger

    if QApplication.instance() is None:
        # QtWebEngine 要求在创建 QApplication 前共享 OpenGL 上下文
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    QApplication.instance() or QApplication(sys.argv)
    guard = SingleInstanceGuard()
    if guard.poke_existing():
        get_logger().info("SmartAccess 已在运行，唤醒已有实例窗口后本次启动退出")
        return 0
    guard.start()

    def _build_runtime(current: AppSettings):
        """构造运行时门面并启动后台服务（登录成功后由装配器调用，只执行一次）。"""

        runtime = build_runtime_facade(current)
        start_remote_task_listener(current, facade=runtime)
        # 心跳上报器必须留下引用：登录成功要恢复、退出登录要停，丢弃返回值就没法控制它
        reporter = start_heartbeat_reporter(current, facade=runtime)
        set_active_reporter(reporter)
        return runtime

    # 登录改为软件内按需进行，启动时直接装配运行时，不再用登录页挡住主界面。
    facade = _build_runtime(settings)
    return run_app(settings, facade, single_instance=guard, runtime_builder=_build_runtime)
