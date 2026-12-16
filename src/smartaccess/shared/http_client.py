"""带稳定 CA 信任链的 HTTPS 请求工具。"""

from __future__ import annotations

import ssl
from urllib.request import HTTPSHandler, OpenerDirector, build_opener

try:  # pragma: no cover - optional dependency in packaged builds
    import certifi
except Exception:  # noqa: BLE001
    certifi = None  # type: ignore[assignment]


def https_context() -> ssl.SSLContext:
    """构建优先信任 certifi 根证书包的 HTTPS 上下文。

    Windows 上 Python 默认从系统证书存储枚举根证书，部分机器（未自动更新根证书、
    受组策略限制）缺少 GitHub 等站点的根证书，会报 CERTIFICATE_VERIFY_FAILED；
    certifi 自带的 Mozilla 根证书包不依赖系统存储。

    Returns:
        已配置信任链的 SSL 上下文；certifi 不可用时回退系统默认上下文。
    """

    if certifi is None:
        return ssl.create_default_context()
    cafile = certifi.where()
    if not cafile:
        return ssl.create_default_context()
    try:
        return ssl.create_default_context(cafile=cafile)
    except (ssl.SSLError, OSError):
        return ssl.create_default_context()


def build_https_opener() -> OpenerDirector:
    """构建使用 certifi 信任链、仍遵循系统代理设置的 opener。

    Returns:
        可替代 urlopen 使用的 opener，保留默认的代理、重定向与错误处理行为。
    """

    return build_opener(HTTPSHandler(context=https_context()))
