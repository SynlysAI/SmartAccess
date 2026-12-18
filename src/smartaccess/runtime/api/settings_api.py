"""系统设置端点：读取、保存用户覆盖与热更新默认值。"""

from __future__ import annotations

import getpass
import re
import socket
import time
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel

from smartaccess.runtime.api.deps import get_facade
from smartaccess.shared.config.settings import AppSettings

router = APIRouter(prefix="/api/settings")

HOT_APPLY_KEYS = {
    "SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS",
    "SMARTACCESS_DEFAULT_OCR_TIMEOUT_SECONDS",
    "SMARTACCESS_DEFAULT_OCR_POLL_INTERVAL_SECONDS",
    "SMARTACCESS_DEFAULT_PRECHECK_IMAGE_THRESHOLD",
}

# 键：(分区, 标签, 控件类型, 选项, 取值属性)
SETTING_FIELDS: dict[str, tuple[str, str, str, list[str], str]] = {
    "SMARTACCESS_LOG_LEVEL": ("basic", "日志级别", "select", ["DEBUG", "INFO", "WARNING", "ERROR"], "log_level"),
    "SMARTACCESS_DEVICE_ID": ("basic", "执行端设备 ID", "text", [], "device_id"),
    "SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS": ("defaults", "动作后等待（秒）", "number", [], "default_action_wait_seconds"),
    "SMARTACCESS_DEFAULT_OCR_TIMEOUT_SECONDS": ("defaults", "OCR 识别超时（秒）", "number", [], "default_ocr_timeout_seconds"),
    "SMARTACCESS_DEFAULT_OCR_POLL_INTERVAL_SECONDS": ("defaults", "OCR 轮询间隔（秒）", "number", [], "default_ocr_poll_interval_seconds"),
    "SMARTACCESS_DEFAULT_PRECHECK_IMAGE_THRESHOLD": ("defaults", "执行前图像相似度", "number", [], "default_precheck_image_threshold"),
    "SMARTACCESS_OCR_MODE": ("ocr", "OCR 模式", "select", ["local", "paddleocr-vl", "paddlex"], "ocr_mode"),
    "SMARTACCESS_OCR_API_URL": ("ocr", "OCR API 地址", "text", [], "ocr_api_url"),
    "SMARTACCESS_AI_TEXT_BASE_URL": ("ai", "文字模型 Base URL", "text", [], "ai_text_base_url"),
    "SMARTACCESS_AI_TEXT_MODEL": ("ai", "文字模型", "text", [], "ai_text_model"),
    "SMARTACCESS_AI_TEXT_API_KEY": ("ai", "文字模型 API Key", "password", [], "ai_text_api_key"),
    "SMARTACCESS_AI_TEXT_TIMEOUT_SECONDS": ("ai", "文字模型请求超时（秒）", "number", [], "ai_text_timeout_seconds"),
    "SMARTACCESS_AI_VISION_BASE_URL": ("ai", "多模态模型 Base URL", "text", [], "ai_vision_base_url"),
    "SMARTACCESS_AI_VISION_MODEL": ("ai", "多模态模型", "text", [], "ai_vision_model"),
    "SMARTACCESS_AI_VISION_API_KEY": ("ai", "多模态模型 API Key", "password", [], "ai_vision_api_key"),
    "SMARTACCESS_AI_VISION_TIMEOUT_SECONDS": ("ai", "多模态模型请求超时（秒）", "number", [], "ai_vision_timeout_seconds"),
    "SMARTACCESS_AI_VISION_ENABLE_THINKING": ("ai", "启用模型思考模式", "switch", [], "ai_vision_enable_thinking"),
    "SPECLABOS_BASE_URL": ("platform", "平台地址", "text", [], "speclabos_base_url"),
    "SPECLABOS_API_KEY": ("platform", "平台 API Key", "password", [], "speclabos_api_key"),
    "SPECLABOS_DATAHUB_KEY": ("platform", "DataHub Key", "password", [], "speclabos_datahub_key"),
    "SPECLABOS_TIMEOUT_SECONDS": ("platform", "平台请求超时（秒）", "number", [], "speclabos_timeout_seconds"),
    "SMARTACCESS_RABBITMQ_ENABLED": ("network", "启用 RabbitMQ 远程任务", "switch", [], "rabbitmq_enabled"),
    "SMARTACCESS_RABBITMQ_HOST": ("network", "RabbitMQ 主机", "text", [], "rabbitmq_host"),
    "SMARTACCESS_RABBITMQ_PORT": ("network", "RabbitMQ 端口", "number", [], "rabbitmq_port"),
    "SMARTACCESS_RABBITMQ_USERNAME": ("network", "RabbitMQ 用户名", "text", [], "rabbitmq_username"),
    "SMARTACCESS_RABBITMQ_PASSWORD": ("network", "RabbitMQ 密码", "password", [], "rabbitmq_password"),
    "SMARTACCESS_EDGE_API_HOST": ("network", "Edge API 主机", "text", [], "edge_api_host"),
    "SMARTACCESS_EDGE_API_PORT": ("network", "Edge API 端口", "number", [], "edge_api_port"),
    "SMARTACCESS_UDP_HOST": ("network", "UDP 主机", "text", [], "udp_host"),
    "SMARTACCESS_UDP_PORT": ("network", "UDP 端口", "number", [], "udp_port"),
    "SMARTACCESS_UDP_TIMEOUT_SECONDS": ("network", "UDP 超时（秒）", "number", [], "udp_timeout_seconds"),
}
# 高级项：默认折叠。静态 Key 只在无人值守执行端（不登录）时才需要；普通用户走账号密码登录
ADVANCED_KEYS = {
    "SPECLABOS_API_KEY",
    "SPECLABOS_DATAHUB_KEY",
}
# 保存时派生写入的兼容键（不单独展示）
DERIVED_KEYS = {
    "SMARTACCESS_VISION_PROVIDER": "SMARTACCESS_OCR_MODE",
    "SMARTACCESS_VISION_API_URL": "SMARTACCESS_OCR_API_URL",
}


class SettingsUpdateRequest(BaseModel):
    """保存设置请求。"""

    overrides: dict[str, str]
    workspace_dir: str = ""


class ImportEnvRequest(BaseModel):
    """导入 .env 请求。"""

    path: str


def _bool_text(value: object) -> str:
    """布尔值转配置文本。"""

    return "true" if bool(value) else "false"


def _value_of(settings: AppSettings, key: str) -> str:
    spec = SETTING_FIELDS.get(key)
    if spec is None:
        return ""
    raw = getattr(settings, spec[4])
    if isinstance(raw, bool):
        return _bool_text(raw)
    if raw is None:
        return ""
    return str(raw)


@router.get("")
def get_settings(request: Request) -> dict:
    """返回当前生效的设置值、可编辑键、选项与文件位置。"""

    facade = get_facade(request)
    current = AppSettings.from_env()
    values = {key: _value_of(current, key) for key in SETTING_FIELDS}
    for target, source in DERIVED_KEYS.items():
        values[target] = values[source]
    return {
        "values": values,
        "options": {key: spec[3] for key, spec in SETTING_FIELDS.items() if spec[3]},
        "fields": {
            key: {"section": spec[0], "label": spec[1], "kind": spec[2]}
            for key, spec in SETTING_FIELDS.items()
        },
        "editable_keys": list(SETTING_FIELDS) + list(DERIVED_KEYS),
        "advanced_keys": sorted(ADVANCED_KEYS),
        "restart_required_keys": sorted(set(SETTING_FIELDS) - HOT_APPLY_KEYS),
        "hot_apply_keys": sorted(HOT_APPLY_KEYS),
        "env_file": str(AppSettings._env_file_path()),  # noqa: SLF001 - 复用默认 .env 路径解析
        "env_file_exists": AppSettings.env_file_exists(),
        "workspace_dir": str(current.workspace_dir.resolve()),
        "user_settings_path": str(AppSettings.user_settings_path(facade.workspace_dir())),
    }


@router.put("")
def save_settings(payload: SettingsUpdateRequest, request: Request) -> dict:
    """保存用户覆盖与工作区目录；4 个默认值立即生效，其余提示重启。"""

    facade = get_facade(request)
    workspace_text = payload.workspace_dir.strip()
    if not workspace_text:
        raise ValueError("请选择有效的工作区目录")
    overrides = dict(payload.overrides)
    device_id = overrides.get("SMARTACCESS_DEVICE_ID", "").strip()
    if not device_id:
        raise ValueError("请填写执行端设备 ID：每台电脑唯一，用于平台识别本机")
    workspace_dir = Path(workspace_text).expanduser()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    AppSettings.save_env_value("SMARTACCESS_WORKSPACE_DIR", str(workspace_dir.resolve()))
    ocr_mode = overrides.get("SMARTACCESS_OCR_MODE", "")
    overrides["SMARTACCESS_VISION_PROVIDER"] = "local" if ocr_mode == "local" else "api"
    overrides["SMARTACCESS_VISION_API_URL"] = overrides.get("SMARTACCESS_OCR_API_URL", "")
    path = AppSettings.save_user_overrides(workspace_dir, overrides)
    _apply_runtime_defaults(facade.settings(), AppSettings.from_env())
    return {"ok": True, "path": str(path), "restart_required": True}


@router.post("/import-env")
def import_env(payload: ImportEnvRequest, request: Request) -> dict:
    """用选中的 .env 替换当前配置，并清除会盖住它的用户覆盖。

    Args:
        payload: 待导入的 .env 路径。
        request: 当前请求。

    Returns:
        导入结果，含写入路径与识别到的配置项数量。

    Raises:
        ValueError: 文件不存在、不是 .env，或没有可导入的配置项。
    """

    source = Path(payload.path.strip()).expanduser()
    # 文件名恰好是「.env」时没有扩展名，按文件名放行
    named_env = source.name.lower() == ".env" or source.suffix.lower() == ".env"
    if not named_env or not source.is_file():
        raise ValueError("请选择一个 .env 文件")
    imported = AppSettings._read_env_file(source)  # noqa: SLF001 - 复用 .env 解析
    if not imported:
        raise ValueError("所选文件没有可导入的配置项")
    target = AppSettings._env_file_path()  # noqa: SLF001 - 复用默认 .env 路径解析
    target.parent.mkdir(parents=True, exist_ok=True)
    text = source.read_text(encoding="utf-8")
    target.write_text(text if text.endswith(("\n", "\r\n")) else text + "\n", encoding="utf-8")
    AppSettings.clear_user_overrides(get_facade(request).workspace_dir())
    return {"ok": True, "path": str(target), "imported": len(imported), "restart_required": True}


@router.post("/reset")
def reset_settings(request: Request) -> dict:
    """清除用户覆盖，回退到 .env。"""

    facade = get_facade(request)
    AppSettings.clear_user_overrides(facade.workspace_dir())
    _apply_runtime_defaults(facade.settings(), AppSettings.from_env())
    return {"ok": True}


def _suggest_device_id() -> str:
    """按「pc-用户名-机器名」生成执行端设备 ID 建议。

    Returns:
        只含字母、数字、点、下划线与连字符的建议值。
    """

    raw = f"pc-{getpass.getuser()}-{socket.gethostname()}"
    return re.sub(r"[^A-Za-z0-9._-]+", "-", raw).lower()


@router.get("/suggest-device-id")
def suggest_device_id() -> dict:
    """返回执行端设备 ID 建议。"""

    return {"device_id": _suggest_device_id()}


class AiTestRequest(BaseModel):
    """AI 连接测试请求。"""

    base_url: str
    model: str
    api_key: str
    timeout_seconds: float = 15.0
    vision: bool = False


@router.post("/test-ai")
def test_ai(payload: AiTestRequest) -> dict:
    """向 OpenAI 兼容接口发一条最小请求，验证地址、模型与 Key 可用。

    Args:
        payload: 连接参数；vision 为 True 时走多模态接口格式。

    Returns:
        含耗时、模型回复与所用接口类型的字典。

    Raises:
        ValueError: 参数缺失或请求失败，message 为面向用户的原因。
    """

    base_url = payload.base_url.strip().rstrip("/")
    model = payload.model.strip()
    api_key = payload.api_key.strip()
    if not base_url:
        raise ValueError("请填写模型 Base URL")
    if not model:
        raise ValueError("请填写模型名称")
    if not api_key:
        raise ValueError("请填写 API Key")
    from smartaccess.runtime.adapters.ai_generator import SmartAccessAiGenerator

    generator = SmartAccessAiGenerator(
        api_key=api_key,
        base_url=base_url,
        model=model,
        provider="openai",
        timeout_seconds=payload.timeout_seconds,
        supports_images=payload.vision,
    )
    started = time.perf_counter()
    try:
        reply = generator.ping()
    except Exception as exc:  # noqa: BLE001 - 把底层异常转成用户可读的提示
        raise ValueError(f"连接失败：{exc}") from exc
    elapsed = round((time.perf_counter() - started) * 1000)
    return {"ok": True, "elapsed_ms": elapsed, "reply": reply, "mode": generator.generator_label()}


def _apply_runtime_defaults(current: AppSettings, reloaded: AppSettings) -> None:
    """把无需重建 Provider 的默认值更新到当前进程。"""

    current.default_action_wait_seconds = reloaded.default_action_wait_seconds
    current.default_ocr_timeout_seconds = reloaded.default_ocr_timeout_seconds
    current.default_ocr_poll_interval_seconds = reloaded.default_ocr_poll_interval_seconds
    current.default_precheck_image_threshold = reloaded.default_precheck_image_threshold
