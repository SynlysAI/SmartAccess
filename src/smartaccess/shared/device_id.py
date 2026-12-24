"""执行端设备 ID 的本机检测。"""

from __future__ import annotations

import getpass
import re
import socket

# 平台只接受字母、数字、点、下划线与连字符，其余字符统一替换成连字符
UNSAFE_CHARACTERS = re.compile(r"[^A-Za-z0-9._-]+")


def detect_machine_device_id() -> str:
    """按「pc-用户名-机器名」生成本机执行端设备 ID。

    设置页的「检测本机」建议值与未配置设备 ID 时的默认值共用这一套规则。

    Returns:
        只含字母、数字、点、下划线与连字符的设备 ID；读不到系统用户名或主机名时返回空字符串。
    """

    try:
        raw = f"pc-{getpass.getuser()}-{socket.gethostname()}"
    except Exception:  # noqa: BLE001 - 读不到系统用户名或主机名时不能让配置加载失败
        return ""
    return UNSAFE_CHARACTERS.sub("-", raw).lower()
