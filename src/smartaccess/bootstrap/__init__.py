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

    from smartaccess.desktop.shell.single_instance import SingleInstanceGuard
    from smartaccess.shared.logging import get_logger

    QApplication.instance() or QApplication(sys.argv)
    guard = SingleInstanceGuard()
    if guard.poke_existing():
        get_logger().info("SmartAccess 已在运行，唤醒已有实例窗口后本次启动退出")
        return 0
    guard.start()

    from smartaccess.desktop.shell.app import show_login_dialog

    if not show_login_dialog(settings):
        return 0

    facade = build_runtime_facade(settings)
    # Edge Evolution Runtime 随桌面启动：续接上一次未完成的灰度监控 / 启动恢复（candidate 被改动则自动回滚），
    # 并让 MCP 的 submit_proposal / get_evaluation_result 与「进化」页共用同一实例。
    _ = facade.evolution

    start_remote_task_listener(settings, facade=facade)
    start_heartbeat_reporter(settings, facade=facade)
    # Unified MCP（SD → SA）：句柄由门面持有，桌面「AI 接管」面板据此启停与展示状态；
    # 默认关闭且零开销，开启后才导入 mcp 并在后台线程监听 loopback:7010。
    facade.start_mcp_server()

    from smartaccess.desktop.shell.app import run_app

    return run_app(settings, facade, single_instance=guard)
