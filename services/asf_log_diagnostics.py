"""Bounded, read-only summaries for the local ArchiSteamFarm startup log."""
from __future__ import annotations

import os
import errno
import re
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_LIMIT_BYTES = 1024 * 1024
_REPARSE_POINT = 0x0400
_LOG_FILE_NAMES = frozenset({"asf.log", "log.txt"})
_STARTUP_MARKER = re.compile(
    r"(?m)^(?:[^\r\n]*\|INFO\|ASF\|InitCore\(\) ArchiSteamFarm V(?P<version>[0-9]+(?:\.[0-9]+){2,3})(?![.\w])"
    r"|(?P<dotnet>You must install(?: or update)? \.NET to run this application\.)[ \t\r]*$)"
)
_KNOWN_EXCEPTIONS = (
    "ReflectionTypeLoadException",
    "TypeLoadException",
    "FileNotFoundException",
    "FileLoadException",
    "BadImageFormatException",
)
_TYPE_LOAD_EXCEPTIONS = ("ReflectionTypeLoadException", "TypeLoadException")
_MISSING_COMMAND_INTERFACE = re.compile(
    r"\bCould not load type ['\"]ArchiSteamFarm\.Plugins\.Interfaces\.IBotCommand2['\"]"
)
_ASFENHANCE_23152 = re.compile(
    r"\bASFEnhance\s*,\s*Version=2\.3\.15\.2\b",
    flags=re.IGNORECASE,
)
_KNOWN_PLUGINS = (
    "ASFEnhance",
    "ASFFreeGames",
    "FreePackages",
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


def _сетевой_путь(path: Path) -> bool:
    """Reject UNC and mapped remote drives before touching their filesystem."""
    raw_path = os.fspath(path)
    if raw_path.startswith(("\\\\", "//")):
        return True
    if os.name != "nt":
        return False
    drive, _ = os.path.splitdrive(raw_path)
    if drive.startswith("\\\\"):
        return True
    if len(drive) != 2 or drive[1] != ":":
        return True
    try:
        import ctypes

        drive_type = ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\")
    except (AttributeError, OSError):
        return True
    # DRIVE_REMOVABLE, DRIVE_FIXED, and DRIVE_RAMDISK are local storage.
    return drive_type not in {2, 3, 6}


def _каталог_и_родители_обычные(path: Path) -> bool | None:
    """Reject symlinks/junctions anywhere in the fixed path to the log folder."""
    absolute = Path(os.path.abspath(path))
    if not absolute.is_absolute():
        return False
    current = Path(absolute.anchor)
    try:
        for component in absolute.parts[1:]:
            current /= component
            info = current.lstat()
            if _точка_перенаправления(info) or not stat.S_ISDIR(info.st_mode):
                return False
    except FileNotFoundError:
        return None
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def _тот_же_файл(left: os.stat_result, right: os.stat_result) -> bool:
    """Compare stable identity, size, and content modification time."""
    return (
        left.st_ino != 0
        and left.st_dev == right.st_dev
        and left.st_ino == right.st_ino
        and left.st_size == right.st_size
        and getattr(left, "st_mtime_ns", int(left.st_mtime * 1_000_000_000))
        == getattr(right, "st_mtime_ns", int(right.st_mtime * 1_000_000_000))
    )


def _метаданные_дескриптора_не_менялись(
    before: os.stat_result,
    after: os.stat_result,
) -> bool:
    """Compare change time only between handle stats, not Windows path stats."""
    return _тот_же_файл(before, after) and (
        getattr(before, "st_ctime_ns", int(before.st_ctime * 1_000_000_000))
        == getattr(after, "st_ctime_ns", int(after.st_ctime * 1_000_000_000))
    )


def _ответ(
    состояние: str,
    *,
    изменен: str | None = None,
    версия_asf: str | None = None,
    этап: str = "Не определён",
    ошибки: tuple[str, ...] = (),
    плагины: tuple[str, ...] = (),
    сводка: str,
) -> dict[str, Any]:
    return {
        "состояние": состояние,
        "изменен": изменен,
        "версия_asf": версия_asf,
        "этап": этап,
        "ошибки": list(ошибки),
        "плагины": list(плагины),
        "сводка": сводка,
    }


def прочитать_сводку_журнала_asf(
    каталог: str | Path | None = None,
    *,
    имя_файла: str = "asf.log",
) -> dict[str, Any]:
    """Return a fixed-field summary of a known ASF log without exposing text.

    By default only the known BotForge ASF log directory under ``APPDATA`` is
    read. ``log.txt`` is accepted only when a caller explicitly selects it for
    a discovered standalone installation. The function never starts ASF,
    imports its plugins, or makes network requests. The optional directory is
    intended for tests and trusted local integration wiring, not HTTP input.
    """
    if имя_файла not in _LOG_FILE_NAMES:
        return _ответ(
            "небезопасный_файл",
            сводка="Выбранный файл не входит в список журналов ASF.",
        )
    root = Path(каталог).expanduser() if каталог is not None else _каталог_по_умолчанию()
    if root is None:
        return _ответ(
            "журнал_не_найден",
            сводка="Стандартный каталог журнала ASF недоступен на этой системе.",
        )

    if _сетевой_путь(root):
        return _ответ(
            "небезопасный_файл",
            сводка="Сетевые каталоги журнала ASF не читаются.",
        )
    root = Path(os.path.abspath(root))
    parent_state = _каталог_и_родители_обычные(root)
    if parent_state is None:
        return _ответ("журнал_не_найден", сводка="Стандартный каталог журнала ASF не найден.")
    if not parent_state:
        return _ответ(
            "небезопасный_файл",
            сводка="Каталог журнала ASF или один из родительских каталогов недоступен для безопасного чтения.",
        )

    try:
        log_path = root / имя_файла
        log_info = log_path.lstat()
    except FileNotFoundError:
        return _ответ("журнал_не_найден", сводка="Файл журнала ASF не найден.")
    except OSError:
        return _ответ("журнал_недоступен", сводка="Не удалось безопасно прочитать журнал ASF.")
    except (RuntimeError, ValueError):
        return _ответ("журнал_недоступен", сводка="Не удалось безопасно прочитать журнал ASF.")

    if _точка_перенаправления(log_info) or not stat.S_ISREG(log_info.st_mode):
        return _ответ(
            "небезопасный_файл",
            сводка="Файл журнала ASF не является обычным локальным файлом.",
        )
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(log_path, flags)
        with os.fdopen(descriptor, "rb") as stream:
            opened_info = os.fstat(stream.fileno())
            if (
                _точка_перенаправления(opened_info)
                or not stat.S_ISREG(opened_info.st_mode)
                or not _тот_же_файл(log_info, opened_info)
                or not _каталог_и_родители_обычные(root)
            ):
                return _ответ(
                    "небезопасный_файл",
                    сводка="Путь или файл журнала ASF изменился до проверки; чтение остановлено.",
                )
            offset = max(0, opened_info.st_size - _LIMIT_BYTES)
            starts_at_line = True
            if offset:
                stream.seek(offset - 1)
                starts_at_line = stream.read(1) == b"\n"
            raw = stream.read(_LIMIT_BYTES)
            after_read_info = os.fstat(stream.fileno())
            current_path_info = log_path.lstat()
            if (
                len(raw) != opened_info.st_size - offset
                or not _метаданные_дескриптора_не_менялись(opened_info, after_read_info)
                or not _тот_же_файл(after_read_info, current_path_info)
                or _точка_перенаправления(current_path_info)
                or not stat.S_ISREG(current_path_info.st_mode)
                or not _каталог_и_родители_обычные(root)
            ):
                return _ответ(
                    "журнал_недоступен",
                    сводка="Журнал ASF изменился во время чтения; сводка не сформирована.",
                )
            log_info = after_read_info
    except OSError as error:
        if error.errno == errno.ELOOP:
            return _ответ(
                "небезопасный_файл",
                сводка="Открытие журнала ASF по символической ссылке отклонено.",
            )
        return _ответ("журнал_недоступен", сводка="Не удалось безопасно прочитать журнал ASF.")
    except (RuntimeError, ValueError):
        return _ответ("журнал_недоступен", сводка="Не удалось безопасно прочитать журнал ASF.")

    if not starts_at_line:
        raw = raw.partition(b"\n")[2]
    text = raw.decode("utf-8", errors="replace")
    latest_startup = None
    for marker in _STARTUP_MARKER.finditer(text):
        latest_startup = marker
    if latest_startup is None and offset:
        return _ответ(
            "журнал_слишком_большой",
            сводка="В последнем 1 МиБ журнала ASF не найдено начало запуска.",
        )
    changed = datetime.fromtimestamp(log_info.st_mtime, timezone.utc).isoformat(
        timespec="seconds"
    ).replace("+00:00", "Z")
    версия_asf = None
    if latest_startup is not None:
        if latest_startup.group("dotnet"):
            return _ответ(
                "dotnet_не_найден",
                изменен=changed,
                этап="Запуск среды .NET",
                сводка="В журнале запуска ASF есть сообщение об отсутствии совместимой среды .NET.",
            )
        text = text[latest_startup.start():]
        version = latest_startup.group("version")
        if all(len(component) <= 6 for component in version.split(".")):
            версия_asf = version
    lowered = text.casefold()
    exceptions = tuple(
        name for name in _KNOWN_EXCEPTIONS
        if re.search(rf"\b{re.escape(name)}\b", text)
    )
    plugins = tuple(
        name for name in _KNOWN_PLUGINS
        if re.search(rf"\b{re.escape(name)}\b", text, flags=re.IGNORECASE)
    )
    type_load_errors = tuple(name for name in exceptions if name in _TYPE_LOAD_EXCEPTIONS)
    if "initplugins" in lowered and "registerbots" not in lowered and type_load_errors:
        state = "ошибка_загрузки_типов"
        summary = (
            "В последнем журнале есть ошибка загрузки типов во время инициализации "
            "плагинов. Упоминание плагина не подтверждает, что именно он вызвал сбой."
        )
        if _MISSING_COMMAND_INTERFACE.search(text):
            state = "интерфейс_ibotcommand2_недоступен"
            summary += (
                " В журнале указан недоступный интерфейс IBotCommand2. "
                "Проверьте совместимость сборок плагинов с версией ASF."
            )
        if (
            версия_asf is not None
            and версия_asf.startswith("7.")
            and _ASFENHANCE_23152.search(text)
        ):
            summary += (
                " В журнале также указан ASFEnhance 2.3.15.2: автор плагина "
                "указывает для этой сборки ASF 6.3.0.2 и .NET 10. Это вероятное "
                "несоответствие для ASF V7/.NET 11, но оно не доказывает единственную "
                "причину сбоя. ASFEnhance 3.0.0.6 успешно загрузился в отдельном "
                "пустом профиле ASF 7.0.1.0 на .NET 11, но это проверка только "
                "загрузки одного плагина, не его команд или остального набора. "
                "Не заменяйте DLL автоматически; сначала проверьте совместимость "
                "всего набора плагинов и возможность отката."
            )
        return _ответ(
            state,
            изменен=changed,
            версия_asf=версия_asf,
            этап="Инициализация плагинов",
            ошибки=exceptions,
            плагины=plugins,
            сводка=summary,
        )
    if "registerbots" in lowered:
        return _ответ(
            "достигнута_регистрация_ботов",
            изменен=changed,
            версия_asf=версия_asf,
            этап="Регистрация ботов",
            ошибки=exceptions,
            плагины=plugins,
            сводка=(
                "Последний журнал достиг регистрации ботов. Это не подтверждает, что ASF "
                "сейчас работает, что аккаунт подключён или что Steam-вход успешен."
            ),
        )
    if (
        "initializing globaldatabase" in lowered
        and "initplugins" not in lowered
        and "registerbots" not in lowered
        and not exceptions
    ):
        return _ответ(
            "инициализация_глобальной_базы",
            изменен=changed,
            версия_asf=версия_asf,
            этап="Инициализация базы ASF",
            плагины=plugins,
            сводка=(
                "Последняя запись журнала показывает начало инициализации глобальной базы ASF. "
                "Это не доказывает, что запуск продолжается или что ASF зависла; "
                "сверьте время файла со свежим журналом."
            ),
        )
    if exceptions:
        return _ответ(
            "ошибка_запуска",
            изменен=changed,
            версия_asf=версия_asf,
            ошибки=exceptions,
            плагины=plugins,
            сводка="В последнем журнале есть ошибка запуска ASF; этап по безопасным признакам не определён.",
        )
    return _ответ(
        "недостаточно_сведений",
        изменен=changed,
        версия_asf=версия_asf,
        сводка="В последнем журнале не найдены распознаваемые признаки запуска ASF.",
    )
