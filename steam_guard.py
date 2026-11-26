"""Steam Guard TOTP helpers for a locally protected maFile."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import struct
import time
from pathlib import Path


_STEAM_ALPHABET = "23456789BCDFGHJKMNPQRTVWXY"


class SteamGuardMafileError(RuntimeError):
    """Sanitized maFile validation error; never includes secret values."""


def generate_steam_guard_code(shared_secret: bytes, timestamp: int | None = None) -> str:
    if not isinstance(shared_secret, bytes) or len(shared_secret) < 16:
        raise ValueError("Steam Guard shared secret is invalid.")
    now = int(time.time()) if timestamp is None else timestamp
    if isinstance(now, bool) or not isinstance(now, int) or now < 0:
        raise ValueError("Timestamp must be a non-negative integer.")
    digest = hmac.new(shared_secret, struct.pack(">Q", now // 30), hashlib.sha1).digest()
    offset = digest[19] & 0x0F
    code_value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    chars = []
    for _ in range(5):
        code_value, index = divmod(code_value, len(_STEAM_ALPHABET))
        chars.append(_STEAM_ALPHABET[index])
    return "".join(chars)


def steam_guard_code_from_mafile(
    mafile_path: str | Path,
    *,
    expected_steam_id: str,
    expected_login: str,
    timestamp: int | None = None,
) -> str:
    path = Path(mafile_path)
    if path.is_symlink() or not path.is_file():
        raise SteamGuardMafileError("Локальный maFile недоступен.")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise SteamGuardMafileError("Локальный maFile не удалось прочитать.") from None
    if not isinstance(payload, dict):
        raise SteamGuardMafileError("Структура локального maFile некорректна.")
    session = payload.get("Session")
    account_name = payload.get("account_name")
    steam_id = session.get("SteamID") if isinstance(session, dict) else None
    if (
        not isinstance(expected_steam_id, str)
        or not expected_steam_id.isascii()
        or not expected_steam_id.isdigit()
        or not isinstance(steam_id, (str, int))
        or str(steam_id) != expected_steam_id
        or not isinstance(expected_login, str)
        or not isinstance(account_name, str)
        or account_name.casefold() != expected_login.casefold()
    ):
        raise SteamGuardMafileError("maFile не принадлежит выбранному Steam-аккаунту.")
    encoded_secret = payload.get("shared_secret")
    if not isinstance(encoded_secret, str) or not encoded_secret:
        raise SteamGuardMafileError("В maFile отсутствует Steam Guard secret.")
    try:
        secret = base64.b64decode(encoded_secret, validate=True)
    except (ValueError, TypeError):
        raise SteamGuardMafileError("Steam Guard secret в maFile некорректен.") from None
    try:
        return generate_steam_guard_code(secret, timestamp)
    except ValueError:
        raise SteamGuardMafileError("Steam Guard secret в maFile некорректен.") from None
