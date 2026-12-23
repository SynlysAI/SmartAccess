"""平台登录凭据的本机加密存储。

登录成功后把门户账号密码用 Windows DPAPI 加密后写到数据目录，供平台返回 401 时
自动重新登录使用。密文绑定当前 Windows 用户：换用户、换机器都解不开；
没有系统级加密能力的环境（非 Windows）直接不保存，绝不明文落盘。
"""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime
from pathlib import Path

from smartaccess.shared.config import paths
from smartaccess.shared.logging import get_logger

CREDENTIALS_DIR_NAME = "app_state"
CREDENTIALS_FILE_NAME = "platform_credentials.json"
FORMAT_VERSION = 1
# DPAPI 加密时禁止弹出任何系统界面，无人值守场景不能卡在弹窗上
CRYPTPROTECT_UI_FORBIDDEN = 0x01


def credentials_path() -> Path:
    """返回保存平台登录凭据的文件路径。

    Returns:
        数据目录下 app_state/platform_credentials.json 的路径。
    """

    return paths.data_dir() / CREDENTIALS_DIR_NAME / CREDENTIALS_FILE_NAME


def _dpapi_transform(data: bytes, *, protect: bool) -> bytes:
    """调用 Windows DPAPI 加密或解密一段字节。

    Args:
        data: 待加密的明文字节，或待解密的 DPAPI 密文。
        protect: True 表示加密，False 表示解密。

    Returns:
        加密后的密文，或解密后的明文字节。

    Raises:
        OSError: 系统库不可用或 DPAPI 调用失败。
        ValueError: 待处理的数据为空。
    """

    import ctypes
    from ctypes import wintypes

    if not data:
        raise ValueError("待处理的数据为空")

    class _DataBlob(ctypes.Structure):
        """DPAPI 使用的 {cbData, pbData} 字节块结构。"""

        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    function.argtypes = [
        ctypes.POINTER(_DataBlob),  # pDataIn
        ctypes.c_void_p,  # szDataDescr / ppszDataDescr：不需要描述，传 NULL
        ctypes.c_void_p,  # pOptionalEntropy：不加额外熵
        ctypes.c_void_p,  # pvReserved
        ctypes.c_void_p,  # pPromptStruct
        wintypes.DWORD,  # dwFlags
        ctypes.POINTER(_DataBlob),  # pDataOut
    ]
    function.restype = wintypes.BOOL

    source = (ctypes.c_char * len(data)).from_buffer_copy(data)
    input_blob = _DataBlob(
        len(data),
        ctypes.cast(source, ctypes.POINTER(ctypes.c_char)),
    )
    output_blob = _DataBlob()
    if not function(
        ctypes.byref(input_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(output_blob),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(output_blob.pbData, ctypes.c_void_p))


def save_credentials(username: str, password: str) -> bool:
    """把门户账号密码加密保存到本机。

    Args:
        username: 门户用户名。
        password: 门户密码（明文，只在内存里出现，写盘前先经 DPAPI 加密）。

    Returns:
        保存成功返回 True；没有系统级加密能力或写入失败时返回 False。
    """

    if not username or not password:
        return False
    if os.name != "nt":
        get_logger().warning(
            "当前系统没有可用的系统级加密能力，不保存登录密码，平台令牌过期后需要手动重新登录"
        )
        return False
    try:
        protected = _dpapi_transform(password.encode("utf-8"), protect=True)
    except (OSError, ValueError) as exc:
        get_logger().warning("登录密码加密失败，不保存: %s", exc)
        return False

    path = credentials_path()
    payload = {
        "version": FORMAT_VERSION,
        "username": username,
        "protected_password": base64.b64encode(protected).decode("ascii"),
        "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError as exc:
        get_logger().warning("登录密码保存失败: %s", exc)
        return False
    get_logger().info(
        "已加密保存用户 %s 的登录凭据（仅当前 Windows 用户可解密）", username
    )
    return True


def load_credentials() -> tuple[str, str] | None:
    """读取本机保存的门户账号密码。

    Returns:
        (用户名, 密码)；没有保存、文件损坏或解密失败时返回 None。
    """

    path = credentials_path()
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        get_logger().warning("读取保存的登录凭据失败: %s", exc)
        return None
    if not isinstance(raw, dict):
        return None
    username = str(raw.get("username") or "").strip()
    encoded = str(raw.get("protected_password") or "")
    if not username or not encoded:
        return None
    if os.name != "nt":
        return None
    try:
        password = _dpapi_transform(
            base64.b64decode(encoded, validate=True),
            protect=False,
        ).decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        get_logger().warning(
            "解密保存的登录凭据失败（可能换了 Windows 用户或文件已损坏），"
            "自动重新登录不可用: %s",
            exc,
        )
        return None
    return username, password


def clear_credentials() -> None:
    """删除本机保存的门户账号密码。"""

    path = credentials_path()
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        get_logger().warning("删除保存的登录凭据失败: %s", exc)
