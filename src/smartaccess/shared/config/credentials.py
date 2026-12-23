"""平台登录凭据的本机加密存储。

登录成功后把账号密码用 Windows DPAPI 加密后写到数据目录，供平台返回 401 时
自动重新登录使用。凭据按登录方式分条目保存：门户账号一条（用户名 + 密码）、
OpenEVA 账号一条（邮箱 + 密码），两种方式互不覆盖。密文绑定当前 Windows 用户：
换用户、换机器都解不开；没有系统级加密能力的环境（非 Windows）直接不保存密码，
绝不明文落盘。

文件格式（version 2）::

    {
        "version": 2,
        "active_method": "portal" | "openeva",   # 最近一次成功登录的方式
        "entries": {
            "portal": {"account": "...", "protected_password": "...", "saved_at": "..."},
            "openeva": {"account": "...", "protected_password": "...", "saved_at": "..."}
        }
    }

读取时兼容 version 1（顶层 username + protected_password 视为门户账号条目），
已有用户升级后自动续期照常可用；下一次保存时整体写成 version 2。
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
FORMAT_VERSION = 2
# 统一门户账号登录方式标识：账号是用户名
LOGIN_METHOD_PORTAL = "portal"
# OpenEVA（plane）账号登录方式标识：账号是邮箱
LOGIN_METHOD_OPENEVA = "openeva"
LOGIN_METHODS = (LOGIN_METHOD_PORTAL, LOGIN_METHOD_OPENEVA)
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


def _read_state() -> dict:
    """读取凭据文件并整理成统一结构（兼容 version 1）。

    Returns:
        含 active_method 与 entries 的字典；文件不存在、损坏或格式不认识时返回空状态。
    """

    state: dict = {"active_method": LOGIN_METHOD_PORTAL, "entries": {}}
    path = credentials_path()
    if not path.is_file():
        return state
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        get_logger().warning("读取保存的登录凭据失败: %s", exc)
        return state
    if not isinstance(raw, dict):
        return state

    entries = raw.get("entries")
    if isinstance(entries, dict):
        for method in LOGIN_METHODS:
            entry = entries.get(method)
            if not isinstance(entry, dict):
                continue
            account = str(entry.get("account") or "").strip()
            encoded = str(entry.get("protected_password") or "")
            if account and encoded:
                state["entries"][method] = {
                    "account": account,
                    "protected_password": encoded,
                    "saved_at": str(entry.get("saved_at") or ""),
                }
        active = str(raw.get("active_method") or "")
        if active in LOGIN_METHODS:
            state["active_method"] = active
        return state

    # version 1：顶层就是一条门户账号凭据，按门户账号条目处理
    account = str(raw.get("username") or "").strip()
    encoded = str(raw.get("protected_password") or "")
    if account and encoded:
        state["entries"][LOGIN_METHOD_PORTAL] = {
            "account": account,
            "protected_password": encoded,
            "saved_at": str(raw.get("saved_at") or ""),
        }
    return state


def _write_state(state: dict) -> bool:
    """把凭据状态按 version 2 格式写回文件。

    Args:
        state: 含 active_method 与 entries 的字典。

    Returns:
        写入成功返回 True；目录不可写等写入失败时返回 False。
    """

    path = credentials_path()
    payload = {
        "version": FORMAT_VERSION,
        "active_method": state["active_method"],
        "entries": state["entries"],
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
        get_logger().warning("登录凭据保存失败: %s", exc)
        return False
    return True


def load_active_method() -> str:
    """读取最近一次成功登录的方式。

    Returns:
        登录方式标识；没有记录或记录不认识时返回门户账号。
    """

    return _read_state()["active_method"]


def save_credentials(
    account: str,
    password: str,
    method: str = LOGIN_METHOD_PORTAL,
) -> bool:
    """按登录方式加密保存账号密码，并把该方式记为最近一次成功登录的方式。

    保存失败时仍会把该方式记为当前方式，并清掉它此前保存的旧密码，避免自动重新登录
    用旧密码或别的账号悄悄换掉当前身份；另一种方式的凭据不受影响。

    Args:
        account: 门户用户名或 OpenEVA 邮箱。
        password: 登录密码（明文，只在内存里出现，写盘前先经 DPAPI 加密）。
        method: 登录方式，门户账号或 OpenEVA 账号。

    Returns:
        密码加密并写盘成功返回 True；没有系统级加密能力、加密失败或写入失败时返回 False。
    """

    if method not in LOGIN_METHODS:
        get_logger().warning("未知的登录方式 %s，不保存登录凭据", method)
        return False

    state = _read_state()
    state["active_method"] = method
    saved = False
    if not account or not password:
        get_logger().warning("账号或密码为空，不保存登录密码")
    elif os.name != "nt":
        get_logger().warning(
            "当前系统没有可用的系统级加密能力，不保存登录密码，平台令牌过期后需要手动重新登录"
        )
    else:
        try:
            protected = _dpapi_transform(password.encode("utf-8"), protect=True)
        except (OSError, ValueError) as exc:
            get_logger().warning("登录密码加密失败，不保存: %s", exc)
        else:
            state["entries"][method] = {
                "account": account,
                "protected_password": base64.b64encode(protected).decode("ascii"),
                "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            saved = True

    if not saved:
        # 这次登录的密码没落盘：清掉该方式此前保存的旧密码，避免自动重新登录用旧密码
        state["entries"].pop(method, None)
    if not _write_state(state):
        return False
    if saved:
        get_logger().info(
            "已加密保存用户 %s 的登录凭据（仅当前 Windows 用户可解密）", account
        )
    return saved


def load_credentials(method: str = LOGIN_METHOD_PORTAL) -> tuple[str, str] | None:
    """读取指定登录方式保存的账号密码。

    Args:
        method: 登录方式，门户账号或 OpenEVA 账号。

    Returns:
        (账号, 密码)；没有保存、文件损坏或解密失败时返回 None。
    """

    entry = _read_state()["entries"].get(method)
    if entry is None:
        return None
    if os.name != "nt":
        return None
    try:
        password = _dpapi_transform(
            base64.b64decode(entry["protected_password"], validate=True),
            protect=False,
        ).decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        get_logger().warning(
            "解密保存的登录凭据失败（可能换了 Windows 用户或文件已损坏），"
            "自动重新登录不可用: %s",
            exc,
        )
        return None
    return entry["account"], password


def clear_credentials(method: str | None = None) -> None:
    """删除本机保存的登录凭据。

    Args:
        method: 只删指定登录方式的凭据；为空时删除全部。
    """

    path = credentials_path()
    if method is None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            get_logger().warning("删除保存的登录凭据失败: %s", exc)
        return
    state = _read_state()
    if state["entries"].pop(method, None) is None:
        return
    _write_state(state)
