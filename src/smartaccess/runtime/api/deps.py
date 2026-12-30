"""从应用状态取出运行时依赖。"""

from __future__ import annotations

from fastapi import HTTPException, Request

from smartaccess.runtime.api.shell_bridge import ShellBridge
from smartaccess.runtime.confirmation import ConfirmationBroker
from smartaccess.shared.config.settings import AppSettings


def attach_runtime(app, *, settings, facade, broker, shell: ShellBridge) -> None:
    """把运行时依赖挂到应用状态，并把确认中枢的状态变化接到 WebSocket 中枢。

    Args:
        app: FastAPI 应用。
        settings: 应用配置。
        facade: 运行时门面。
        broker: 人工确认中枢。
        shell: 原生壳桥接。
    """

    # 延迟导入：启动装配模块会反过来导入本包，顶层导入会成环
    from smartaccess.bootstrap.heartbeat import get_active_reporter

    app.state.settings = settings
    app.state.facade = facade
    app.state.broker = broker
    app.state.shell = shell
    # 心跳上报器由启动装配登记，登录/退出登录流程从应用状态取它
    app.state.heartbeat = get_active_reporter()
    if facade is not None and broker is not None:
        facade.set_confirm_handler(broker.handler)
    if broker is not None:
        hub = app.state.hub
        unsubscribe = getattr(app.state, "unsubscribe_confirm", None)
        if unsubscribe is not None:
            unsubscribe()
        app.state.unsubscribe_confirm = broker.subscribe(
            lambda pending, kind, confirmed: hub.publish(
                {
                    "type": f"confirmation.{kind}",
                    "request": pending.to_dict(),
                    "confirmed": confirmed,
                }
            )
        )


def get_facade(request: Request):
    """返回运行时门面；未装配时返回 503。"""

    facade = request.app.state.facade
    if facade is None:
        raise HTTPException(status_code=503, detail="运行时尚未就绪，请先完成登录")
    return facade


def get_settings(request: Request) -> AppSettings:
    """返回应用配置。"""

    return request.app.state.settings


def get_broker(request: Request) -> ConfirmationBroker:
    """返回人工确认中枢。"""

    return request.app.state.broker


def get_shell(request: Request) -> ShellBridge:
    """返回原生壳桥接。"""

    return request.app.state.shell
