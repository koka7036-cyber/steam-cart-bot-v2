"""Подтверждение проверки переносимого ключа перед автоматическим копированием."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import stat

from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

_DOMAIN = b"SteamCartManager/runtime-backup/recovery-proof/v1\0"
_LIMIT = 1024


def _plain_path(path: Path) -> Path:
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Путь подтверждения должен быть абсолютным.")
    for parent in path.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Папка подтверждения недоступна или содержит ссылку.")
    return path


def _tag(passphrase: str, salt: bytes, digest: bytes) -> bytes:
    if (not isinstance(passphrase, str) or len(passphrase) < 32
            or len(passphrase.encode("utf-8")) > 4096):
        raise ValueError("Некорректная парольная фраза.")
    key = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(passphrase.encode("utf-8"))
    return hmac.digest(key, _DOMAIN + salt + digest, "sha256")


def record_recovery_proof(path: Path, bundle: bytes, passphrase: str) -> None:
    """Записать новое подтверждение после проверки переносимого ключа и системной записи."""
    path = _plain_path(Path(path))
    salt = secrets.token_bytes(16)
    digest = hashlib.sha256(bundle).digest()
    payload = json.dumps({
        "version": 1, "salt": salt.hex(), "bundle_sha256": digest.hex(),
        "tag": _tag(passphrase, salt, digest).hex(),
    }, separators=(",", ":")).encode("ascii")
    # Не заменяем прежнее подтверждение или существующий файл.
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def verify_recovery_proof(path: Path, passphrase: str) -> None:
    """Проверить привязку подтверждения к текущему ключу без чтения переносимого носителя."""
    path = _plain_path(Path(path))
    before = path.lstat()
    if (not stat.S_ISREG(before.st_mode) or getattr(before, "st_file_attributes", 0) & 0x400
            or before.st_size > _LIMIT):
        raise ValueError("Подтверждение недоступно.")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise ValueError("Подтверждение изменилось.")
        raw = stream.read(_LIMIT + 1)
        after = os.fstat(stream.fileno())
        if (len(raw) > _LIMIT or not os.path.samestat(before, after)
                or before.st_mtime_ns != after.st_mtime_ns or before.st_size != after.st_size):
            raise ValueError("Подтверждение изменилось.")
    try:
        data = json.loads(raw)
        if set(data) != {"version", "salt", "bundle_sha256", "tag"} or type(data["version"]) is not int or data["version"] != 1:
            raise ValueError
        salt, digest, tag = (bytes.fromhex(data[name]) for name in ("salt", "bundle_sha256", "tag"))
        if len(salt) != 16 or len(digest) != 32 or len(tag) != 32:
            raise ValueError
        if not hmac.compare_digest(tag, _tag(passphrase, salt, digest)):
            raise ValueError
    except (ValueError, TypeError, KeyError, UnicodeError) as exc:
        raise ValueError("Подтверждение не соответствует текущему ключу.") from exc
