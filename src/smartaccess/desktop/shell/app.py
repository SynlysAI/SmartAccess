"""Qt 应用启动：本地 API + Web 承载窗口。"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from smartaccess import APP_NAME, __version__
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.logging import get_logger


def _resolve_icon_path() -> Path | None:
    """解析应用图标路径，兼容开发环境和 PyInstaller/Nuitka 打包。

    Returns:
        图标路径；找不到时返回 None。
    """

    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        # PyInstaller onefile：资源在临时解压目录
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            candidates.append(Path(bundle) / "resource" / "icon.png")

    # Nuitka standalone / PyInstaller 目录模式：可执行文件同级 resource 目录
    candidates.append(Path(sys.executable).resolve().parent / "resource" / "icon.png")

    # 开发环境：从源文件路径向上查找项目根目录
    candidates.append(Path(__file__).resolve().parents[4] / "resource" / "icon.png")

    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _load_app_icon() -> QIcon | None:
    """加载桌面应用图标。

    Returns:
        图标对象；图标文件不存在或无效时返回 None。
    """
    icon_path = _resolve_icon_path()
    if icon_path is None:
        return None
    icon = QIcon(str(icon_path))
    return icon if not icon.isNull() else None


def _configure_app_metadata(app: QApplication) -> None:
    """配置 Qt 应用名称和版本元数据。

    Args:
        app: Qt 应用实例。
    """

    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)


def _set_windows_app_id() -> None:
    """设置 Windows 任务栏应用 ID。"""

    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "SmartAccess.Desktop"
        )
    except Exception:  # noqa: BLE001 - 图标归组失败不应阻断启动
        return


def run_app(
    settings: AppSettings,
    facade: object | None = None,
    single_instance: object | None = None,
    runtime_builder: Callable[[AppSettings], object] | None = None,
) -> int:
    """启动本地 API 与 Web 承载窗口。

    Args:
        settings: 应用配置。
        facade: 运行时门面；网页化登录未完成时为空。
        single_instance: 可选单实例守卫，主窗口创建后注册为唤醒目标。
        runtime_builder: 可选运行时装配器；登录成功后在网页里装配运行时。

    Returns:
        Qt 应用退出码。
    """

    from smartaccess.desktop.shell.theme import apply_theme

    logger = get_logger()
    app = QApplication.instance() or QApplication(sys.argv)
    # 隐藏到托盘后应用不退出；关闭按钮走 WebWindow.closeEvent 显式 quit
    app.setQuitOnLastWindowClosed(False)
    _set_windows_app_id()
    _configure_app_metadata(app)
    icon = _load_app_icon()
    if icon is not None:
        app.setWindowIcon(icon)
    apply_theme(app)

    from smartaccess.desktop.shell_bridge import QtShellBridge
    from smartaccess.desktop.web_window import WebWindow
    from smartaccess.runtime.api import ApiServer, create_app, new_token
    from smartaccess.runtime.api.auth import RuntimeBuilder
    from smartaccess.runtime.api.deps import attach_runtime
    from smartaccess.runtime.confirmation import ConfirmationBroker

    broker = ConfirmationBroker()
    shell = QtShellBridge()
    application = create_app(
        token=new_token(), subscribe=facade.subscribe if facade is not None else None
    )
    attach_runtime(application, settings=settings, facade=facade, broker=broker, shell=shell)
    server = ApiServer(application)
    port = server.start()
    url = f"http://127.0.0.1:{port}/"
    window = WebWindow(settings, facade, broker, shell, url)
    shell.set_window(window)
    if runtime_builder is not None:
        builder = RuntimeBuilder()
        builder.register(runtime_builder, on_built=window.attach_runtime)
        application.state.runtime_builder = builder

    def _collecting() -> bool:
        collector = getattr(application.state, "collector", None)
        return bool(collector is not None and collector.is_running)

    window.set_collecting_probe(_collecting)
    if icon is not None:
        window.setWindowIcon(icon)
    window.show()
    logger.info("Web 桌面主窗口已显示: %s", url)
    if single_instance is not None:
        single_instance.set_target(window)
    code = app.exec()
    server.stop()
    broker.resolve_all(False)
    return code

