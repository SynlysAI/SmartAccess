"""SmartAccess API 模块。"""

from smartaccess.runtime.api.app import create_app, new_token
from smartaccess.runtime.api.server import ApiServer

from .edge import create_edge_app, create_edge_router

__all__ = [
    "ApiServer",
    "create_app",
    "create_edge_app",
    "create_edge_router",
    "new_token",
]
