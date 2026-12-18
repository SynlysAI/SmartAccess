"""启动 SmartAccess 桌面应用的便捷脚本。"""

from __future__ import annotations

import sys


def main() -> int:
    """加载配置并启动 SmartAccess 桌面应用。"""

    from smartaccess.bootstrap import run_desktop
    from smartaccess.shared.config import paths
    from smartaccess.shared.config.settings import AppSettings
    from smartaccess.shared.logging import configure_logging

    # 打包版首次启动：在用户数据目录准备好工作区，并从模板播一份 .env 供用户填写
    if paths.is_packaged():
        paths.ensure_data_dir()
        paths.seed_env_example()

    settings = AppSettings.from_env()
    logger = configure_logging(settings)
    logger.info("启动 SmartAccess 桌面应用")
    logger.info("运行模式: %s", "打包版" if paths.is_packaged() else "开发版")
    logger.info("数据目录: %s", paths.data_dir())
    logger.info("工作区目录: %s", settings.workspace_dir)
    logger.info(
        "SmartAccess 执行端 ID: %s",
        settings.device_id or "未配置",
    )
    logger.info("自动化提供者: %s", settings.automation_provider)
    logger.info("视觉提供者: %s", settings.vision_provider)
    logger.info("AI 文字模型: %s / %s", settings.ai_text_provider, settings.ai_text_model)
    logger.info("AI 多模态模型: %s / %s", settings.ai_vision_provider, settings.ai_vision_model)

    return run_desktop(settings)


if __name__ == "__main__":
    sys.exit(main())
