"""Снимок локальных привязок Steam для диагностики ASF без секретов."""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _метаданные_дескриптора_не_менялись,
    _сетевой_путь, _тот_же_файл, _точка_перенаправления,
)
from services.steam_account_service import _reject_duplicate_keys

_LIMIT = 4 * 1024 * 1024


def read_binding_snapshot(path: Path) -> dict:
    """Прочитать все привязки, сохранив некорректные строки для проверки неоднозначности."""
    path = Path(path).absolute()
    if _сетевой_путь(path) or _каталог_и_родители_обычные(path.parent) is not True:
        raise ValueError("Каталог привязок недоступен.")
    try:
        before = path.lstat()
    except FileNotFoundError:
        return {}
    if _точка_перенаправления(before) or not stat.S_ISREG(before.st_mode) or before.st_size > _LIMIT:
        raise ValueError("Файл привязок недоступен.")

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as file:
        opened = os.fstat(file.fileno())
        # Windows может возвращать разное время создания для пути и дескриптора.
        if not _тот_же_файл(before, opened):
            raise ValueError("Файл привязок изменился.")
        raw = file.read(_LIMIT + 1)
        if not _метаданные_дескриптора_не_менялись(opened, os.fstat(file.fileno())):
            raise ValueError("Файл привязок изменился.")
    after = path.lstat()
    if (_точка_перенаправления(after) or not _тот_же_файл(opened, after)
            or _каталог_и_родители_обычные(path.parent) is not True or len(raw) != before.st_size):
        raise ValueError("Файл привязок изменился.")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), dict):
        raise ValueError("Файл привязок повреждён.")
    return {
        name: {"asf_bot": row.get("asf_bot"), "steam_id": row.get("steam_id")}
        if isinstance(row, dict) else None
        for name, row in data["accounts"].items()
    }
