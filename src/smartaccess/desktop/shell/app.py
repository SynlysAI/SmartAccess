"""Qt 应用启动。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from smartaccess import APP_NAME, __version__
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.logging import get_logger


class _HTTPStatusError(RuntimeError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"HTTP {status}: {detail}")
        self.status = status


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
        raise _HTTPStatusError(exc.code, detail[:300]) from exc
    except URLError as exc:
        raise RuntimeError(f"无法连接: {exc.reason}")


def _register_smartaccess_node(settings: AppSettings, token: str) -> None:
    """登录后注册并校验当前 SmartAccess 执行端。

    Args:
        settings: 应用配置。
        token: 登录成功后获得的 SpecLabOS 访问令牌。
    """

    if not settings.device_id:
        raise ValueError("请填写这台电脑的执行端 ID。")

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
    _http_post_json(
        f"{base_url}/api/smartaccess/nodes/register",
        payload,
        timeout=settings.speclabos_timeout_seconds,
        headers={"Authorization": f"Bearer {token}"},
    )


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

    device_id_edit = QLineEdit(settings.device_id)
    device_id_edit.setObjectName("LoginDeviceId")
    device_id_edit.setAccessibleName("执行端设备 ID")
    device_id_edit.setPlaceholderText("例如 lab-stm-pc01")
    device_id_managed = bool(os.getenv("SMARTACCESS_DEVICE_ID"))
    device_id_edit.setReadOnly(device_id_managed)
    device_id_edit.setClearButtonEnabled(not device_id_managed)

    status_label = QLabel("")
    status_label.setObjectName("FormError")
    status_label.setTextFormat(Qt.TextFormat.PlainText)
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
    form.addWidget(_field("执行端设备 ID", device_id_edit))
    device_hint = QLabel(
        "此 ID 由启动环境指定。" if device_id_managed else "每台电脑使用唯一 ID，已有配置会自动填入。"
    )
    device_hint.setObjectName("PageHint")
    device_hint.setWordWrap(True)
    form.addWidget(device_hint)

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
    if settings.device_id or device_id_managed:
        username_edit.setFocus()
    else:
        device_id_edit.setFocus()

    # ---- 登录逻辑 ----
    auth_result: dict | None = None

    def _set_busy(busy: bool) -> None:
        """切换登录中状态。"""
        username_edit.setEnabled(not busy)
        password_edit.setEnabled(not busy)
        device_id_edit.setEnabled(not busy)
        login_btn.setEnabled(not busy)
        login_btn.setText("登录中..." if busy else "登录")
        if busy:
            status_label.setText("正在连接 SpecLabOS 统一门户...")
            status_label.setVisible(True)
        elif not status_label.text():
            status_label.setVisible(False)

    def _show_login_error(message: str, *, edit_device_id: bool = False, keep_password: bool = False) -> None:
        """在登录卡片中显示错误，并保留窗口供用户重试。

        Args:
            message: 需要展示给用户的错误信息。
        """

        _set_busy(False)
        status_label.setText(message)
        status_label.setVisible(True)
        if not keep_password:
            password_edit.clear()
        if edit_device_id and not device_id_managed:
            device_id_edit.setFocus()
            device_id_edit.selectAll()
        else:
            password_edit.setFocus()

    def _do_login() -> None:
        """执行登录请求。"""
        nonlocal auth_result
        username = username_edit.text().strip()
        password = password_edit.text()
        device_id = device_id_edit.text().strip()
        if not device_id:
            message = (
                "启动环境中的执行端 ID 为空，请检查启动设置后重开软件。"
                if device_id_managed else "请先填写这台电脑的执行端设备 ID。"
            )
            _show_login_error(message, edit_device_id=True, keep_password=True)
            return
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
            if isinstance(exc, _HTTPStatusError) and exc.status in (401, 403):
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
        registration = settings.model_copy(update={"device_id": device_id})
        try:
            _register_smartaccess_node(registration, token)
        except _HTTPStatusError as exc:
            if exc.status == 409:
                instructions = (
                    "此 ID 由启动环境指定，请修改启动设置后重开软件。"
                    if device_id_managed else "请在上方填写这台电脑的唯一 ID，再点「登录」。"
                )
                _show_login_error(f"执行端 ID「{device_id}」已被占用。\n{instructions}",
                                  edit_device_id=True, keep_password=True)
            else:
                get_logger().warning("SmartAccess 执行端注册失败: HTTP %s", exc.status)
                _show_login_error("执行端注册失败，请检查平台服务后重试。", keep_password=True)
            return
        except Exception as exc:  # noqa: BLE001
            get_logger().warning("SmartAccess 执行端注册失败: %s", exc)
            _show_login_error("执行端注册失败，请检查网络或平台服务后重试。", keep_password=True)
            return
        if device_id != settings.device_id:
            try:
                AppSettings.update_user_overrides(settings.workspace_dir, {"SMARTACCESS_DEVICE_ID": device_id})
            except (OSError, ValueError) as exc:
                get_logger().warning("保存执行端 ID 失败: %s", exc)
                _show_login_error("无法保存执行端 ID，请检查工作区的设置文件和写入权限后重试。",
                                  edit_device_id=True, keep_password=True)
                return
            settings.device_id = device_id

        auth_result = {
            "token": token,
            "username": str(user_payload.get("username") or username),
            "role": str(user_payload.get("role") or ""),
            "organization": str(user_payload.get("organization") or ""),
        }
        dialog.accept()

    login_btn.clicked.connect(_do_login)
    password_edit.returnPressed.connect(_do_login)
    device_id_edit.returnPressed.connect(_do_login)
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
    get_logger().info("用户 %s 登录成功，执行端 ID: %s", auth_result["username"], settings.device_id)
    return True


def run_app(
    settings: AppSettings,
    facade: object | None = None,
    single_instance: object | None = None,
) -> int:
    """启动 Qt 桌面应用。

    Args:
        settings: 应用配置。
        facade: 可选运行时门面。
        single_instance: 可选单实例守卫，主窗口创建后注册为唤醒目标。

    Returns:
        Qt 应用退出码。
    """

    logger = get_logger()
    app = QApplication.instance() or QApplication(sys.argv)
    # 主窗口关闭后最小化到系统托盘继续后台运行，退出走托盘菜单
    app.setQuitOnLastWindowClosed(False)
    _set_windows_app_id()
    _configure_app_metadata(app)
    icon = _load_app_icon()
    if icon is not None:
        app.setWindowIcon(icon)
    from smartaccess.desktop.shell.theme import apply_theme
    apply_theme(app)

    from smartaccess.desktop.shell.main_window import MainWindow
    window = MainWindow(settings, facade=facade)
    if icon is not None:
        window.setWindowIcon(icon)
    window.show()
    logger.info("桌面主窗口已显示")
    if single_instance is not None:
        single_instance.set_target(window)
    return app.exec()
