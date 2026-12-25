"""Проверка требований .NET конкретной сборки ASF без запуска программы."""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления,
    _тот_же_файл, _метаданные_дескриптора_не_менялись,
)

_LIMIT = 64 * 1024
_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}\Z")
_FRAMEWORKS = frozenset({"Microsoft.NETCore.App", "Microsoft.AspNetCore.App", "Microsoft.WindowsDesktop.App"})
_POLICIES = frozenset({"disable", "latestpatch", "minor", "latestminor", "major", "latestmajor"})


def _версия(value: object) -> tuple[int, ...] | None:
    if not isinstance(value, str) or not _VERSION.fullmatch(value):
        return None
    return tuple(map(int, value.split(".")))


def _кандидат(required: tuple[int, ...], installed: tuple[int, ...], policy: str) -> bool:
    # Проверяется наличие кандидата по политике файла, без моделирования host.
    if installed < required:
        return False
    if policy == "disable":
        return installed == required
    if policy == "latestpatch":
        return installed[:2] == required[:2]
    if policy in {"minor", "latestminor"}:
        return installed[0] == required[0]
    return True


def оценить_требования_dotnet(настройка: object, среды: dict) -> dict:
    """Сопоставить runtimeconfig и списки shared runtimes.

    Наличие кандидатов не подтверждает архитектуру, общий корень, переменные
    host или загрузку плагинов. Неизвестные политики и версии не угадываются.
    """
    unknown = {"состояние": "не определено", "требования": [],
               "пояснение": "Требования среды не подтверждены."}
    if not isinstance(настройка, dict) or not isinstance(среды, dict):
        return unknown
    options = настройка.get("runtimeOptions")
    if not isinstance(options, dict) or среды.get("проверено") is not True:
        return unknown
    if any(key in options for key in ("includedFrameworks", "applyPatches", "rollForwardOnNoCandidateFx")):
        return unknown
    policy = options.get("rollForward", "Minor")
    if not isinstance(policy, str) or policy.casefold() not in _POLICIES:
        return unknown
    policy = policy.casefold()
    if "framework" in options and "frameworks" in options:
        return unknown
    frameworks = options.get("frameworks") if "frameworks" in options else [options.get("framework")]
    if not isinstance(frameworks, list) or not 1 <= len(frameworks) <= len(_FRAMEWORKS):
        return unknown
    rows = []
    seen = set()
    for framework in frameworks:
        if not isinstance(framework, dict) or any(
            key in framework for key in ("rollForward", "applyPatches", "rollForwardOnNoCandidateFx")
        ):
            return unknown
        name, version = framework.get("name"), framework.get("version")
        required = _версия(version)
        if not isinstance(name, str) or name not in _FRAMEWORKS or name in seen or required is None:
            return unknown
        seen.add(name)
        key = {"Microsoft.NETCore.App": "версии", "Microsoft.AspNetCore.App": "версии_aspnet",
               "Microsoft.WindowsDesktop.App": "версии_desktop"}[name]
        installed = среды.get(key)
        if not isinstance(installed, list) or any(_версия(v) is None for v in installed):
            return unknown
        candidates = sorted({v for v in installed if _кандидат(required, _версия(v), policy)},
                            key=_версия)
        rows.append({"среда": name, "требуется": version, "кандидаты": candidates})
    missing = any(not row["кандидаты"] for row in rows)
    return {
        "состояние": "кандидаты не найдены" if missing else "кандидаты найдены",
        "требования": rows,
        "пояснение": "Архитектура, общий корень и параметры запуска не проверены. "
                     "Вывод не подтверждает запуск ASF или совместимость плагинов.",
    }


def прочитать_требования_dotnet(каталог: str | Path, среды: dict) -> dict:
    """Прочитать только фиксированный runtimeconfig из выбранного каталога ASF."""
    unknown = оценить_требования_dotnet(None, среды)
    try:
        root = Path(каталог)
        if not root.is_absolute() or _сетевой_путь(root) or _каталог_и_родители_обычные(root) is not True:
            return unknown
        path = root / "ArchiSteamFarm.runtimeconfig.json"
        before = path.lstat()
        if _точка_перенаправления(before) or not stat.S_ISREG(before.st_mode) or before.st_size > _LIMIT:
            return unknown
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not _тот_же_файл(before, opened) or _точка_перенаправления(opened):
                return unknown
            data = stream.read(_LIMIT + 1)
            after = os.fstat(stream.fileno())
            if (len(data) > _LIMIT or not _метаданные_дескриптора_не_менялись(opened, after)
                    or _каталог_и_родители_обычные(root) is not True
                    or not _тот_же_файл(after, path.lstat())):
                return unknown
        return оценить_требования_dotnet(json.loads(data.decode("utf-8-sig")), среды)
    except (OSError, ValueError, TypeError, RecursionError):
        return unknown
