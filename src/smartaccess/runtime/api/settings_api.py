"""系统设置端点：读取、保存用户覆盖与热更新默认值。"""

from __future__ import annotations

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
    "SMARTACCESS_AUTOMATION_PROVIDER": ("basic", "自动化 Provider", "select", ["real", "stub"], "automation_provider"),
    "SMARTACCESS_DEVICE_ID": ("basic", "执行端设备 ID", "text", [], "device_id"),
    "SMARTACCESS_DEFAULT_ACTION_WAIT_SECONDS": ("defaults", "动作后等待（秒）", "number", [], "default_action_wait_seconds"),
    "SMARTACCESS_DEFAULT_OCR_TIMEOUT_SECONDS": ("defaults", "OCR 识别超时（秒）", "number", [], "default_ocr_timeout_seconds"),
    "SMARTACCESS_DEFAULT_OCR_POLL_INTERVAL_SECONDS": ("defaults", "OCR 轮询间隔（秒）", "number", [], "default_ocr_poll_interval_seconds"),
    "SMARTACCESS_DEFAULT_PRECHECK_IMAGE_THRESHOLD": ("defaults", "执行前图像相似度", "number", [], "default_precheck_image_threshold"),
    "SMARTACCESS_OCR_MODE": ("ocr", "OCR 模式", "select", ["local", "paddleocr-vl", "paddlex", "stub"], "ocr_mode"),
    "SMARTACCESS_OCR_API_URL": ("ocr", "OCR API 地址", "text", [], "ocr_api_url"),
    "SMARTACCESS_AI_TEXT_PROVIDER": ("ai", "文字模型 Provider", "select", ["template", "deepseek", "codex", "qwen"], "ai_text_provider"),
    "SMARTACCESS_AI_TEXT_BASE_URL": ("ai", "文字模型 Base URL", "text", [], "ai_text_base_url"),
    "SMARTACCESS_AI_TEXT_MODEL": ("ai", "文字模型", "text", [], "ai_text_model"),
    "SMARTACCESS_AI_TEXT_API_KEY": ("ai", "文字模型 API Key", "password", [], "ai_text_api_key"),
    "SMARTACCESS_AI_TEXT_TIMEOUT_SECONDS": ("ai", "文字模型请求超时（秒）", "number", [], "ai_text_timeout_seconds"),
    "SMARTACCESS_AI_VISION_PROVIDER": ("ai", "多模态模型 Provider", "select", ["template", "codex", "qwen", "deepseek"], "ai_vision_provider"),
    "SMARTACCESS_AI_VISION_BASE_URL": ("ai", "多模态模型 Base URL", "text", [], "ai_vision_base_url"),
    "SMARTACCESS_AI_VISION_MODEL": ("ai", "多模态模型", "text", [], "ai_vision_model"),
    "SMARTACCESS_AI_VISION_API_KEY": ("ai", "多模态模型 API Key", "password", [], "ai_vision_api_key"),
    "SMARTACCESS_AI_VISION_TIMEOUT_SECONDS": ("ai", "多模态模型请求超时（秒）", "number", [], "ai_vision_timeout_seconds"),
    "SMARTACCESS_AI_VISION_ENABLE_THINKING": ("ai", "启用模型思考模式", "switch", [], "ai_vision_enable_thinking"),
    "SMARTACCESS_PLATFORM_PROVIDER": ("platform", "平台 Provider", "select", ["real", "stub"], "platform_provider"),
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
# 保存时派生写入的兼容键（不单独展示）
DERIVED_KEYS = {
    "SMARTACCESS_VISION_PROVIDER": "SMARTACCESS_OCR_MODE",
    "SMARTACCESS_VISION_API_URL": "SMARTACCESS_OCR_API_URL",
}


class SettingsUpdateRequest(BaseModel):
    """保存设置请求。"""

    overrides: dict[str, str]
    workspace_dir: str = ""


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
    workspace_dir = Path(workspace_text).expanduser()
    workspace_dir.mkdir(parents=True, exist_ok=True)
    AppSettings.save_env_value("SMARTACCESS_WORKSPACE_DIR", str(workspace_dir.resolve()))
    overrides = dict(payload.overrides)
    ocr_mode = overrides.get("SMARTACCESS_OCR_MODE", "")
    overrides["SMARTACCESS_VISION_PROVIDER"] = (
        "local" if ocr_mode == "local" else "stub" if ocr_mode == "stub" else "api"
    )
    overrides["SMARTACCESS_VISION_API_URL"] = overrides.get("SMARTACCESS_OCR_API_URL", "")
    path = AppSettings.save_user_overrides(workspace_dir, overrides)
    _apply_runtime_defaults(facade.settings(), AppSettings.from_env())
    return {"ok": True, "path": str(path), "restart_required": True}


@router.post("/reset")
def reset_settings(request: Request) -> dict:
    """清除用户覆盖，回退到 .env。"""

    facade = get_facade(request)
    AppSettings.clear_user_overrides(facade.workspace_dir())
    _apply_runtime_defaults(facade.settings(), AppSettings.from_env())
    return {"ok": True}


def _apply_runtime_defaults(current: AppSettings, reloaded: AppSettings) -> None:
    """把无需重建 Provider 的默认值更新到当前进程。"""

    current.default_action_wait_seconds = reloaded.default_action_wait_seconds
    current.default_ocr_timeout_seconds = reloaded.default_ocr_timeout_seconds
    current.default_ocr_poll_interval_seconds = reloaded.default_ocr_poll_interval_seconds
    current.default_precheck_image_threshold = reloaded.default_precheck_image_threshold
