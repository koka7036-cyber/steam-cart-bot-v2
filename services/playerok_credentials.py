"""Чтение ключа Playerok из окружения или Windows Credential Manager."""
from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass, field

TARGET = "SteamCartManager/PlayerokApiKey"


@dataclass(frozen=True)
class PlayerokAccess:
    mode: str
    secret: str = field(repr=False)


def _windows_key() -> str:
    if os.name != "nt":
        return ""
    from ctypes import wintypes

    class Credential(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(Credential))]
    api.CredReadW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    ptr = ctypes.POINTER(Credential)()
    if not api.CredReadW(TARGET, 1, 0, ctypes.byref(ptr)):
        if ctypes.get_last_error() == 1168:  # ERROR_NOT_FOUND
            return ""
        raise RuntimeError("Не удалось прочитать ключ Playerok из Windows")
    try:
        entry = ptr.contents
        if not entry.CredentialBlob or not 0 < entry.CredentialBlobSize <= 5120:
            raise RuntimeError("Некорректная запись ключа Playerok в Windows")
        return ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize).decode("utf-16-le")
    finally:
        api.CredFree(ptr)


def получить_доступ_playerok() -> PlayerokAccess:
    """Ключ имеет приоритет. Ошибка ключа никогда не включает браузерный токен."""
    key = os.environ.get("PLAYEROK_API_KEY", "").strip() or _windows_key().strip()
    if key:
        if len(key) > 2048 or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise ValueError("Некорректный формат ключа Playerok")
        from log_redaction import register_secret
        register_secret("PLAYEROK_API_KEY", key)
        return PlayerokAccess("api_key", key)
    return PlayerokAccess("legacy", os.environ.get("PLAYEROK_TOKEN", "").strip())


def playerok_настроен() -> bool:
    try:
        return bool(получить_доступ_playerok().secret)
    except (ValueError, RuntimeError, OSError):
        return False
