"""Read-only источник отдельных Steam web-сессий для тестируемого реестра."""
from __future__ import annotations

import json
import math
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
            if path.is_symlink() or not path.is_file():
                if path.exists() or path.is_symlink():
                    raise ValueError
                return False
            with path.open("rb") as stream:
                raw = stream.read(_MAX_SESSION_FILE_BYTES + 1)
            if len(raw) > _MAX_SESSION_FILE_BYTES:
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
