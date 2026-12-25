"""Проверка резервной DLL ASF без копирования, запуска и изменения файлов."""
from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
import re
import stat

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления,
    _тот_же_файл, _метаданные_дескриптора_не_менялись,
)
from services.asf_read_only_client import safe_asf_plugin_field

_MAX_DLL = 32 * 1024 * 1024
_SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z", re.ASCII)


def _hash_file(path: Path):
    if (not path.is_absolute() or ".." in path.parts or _сетевой_путь(path)
            or _каталог_и_родители_обычные(path.parent) is not True):
        raise ValueError("Недопустимый путь DLL")
    before = path.lstat()
    if (_точка_перенаправления(before) or not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1 or not 1 <= before.st_size <= _MAX_DLL):
        raise ValueError("Недопустимый файл DLL")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    digest = hashlib.sha256()
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if _точка_перенаправления(opened) or not _тот_же_файл(before, opened):
            raise ValueError("Файл DLL изменился")
        remaining = _MAX_DLL + 1
        while remaining and (chunk := stream.read(min(65536, remaining))):
            digest.update(chunk)
            remaining -= len(chunk)
        after = os.fstat(stream.fileno())
        if (not remaining or not _метаданные_дескриптора_не_менялись(opened, after)
                or _каталог_и_родители_обычные(path.parent) is not True
                or not _тот_же_файл(after, path.lstat())):
            raise ValueError("Файл DLL изменился")
    return digest.hexdigest(), after


def verify_plugin_rollback(name, installed_dll, backup_dll, expected_sha256):
    """Проверить отдельную копию основной DLL по заявленному хешу.

    Совпадение не доказывает наличие зависимостей или возможность загрузки ASF.
    Пути и содержимое файлов не возвращаются.
    """
    if (not isinstance(name, str) or safe_asf_plugin_field(name) != name
            or not isinstance(expected_sha256, str) or not _SHA256.fullmatch(expected_sha256)):
        raise ValueError("Некорректное имя или SHA-256 DLL")
    try:
        installed, backup = Path(installed_dll), Path(backup_dll)
        if (installed.name.casefold() != name.casefold() + ".dll"
                or backup.name.casefold() != installed.name.casefold()
                or installed.parent == backup.parent):
            raise ValueError("Нужны одноимённые DLL в разных каталогах")
        current_hash, current_info = _hash_file(installed)
        backup_hash, backup_info = _hash_file(backup)
        if (not _тот_же_файл(current_info, installed.lstat())
                or not _тот_же_файл(backup_info, backup.lstat())
                or _тот_же_файл(current_info, backup_info)):
            raise ValueError("Файлы DLL изменились или совпадают")
    except (OSError, TypeError, ValueError):
        return {"проверка": "Резервная DLL", "состояние": "блокирует",
                "описание": "Не подтверждены отдельные неизменённые локальные файлы DLL."}
    if not (hmac.compare_digest(current_hash, expected_sha256.lower())
            and hmac.compare_digest(backup_hash, expected_sha256.lower())):
        return {"проверка": "Резервная DLL", "состояние": "блокирует",
                "описание": "Хеш установленной DLL или копии не совпадает с ожидаемым."}
    return {"проверка": "Резервная DLL", "состояние": "подтверждено",
            "описание": "Основная DLL и отдельная копия совпадают по SHA-256. Зависимости и запуск не проверены."}
