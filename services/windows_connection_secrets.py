"""Локальные учётные данные подключения в диспетчере Windows."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import threading
import re

TARGETS = {
    "telegram": "SteamCartManager/TelegramBotToken",
    "funpay": "SteamCartManager/FunPayGoldenKey",
    "funpay_official": "SteamCartManager/FunPayOfficialSession",
    "playerok": "SteamCartManager/PlayerokApiKey",
    "gengine": "SteamCartManager/GEngineApiKey",
    "littlefox": "SteamCartManager/LittleFoxApiKey",
}
_lock = threading.Lock()


class _Credential(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]


def _api():
    if os.name != "nt":
        raise RuntimeError("Хранилище учётных данных доступно в Windows.")
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(_Credential))]
    api.CredReadW.restype = wintypes.BOOL
    api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    return api


def read_connection_secret(service: str) -> str:
    return _read_secret(TARGETS[service])


def _read_secret(target: str) -> str:
    api, pointer = _api(), ctypes.POINTER(_Credential)()
    if not api.CredReadW(target, 1, 0, ctypes.byref(pointer)):
        if ctypes.get_last_error() == 1168:
            return ""
        raise RuntimeError("Не удалось прочитать запись Windows.")
    try:
        entry = pointer.contents
        if not entry.CredentialBlob or not 0 < entry.CredentialBlobSize <= 5120:
            raise RuntimeError("Запись Windows повреждена.")
        return ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize).decode("utf-16-le")
    finally:
        api.CredFree(pointer)


def create_connection_secret(service: str, secret: str) -> None:
    """Только создание отсутствующей записи по явному действию владельца."""
    _create_secret(TARGETS[service], secret)


def replace_funpay_official_session(secret: str) -> None:
    """Заменяет только явно выбранную официальную сессию FunPay."""
    _write_secret(TARGETS["funpay_official"], secret, replace=True)


def _marketplace_target(identity: str) -> str:
    if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{32}", identity):
        raise ValueError("Некорректный идентификатор аккаунта.")
    return "SteamCartManager/Marketplace/" + identity


def read_marketplace_secret(identity: str) -> str:
    return _read_secret(_marketplace_target(identity))


def create_marketplace_secret(identity: str, secret: str) -> None:
    _create_secret(_marketplace_target(identity), secret)


def _create_secret(target: str, secret: str) -> None:
    _write_secret(target, secret, replace=False)


def _write_secret(target: str, secret: str, *, replace: bool) -> None:
    if not isinstance(secret, str) or not 1 <= len(secret) <= 2048 or any(not 33 <= ord(c) <= 126 for c in secret):
        raise ValueError("Проверьте формат ключа. Пробелы и управляющие знаки недопустимы.")
    with _lock:
        exists = bool(_read_secret(target))
        if exists and not replace:
            raise ValueError("Запись уже существует. Она оставлена без изменений.")
        if replace and not exists:
            raise ValueError("Запись не найдена. Сначала подключите FunPay.")
        api = _api()
        encoded = bytearray(secret.encode("utf-16-le"))
        buffer = (ctypes.c_ubyte * len(encoded)).from_buffer(encoded)
        entry = _Credential(Type=1, TargetName=target, CredentialBlobSize=len(encoded),
                            CredentialBlob=buffer, Persist=2, UserName="SteamCartManager")
        try:
            if not api.CredWriteW(ctypes.byref(entry), 0):
                raise RuntimeError("Не удалось сохранить запись Windows.")
        finally:
            ctypes.memset(buffer, 0, len(encoded))
