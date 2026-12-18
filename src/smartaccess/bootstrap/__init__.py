"""SmartAccess 启动与依赖装配入口。"""

from __future__ import annotations

from smartaccess.bootstrap.heartbeat import (
    HeartbeatReporter,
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

    from PyQt6.QtWidgets import QApplication

    from smartaccess.desktop.shell.app import resolve_ui_mode
    from smartaccess.desktop.shell.single_instance import SingleInstanceGuard
    from smartaccess.shared.logging import get_logger

    ui_mode = resolve_ui_mode()
    if ui_mode == "web" and QApplication.instance() is None:
        # QtWebEngine 要求在创建 QApplication 前共享 OpenGL 上下文
        from PyQt6.QtCore import Qt

        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    QApplication.instance() or QApplication(sys.argv)
    guard = SingleInstanceGuard()
    if guard.poke_existing():
        get_logger().info("SmartAccess 已在运行，唤醒已有实例窗口后本次启动退出")
        return 0
    guard.start()

    from smartaccess.desktop.shell.app import run_app

    def _build_runtime(current: AppSettings):
        """构造运行时门面并启动后台服务（登录成功后由装配器调用，只执行一次）。"""

        runtime = build_runtime_facade(current)
        start_remote_task_listener(current, facade=runtime)
        start_heartbeat_reporter(current, facade=runtime)
        return runtime

    if ui_mode == "web":
        # 网页化登录：先起只有登录页的应用，登录成功后再装配运行时。
        # 未配置平台或已有静态凭据时无需登录，直接装配。
        from smartaccess.shared.auth import needs_login

        facade = None if needs_login(settings) else _build_runtime(settings)
        return run_app(settings, facade, single_instance=guard, ui=ui_mode, runtime_builder=_build_runtime)

    from smartaccess.desktop.shell.app import show_login_dialog

    if not show_login_dialog(settings):
        return 0
    return run_app(settings, _build_runtime(settings), single_instance=guard, ui=ui_mode)
