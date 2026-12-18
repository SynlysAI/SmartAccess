"""运行概览端点。"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Request

from smartaccess.runtime.api.deps import get_facade

router = APIRouter(prefix="/api")


@router.get("/dashboard")
def dashboard(request: Request) -> dict:
    """返回概览投影。"""

    projection = get_facade(request).dashboard()
    data = asdict(projection)
    data["devices"] = [
        {"device_id": device.device_id, "status": str(device.status)}
        for device in projection.devices
    ]
    return data
