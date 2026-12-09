"""Bounded, read-only summaries for the local ArchiSteamFarm startup log."""
from __future__ import annotations

import os
import re
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_LIMIT_BYTES = 1024 * 1024
_REPARSE_POINT = 0x0400
_KNOWN_EXCEPTIONS = (
    "ReflectionTypeLoadException",
    "TypeLoadException",
    "FileNotFoundException",
    "FileLoadException",
    "BadImageFormatException",
)
_KNOWN_PLUGINS = (
    "ASFEnhance",
    "ASFFreeGames",
    "ASFAchievementManager",
    "FreeGamesClaimer",
    "AchievementUnlocker",
)


def _каталог_по_умолчанию() -> Path | None:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "botforge-panel" / "logs" / "asf"


def _точка_перенаправления(сведения: os.stat_result) -> bool:
    атрибуты = getattr(сведения, "st_file_attributes", 0)
    return stat.S_ISLNK(сведения.st_mode) or bool(атрибуты & _REPARSE_POINT)


def _ответ(
    состояние: str,
    *,
    изменен: str | None = None,
    этап: str = "Не определён",
    ошибки: tuple[str, ...] = (),
    плагины: tuple[str, ...] = (),
    сводка: str,
) -> dict[str, Any]:
    return {
        "состояние": состояние,
        "изменен": изменен,
        "этап": этап,
        "ошибки": list(ошибки),
        "плагины": list(плагины),
        "сводка": сводка,
    }


def прочитать_сводку_журнала_asf(каталог: str | Path | None = None) -> dict[str, Any]:
    """Return a fixed-field summary of ``asf.log`` without exposing log text.

    By default only the known BotForge ASF log directory under ``APPDATA`` is
    read. The function never starts ASF, imports its plugins, or makes network
    requests. The optional directory is intended for tests and explicit local
    integration wiring, not for untrusted HTTP input.
    """
    root = Path(каталог).expanduser() if каталог is not None else _каталог_по_умолчанию()
    if root is None:
        return _ответ(
            "журнал_не_найден",
            сводка="Стандартный каталог журнала ASF недоступен на этой системе.",
        )

    try:
        root_info = root.lstat()
        if _точка_перенаправления(root_info) or not stat.S_ISDIR(root_info.st_mode):
            return _ответ(
                "небезопасный_файл",
                сводка="Каталог журнала ASF недоступен для безопасного чтения.",
            )
        log_path = root / "asf.log"
        log_info = log_path.lstat()
    except FileNotFoundError:
        return _ответ("журнал_не_найден", сводка="Файл asf.log не найден.")
    except (OSError, RuntimeError, ValueError):
        return _ответ("журнал_недоступен", сводка="Не удалось безопасно прочитать журнал ASF.")

    if _точка_перенаправления(log_info) or not stat.S_ISREG(log_info.st_mode):
        return _ответ(
            "небезопасный_файл",
            сводка="Файл журнала ASF не является обычным локальным файлом.",
        )
    if log_info.st_size > _LIMIT_BYTES:
        return _ответ(
            "журнал_слишком_большой",
            сводка="Файл asf.log превышает безопасный предел 1 МиБ.",
        )

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(log_path, flags)
        with os.fdopen(descriptor, "rb") as stream:
            opened_info = os.fstat(stream.fileno())
            if (
                _точка_перенаправления(opened_info)
                or not stat.S_ISREG(opened_info.st_mode)
                or opened_info.st_size > _LIMIT_BYTES
            ):
                return _ответ(
                    "небезопасный_файл",
                    сводка="Файл журнала ASF изменился до проверки; чтение остановлено.",
                )
            raw = stream.read(_LIMIT_BYTES + 1)
    except (OSError, RuntimeError, ValueError):
        return _ответ("журнал_недоступен", сводка="Не удалось безопасно прочитать журнал ASF.")

    if len(raw) > _LIMIT_BYTES:
        return _ответ(
            "журнал_слишком_большой",
            сводка="Файл asf.log превышает безопасный предел 1 МиБ.",
        )

    text = raw.decode("utf-8", errors="replace")
    lowered = text.casefold()
    exceptions = tuple(
        name for name in _KNOWN_EXCEPTIONS
        if re.search(rf"\b{re.escape(name)}\b", text)
    )
    plugins = tuple(
        name for name in _KNOWN_PLUGINS
        if re.search(rf"\b{re.escape(name)}\b", text, flags=re.IGNORECASE)
    )
    changed = datetime.fromtimestamp(log_info.st_mtime, timezone.utc).isoformat(
        timespec="seconds"
    ).replace("+00:00", "Z")

    if "initplugins" in lowered and "registerbots" not in lowered and exceptions:
        return _ответ(
            "ошибка_загрузки_типов",
            изменен=changed,
            этап="Инициализация плагинов",
            ошибки=exceptions,
            плагины=plugins,
            сводка=(
                "В последнем журнале есть ошибка загрузки типов во время инициализации "
                "плагинов. Упоминание плагина не подтверждает, что именно он вызвал сбой."
            ),
        )
    if "registerbots" in lowered:
        return _ответ(
            "достигнута_регистрация_ботов",
            изменен=changed,
            этап="Регистрация ботов",
            ошибки=exceptions,
            плагины=plugins,
            сводка=(
                "Последний журнал достиг регистрации ботов. Это не подтверждает, что ASF "
                "сейчас работает, что аккаунт подключён или что Steam-вход успешен."
            ),
        )
    if exceptions:
        return _ответ(
            "ошибка_запуска",
            изменен=changed,
            ошибки=exceptions,
            плагины=plugins,
            сводка="В последнем журнале есть ошибка запуска ASF; этап по безопасным признакам не определён.",
        )
    return _ответ(
        "недостаточно_сведений",
        изменен=changed,
        сводка="В последнем журнале не найдены распознаваемые признаки запуска ASF.",
    )
