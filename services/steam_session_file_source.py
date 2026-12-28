"""Read-only источник отдельных Steam web-сессий для тестируемого реестра."""
from __future__ import annotations

import json
import math
import os
import stat

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _метаданные_дескриптора_не_менялись,
    _сетевой_путь, _тот_же_файл, _точка_перенаправления,
)
from pathlib import Path
from typing import Any

from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_session_registry import SteamSessionRegistry


_MAX_SESSION_FILE_BYTES = 64 * 1024
_SESSION_FIELDS = {"steamLoginSecure", "timestamp"}


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("повторяющийся ключ")
        result[key] = value
    return result


class SteamSessionFileSource:
    """Загружает один профиль из `<каталог>/<SteamID64>.json`.

    Источник ничего не записывает и не вызывает Steam. Cookie передаётся
    только валидатору и реестру; ошибки не включают содержимое файла.
    """

    def __init__(self, directory: str | Path, registry: SteamSessionRegistry) -> None:
        if not isinstance(registry, SteamSessionRegistry):
            raise TypeError("Для источника Steam-сессий нужен SteamSessionRegistry")
        self._directory = Path(directory)
        self._registry = registry

    def загрузить(self, steamid64: str) -> bool:
        try:
            account = сформировать_идентификатор_единицы(steamid64, "1").split(":")[2]
        except (TypeError, ValueError):
            raise ValueError("SteamID64 задан некорректно") from None

        # Удаляем только in-memory значение запрошенного аккаунта: ошибочный
        # или отсутствующий новый файл не должен оставлять старую сессию.
        self._registry.remove(account)
        path = self._directory / f"{account}.json"
        try:
            if ".." in path.parts or _сетевой_путь(path):
                raise ValueError
            parents = _каталог_и_родители_обычные(path.parent)
            if parents is None:
                return False
            if parents is not True:
                raise ValueError

            def ordinary(info):
                return (stat.S_ISREG(info.st_mode) and not _точка_перенаправления(info)
                        and info.st_nlink == 1 and info.st_size <= _MAX_SESSION_FILE_BYTES)

            try:
                initial = path.lstat()
            except FileNotFoundError:
                if _каталог_и_родители_обычные(path.parent) is not True:
                    raise ValueError from None
                return False
            if not ordinary(initial):
                raise ValueError
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
            with os.fdopen(os.open(path, flags), "rb") as stream:
                before = os.fstat(stream.fileno())
                if (not ordinary(before) or not _тот_же_файл(initial, before)
                        or _каталог_и_родители_обычные(path.parent) is not True):
                    raise ValueError
                raw = stream.read(_MAX_SESSION_FILE_BYTES + 1)
                after = os.fstat(stream.fileno())
                final = path.lstat()
                if (len(raw) != before.st_size or not _метаданные_дескриптора_не_менялись(before, after)
                        or not ordinary(after) or not ordinary(final) or not _тот_же_файл(after, final)
                        or _каталог_и_родители_обычные(path.parent) is not True):
                    raise ValueError
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
            if (
                not isinstance(data, dict)
                or not set(data).issubset(_SESSION_FIELDS)
                or not isinstance(data.get("steamLoginSecure"), str)
            ):
                raise ValueError
            timestamp = data.get("timestamp")
            if timestamp is not None and (
                isinstance(timestamp, bool)
                or not isinstance(timestamp, (int, float))
                or not math.isfinite(timestamp)
                or timestamp < 0
            ):
                raise ValueError
            self._registry.register(account, data["steamLoginSecure"])
            return True
        except FileNotFoundError:
            return False
        except (
            OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError,
            TypeError, ValueError,
        ):
            raise ValueError("файл Steam-сессии недействителен") from None
