"""支持 `python -m smartaccess` 启动桌面应用，`python -m smartaccess serve` 启动浏览器开发模式 API。"""

from __future__ import annotations

import argparse
from pathlib import Path

from smartaccess.bootstrap import build_runtime_facade, run_desktop
from smartaccess.shared.config.settings import AppSettings
from smartaccess.shared.logging import configure_logging

DEV_PORT = 7001


def build_dev_app(
    *,
    static_dir: Path | None = None,
    trusted_hosts: tuple[str, ...] = ("127.0.0.1", "localhost"),
):
    """构建浏览器开发模式使用的 API 应用（跳过令牌、不依赖 Qt）。

    Args:
        static_dir: 前端静态目录；为空时自动解析。
        trusted_hosts: 允许的 Host 头。

    Returns:
        FastAPI 应用。
    """

    from smartaccess.runtime.api import create_app
    from smartaccess.runtime.api.deps import attach_runtime
    from smartaccess.runtime.api.shell_bridge import BrowserShellBridge
    from smartaccess.runtime.confirmation import ConfirmationBroker

    settings = AppSettings.from_env()
    configure_logging(settings)
    facade = build_runtime_facade(settings)
    app = create_app(
        token="dev",
        dev=True,
        static_dir=static_dir,
        trusted_hosts=trusted_hosts,
        subscribe=facade.subscribe,
    )
    attach_runtime(
        app,
        settings=settings,
        facade=facade,
        broker=ConfirmationBroker(),
        shell=BrowserShellBridge(),
    )
    return app


def serve(*, port: int = DEV_PORT) -> int:
    """在当前进程运行 API 服务供前端开发调试。

    Args:
        port: 监听端口。

    Returns:
        进程退出码。
    """

    import uvicorn

    app = build_dev_app()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
    return 0


def main(argv: list[str] | None = None) -> int:
    """加载配置并启动桌面应用或浏览器开发模式。"""

    parser = argparse.ArgumentParser(prog="smartaccess")
    sub = parser.add_subparsers(dest="command")
    serve_parser = sub.add_parser("serve", help="只启动本地 API（浏览器开发模式）")
    serve_parser.add_argument("--port", type=int, default=DEV_PORT)
    args = parser.parse_args(argv)
    if args.command == "serve":
        return serve(port=args.port)

    settings = AppSettings.from_env()
    logger = configure_logging(settings)
    logger.info("通过 python -m smartaccess 启动")
    logger.info("SmartAccess 执行端 ID: %s", settings.device_id or "未配置")
    return run_desktop(settings)


if __name__ == "__main__":
    raise SystemExit(main())
