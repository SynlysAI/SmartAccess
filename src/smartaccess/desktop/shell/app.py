"""Qt 应用启动。"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

from smartaccess import APP_NAME, __version__
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.logging import get_logger

if TYPE_CHECKING:
    from smartaccess.desktop.shell.main_window import MainWindow


_UI_ENV = "SMARTACCESS_UI"
_UI_MODES = {"qt", "web"}


def resolve_ui_mode() -> str:
    """读取界面模式：qt（旧 PyQt 界面）或 web（新 Web 界面）。

    Returns:
        规范化后的模式；未设置或未知值回退为 qt。
    """

    mode = os.environ.get(_UI_ENV, "qt").strip().lower()
    return mode if mode in _UI_MODES else "qt"


def _resolve_icon_path() -> Path | None:
    """解析应用图标路径，兼容开发环境和 PyInstaller/Nuitka 打包。

    Returns:
        图标文件路径；未找到时返回 None。
    """

    candidates: list[Path] = []

    # PyInstaller onefile 打包：sys._MEIPASS 指向临时解压目录
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "resource" / "icon.png")

    # Nuitka standalone / PyInstaller 目录模式：可执行文件同级 resource 目录
    candidates.append(Path(sys.argv[0]).resolve().parent / "resource" / "icon.png")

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


def _http_post_json(
    url: str,
    payload: dict,
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
) -> dict:
    """发送 JSON POST 请求。

    Args:
        url: 请求地址。
        payload: JSON 请求体。
        timeout: 超时秒数。
        headers: 可选 HTTP 头。

    Returns:
        JSON 响应字典。
    """

    import json
    from urllib.error import HTTPError, URLError
    from urllib.request import ProxyHandler, Request, build_opener

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request_headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        **(headers or {}),
    }
    req = Request(
        url,
        data=body,
        headers=request_headers,
        method="POST",
    )
    # SpecLabOS 是内网服务，强制直连，避免系统代理把请求绕到
    # 代理软件（如 Clash）导致每个请求多出数秒延迟（同 speclabos_client.py）
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:300]}")
    except URLError as exc:
        raise RuntimeError(f"无法连接: {exc.reason}")


def _register_smartaccess_node(settings: AppSettings, token: str) -> None:
    """登录后注册并校验当前 SmartAccess 执行端。

    Args:
        settings: 应用配置。
        token: 登录成功后获得的 SpecLabOS 访问令牌。
    """

    if not settings.device_id:
        raise RuntimeError("未配置 SMARTACCESS_DEVICE_ID，请先在 .env 中配置唯一执行端 ID。")

    from urllib.error import HTTPError, URLError
    import json

    from smartaccess.bootstrap.heartbeat import (
        build_device_info,
        build_machine_fingerprint,
    )

    base_url = (settings.speclabos_base_url or "").rstrip("/")
    payload = {
        "node_id": settings.device_id,
        "machine_fingerprint": build_machine_fingerprint(settings),
        "device_info": build_device_info(settings),
    }
    try:
        _http_post_json(
            f"{base_url}/api/smartaccess/nodes/register",
            payload,
            timeout=settings.speclabos_timeout_seconds,
            headers={"Authorization": f"Bearer {token}"},
        )
    except RuntimeError as exc:
        text = str(exc)
        if "HTTP 409" not in text:
            raise
        raise RuntimeError(
            "当前 SMARTACCESS_DEVICE_ID 已被另一台电脑注册。\n\n"
            f"冲突 ID：{settings.device_id}\n"
            "请修改 .env 中的 SMARTACCESS_DEVICE_ID 后重新登录，"
            "例如 pc-用户名-机器名。"
        ) from exc
    except (HTTPError, URLError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"执行端注册检查失败: {exc}") from exc


def show_login_dialog(settings: AppSettings) -> bool:
    """显示 SpecLabOS 统一门户登录框。

    Args:
        settings: 应用配置。

    Returns:
        登录成功返回 True。
    """

    if not settings.speclabos_base_url:
        get_logger().info("未配置 SPECLABOS_BASE_URL，跳过统一门户登录")
        return True

    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import (
        QDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    app = QApplication.instance() or QApplication(sys.argv)
    _set_windows_app_id()
    _configure_app_metadata(app)
    icon = _load_app_icon()
    if icon is not None:
        app.setWindowIcon(icon)

    from smartaccess.desktop.shell.theme import apply_theme
    apply_theme(app)

    dialog = QDialog()
    dialog.setWindowTitle("SmartAccess 登录")
    dialog.setModal(True)
    dialog.setMinimumWidth(420)
    dialog.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
    if icon is not None:
        dialog.setWindowIcon(icon)

    username_edit = QLineEdit()
    username_edit.setPlaceholderText("请输入统一门户用户名")
    username_edit.setClearButtonEnabled(True)

    password_edit = QLineEdit()
    password_edit.setEchoMode(QLineEdit.EchoMode.Password)
    password_edit.setPlaceholderText("请输入密码")

    status_label = QLabel("")
    status_label.setObjectName("FormError")
    status_label.setWordWrap(True)
    status_label.setVisible(False)
    # 隐藏时保留布局占位，避免显示登录/错误提示时窗口高度突变，
    # 在 Windows 上窗口 resize 的未绘制区域会闪现黑边。
    status_policy = status_label.sizePolicy()
    status_policy.setRetainSizeWhenHidden(True)
    status_label.setSizePolicy(status_policy)

    login_btn = QPushButton("登录")
    login_btn.setDefault(False)
    login_btn.setAutoDefault(False)

    # ---- 构建 UI ----
    root = QVBoxLayout(dialog)
    root.setContentsMargins(28, 28, 28, 28)
    root.setSpacing(18)

    # 头部
    header = QWidget()
    header_layout = QVBoxLayout(header)
    header_layout.setContentsMargins(0, 0, 0, 0)
    header_layout.setSpacing(6)
    title_label = QLabel("SmartAccess")
    title_label.setObjectName("AppTitle")
    header_layout.addWidget(title_label)
    header_layout.addWidget(QLabel("实验室桌面执行端"))
    root.addWidget(header)

    # 卡片
    card = QFrame()
    card.setObjectName("Card")
    form = QVBoxLayout(card)
    form.setContentsMargins(22, 20, 22, 22)
    form.setSpacing(12)
    tip = QLabel("使用 SpecLabOS 统一门户账号登录 SmartAccess")
    tip.setObjectName("PageHint")
    tip.setWordWrap(True)
    form.addWidget(tip)

    def _field(label_text: str, editor: QLineEdit) -> QWidget:
        """构建表单字段。"""
        field = QWidget()
        layout = QVBoxLayout(field)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        lbl = QLabel(label_text)
        lbl.setObjectName("SectionTitle")
        layout.addWidget(lbl)
        layout.addWidget(editor)
        return field

    form.addWidget(_field("用户名", username_edit))
    form.addWidget(_field("密码", password_edit))

    register_link = QLabel(
        '<a href="https://speclabos.xmuzc.com/register"'
        ' style="color: #5b8def; text-decoration: none;">没有账号？点击注册</a>'
    )
    register_link.setOpenExternalLinks(True)
    register_link.setObjectName("PageHint")
    form.addWidget(register_link)

    form.addWidget(status_label)

    # 按钮
    actions = QHBoxLayout()
    actions.addStretch(1)
    cancel_btn = QPushButton("取消")
    cancel_btn.setObjectName("Secondary")
    cancel_btn.setAutoDefault(False)
    cancel_btn.clicked.connect(dialog.reject)
    actions.addWidget(cancel_btn)
    actions.addWidget(login_btn)
    form.addLayout(actions)

    root.addWidget(card)
    username_edit.setFocus()

    # ---- 登录逻辑 ----
    auth_result: dict | None = None

    def _set_busy(busy: bool) -> None:
        """切换登录中状态。"""
        username_edit.setEnabled(not busy)
        password_edit.setEnabled(not busy)
        login_btn.setEnabled(not busy)
        login_btn.setText("登录中..." if busy else "登录")
        if busy:
            status_label.setText("正在连接 SpecLabOS 统一门户...")
            status_label.setVisible(True)
        elif not status_label.text():
            status_label.setVisible(False)

    def _show_login_error(message: str) -> None:
        """在登录卡片中显示错误，并保留窗口供用户重试。

        Args:
            message: 需要展示给用户的错误信息。
        """

        _set_busy(False)
        status_label.setText(message)
        status_label.setVisible(True)
        password_edit.clear()
        password_edit.setFocus()

    def _do_login() -> None:
        """执行登录请求。"""
        nonlocal auth_result
        username = username_edit.text().strip()
        password = password_edit.text()
        if not username:
            _show_login_error("请输入用户名。")
            username_edit.setFocus()
            return
        if not password:
            _show_login_error("请输入密码。")
            password_edit.setFocus()
            return

        _set_busy(True)
        try:
            base_url = (settings.speclabos_base_url or "").rstrip("/")
            url = f"{base_url}/api/v1/auth/login"
            resp = _http_post_json(
                url,
                {"username": username, "password": password},
                timeout=settings.speclabos_timeout_seconds,
            )
        except Exception as exc:  # noqa: BLE001
            error_text = str(exc)
            if "HTTP 401" in error_text or "HTTP 403" in error_text:
                _show_login_error("用户名或密码错误，请重新输入。")
            else:
                get_logger().warning("SmartAccess 登录请求失败: %s", error_text)
                _show_login_error("登录请求失败，请检查网络或服务配置后重试。")
            return

        data = resp.get("data") if isinstance(resp, dict) else None
        if not isinstance(data, dict):
            _show_login_error("登录响应格式不合法，请稍后重试。")
            return
        token = str(data.get("token") or "").strip()
        user_payload = data.get("user")
        if not token or not isinstance(user_payload, dict):
            _show_login_error("登录响应缺少必要信息，请稍后重试。")
            return
        try:
            _register_smartaccess_node(settings, token)
        except Exception as exc:  # noqa: BLE001
            get_logger().warning("SmartAccess 执行端注册失败: %s", exc)
            _show_login_error(f"执行端注册失败：{exc}")
            return

        auth_result = {
            "token": token,
            "username": str(user_payload.get("username") or username),
            "role": str(user_payload.get("role") or ""),
            "organization": str(user_payload.get("organization") or ""),
        }
        dialog.accept()

    login_btn.clicked.connect(_do_login)
    password_edit.returnPressed.connect(_do_login)
    username_edit.returnPressed.connect(password_edit.setFocus)

    if dialog.exec() != QDialog.DialogCode.Accepted or auth_result is None:
        return False

    # 配置了静态 SPECLABOS_API_KEY 时优先使用静态令牌（永不过期），
    # 登录 token 有有效期，覆盖静态令牌会导致心跳与发布在过期后 401。
    if not settings.speclabos_api_key:
        settings.speclabos_api_key = auth_result["token"]
    settings.speclabos_username = auth_result["username"]
    settings.speclabos_user_role = auth_result["role"]
    settings.speclabos_user_organization = auth_result["organization"]
    settings.platform_provider = "real"
    get_logger().info("用户 %s 登录成功", auth_result["username"])
    return True


def _prompt_first_run_setup(window: MainWindow) -> None:
    """首次启动且尚未创建 .env 时，引导用户完成配置。

    Args:
        window: 已显示的主窗口，用户选择「去设置页」时切换到系统设置页。
    """

    box = QMessageBox(window)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle("首次使用：请先完成配置")
    box.setText(
        "检测到尚未创建配置文件 .env，当前各服务均运行在模拟模式，"
        "无法截图、识别和连接平台。\n\n"
        "任选一种方式完成配置：\n"
        "1. 打开「系统设置」页，填写设备 ID 与各服务连接信息，保存后重启软件生效；\n"
        "2. 将程序目录下的 .envexample 复制为 .env，修改 SMARTACCESS_DEVICE_ID "
        "并填入密钥后重启软件。"
    )
    go_button = box.addButton("去设置页", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("稍后再说", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is go_button:
        window.open_settings()


def run_app(
    settings: AppSettings,
    facade: object | None = None,
    single_instance: object | None = None,
    ui: str | None = None,
    runtime_builder: Callable[[AppSettings], object] | None = None,
) -> int:
    """启动 Qt 桌面应用。

    Args:
        settings: 应用配置。
        facade: 可选运行时门面；网页化登录未完成时为空。
        single_instance: 可选单实例守卫，主窗口创建后注册为唤醒目标。
        ui: 界面模式（qt/web）；为空时读取 SMARTACCESS_UI。
        runtime_builder: 可选运行时装配器；登录成功后在网页里装配运行时。

    Returns:
        Qt 应用退出码。
    """

    logger = get_logger()
    app = QApplication.instance() or QApplication(sys.argv)
    # 隐藏到托盘后应用不退出；关闭按钮走 MainWindow.closeEvent 显式 quit
    app.setQuitOnLastWindowClosed(False)
    _set_windows_app_id()
    _configure_app_metadata(app)
    icon = _load_app_icon()
    if icon is not None:
        app.setWindowIcon(icon)
    from smartaccess.desktop.shell.theme import apply_theme
    apply_theme(app)

    if (ui or resolve_ui_mode()) == "web":
        return _run_web_app(app, settings, facade, single_instance, icon, runtime_builder)

    from smartaccess.desktop.shell.main_window import MainWindow
    window = MainWindow(settings, facade=facade)
    if icon is not None:
        window.setWindowIcon(icon)
    window.show()
    logger.info("桌面主窗口已显示")
    if not AppSettings.env_file_exists():
        # 延后到事件循环启动后再弹，保证主窗口先完成渲染。
        QTimer.singleShot(0, lambda: _prompt_first_run_setup(window))
    if single_instance is not None:
        single_instance.set_target(window)
    return app.exec()


def _run_web_app(app: QApplication, settings: AppSettings, facade, single_instance, icon, runtime_builder=None) -> int:
    """启动本地 API 与 Web 承载窗口。

    Args:
        app: Qt 应用。
        settings: 应用配置。
        facade: 运行时门面；网页化登录未完成时为空。
        single_instance: 可选单实例守卫。
        icon: 应用图标。
        runtime_builder: 可选运行时装配器，登录成功后由认证端点调用。

    Returns:
        Qt 应用退出码。
    """

    from smartaccess.desktop.shell_bridge import QtShellBridge
    from smartaccess.desktop.web_window import WebWindow
    from smartaccess.runtime.api import ApiServer, create_app, new_token
    from smartaccess.runtime.api.auth import RuntimeBuilder
    from smartaccess.runtime.api.deps import attach_runtime
    from smartaccess.runtime.confirmation import ConfirmationBroker

    logger = get_logger()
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
    if not AppSettings.env_file_exists():
        QTimer.singleShot(0, lambda: _prompt_first_run_setup_web(window))
    if single_instance is not None:
        single_instance.set_target(window)
    code = app.exec()
    server.stop()
    broker.resolve_all(False)
    return code


def _prompt_first_run_setup_web(window) -> None:
    """首次启动且无 .env 时提示（前端同时显示引导横幅）。"""

    box = QMessageBox(window)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle("首次使用：请先完成配置")
    box.setText(
        "检测到尚未创建配置文件 .env，当前各服务均运行在模拟模式。\n"
        "可到「系统设置」页填写后保存。"
    )
    go_button = box.addButton("去设置页", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("稍后再说", QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is go_button:
        window.navigate_settings()
