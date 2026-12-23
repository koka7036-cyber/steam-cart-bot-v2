"""Предпросмотр профилей Steam без сохранения, смены аккаунта и сетевых запросов."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _метаданные_дескриптора_не_менялись, _сетевой_путь,
    _тот_же_файл, _точка_перенаправления,
)
from services.steam_account_metadata import нормализовать_метки
from services.steam_account_service import _reject_duplicate_keys
from services.steam_asset_identity import сформировать_идентификатор_единицы


МАКСИМУМ_БАЙТ = 65_536
МАКСИМУМ_ПРОФИЛЕЙ = 100
_ПОВТОРЫ = ("Имя повторяется в файле", "SteamID повторяется в файле", "Бот ASF повторяется в файле")
_КОНФЛИКТЫ = ("Имя профиля занято", "SteamID уже используется", "Бот ASF уже привязан")
ПРИЧИНЫ = frozenset({
    *_ПОВТОРЫ, *_КОНФЛИКТЫ, "Уже есть", "Пустое имя профиля", "Пустое отображаемое имя",
    "Неверный SteamID", "Неверное имя бота ASF",
})
_ЗАПРЕЩЕНО = re.compile(
    r"""[/\\@=?#&%<>"']|www\.|[a-z0-9-]+\.[a-z]{2,}\b|password|passwd|парол|token|токен|cookie|куки|"""
    r"session|сесси|secret|секрет|bearer|golden[ _-]?key|api[ _-]?key|steamlogin|mafile|authenticator|[a-z0-9_-]{32,}|"
    r"(?:steam|javascript|data|mailto):|[0-9]{6,12}:[a-z0-9_-]{20,}|(?:ghp_|github_pat_|sk-)[a-z0-9_-]{12,}",
    re.IGNORECASE,
)
ШАБЛОН_ЗАПРЕТА = _ЗАПРЕЩЕНО.pattern


class ОшибкаИмпорта(ValueError):
    """Формат предлагаемого пакета не подходит для проверки."""


class ОшибкаПрофилей(ValueError):
    """Локальный источник нельзя использовать для сравнения."""


@dataclass(frozen=True, repr=False)
class _Профиль:
    имя: str
    steam_id: str
    бот: str
    подпись: str

    def ключи(self) -> tuple[str, str, str]:
        def ключ(value):
            return unicodedata.normalize("NFKC", value).strip().casefold()

        return ключ(self.имя), self.steam_id, ключ(self.бот)

    def ошибки(self, демо: bool) -> list[str]:
        ошибки = []
        if not self.имя.strip():
            ошибки.append("Пустое имя профиля")
        if not self.подпись.strip():
            ошибки.append("Пустое отображаемое имя")
        if not (демо and re.fullmatch(r"DEMO-STEAM-[0-9]{3}", self.steam_id)):
            try:
                сформировать_идентификатор_единицы(self.steam_id, "1")
            except ValueError:
                ошибки.append("Неверный SteamID")
        if not self.бот or not all(c.isalnum() or c in "_-" for c in self.бот):
            ошибки.append("Неверное имя бота ASF")
        return ошибки


def _строка(value: str) -> str:
    if not isinstance(value, str) or len(value) > 80:
        raise ValueError
    normal = unicodedata.normalize("NFKC", value)
    if (len(normal) > 80 or _ЗАПРЕЩЕНО.search(normal)
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value)):
        raise ValueError
    return value


def метки_для_демо(group: str, role: str) -> dict[str, str]:
    """Разрешаем только названия и простые знаки, без ссылок и данных авторизации."""
    for raw, limit in ((group, 64), (role, 48)):
        value = _строка(raw)
        if (len(value) > limit or len(unicodedata.normalize("NFKC", value)) > limit
                or any(not c.isalnum() and c not in " _-–—,():" for c in value)):
            raise ValueError("Некорректная метка")
    group, role = нормализовать_метки(group, role)
    return {"группа": group, "роль": role}


def _профили(data: dict) -> list[_Профиль]:
    if not isinstance(data, dict) or data.keys() - {"accounts", "active"}:
        raise ValueError
    rows = data.get("accounts")
    if not isinstance(rows, dict) or len(rows) > МАКСИМУМ_ПРОФИЛЕЙ:
        raise ValueError
    if data.get("active") is not None and _строка(data["active"]) not in rows:
        raise ValueError
    result = []
    for name, row in rows.items():
        if not isinstance(row, dict) or row.keys() - {"steam_id", "asf_bot", "display_name"}:
            raise ValueError
        result.append(_Профиль(
            _строка(name), _строка(row.get("steam_id", "")), _строка(row.get("asf_bot", "")),
            _строка(row.get("display_name", name)),
        ))
    return result


def _разобрать(raw: bytes) -> dict:
    if not isinstance(raw, bytes) or len(raw) > МАКСИМУМ_БАЙТ:
        raise ValueError
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)


def _занятые_ключи(existing: dict | None, demo: bool) -> dict[tuple[int, str], _Профиль]:
    taken = {}
    if existing is None:
        return taken
    for row in _профили(existing):
        if row.ошибки(demo):
            raise ValueError
        for key in enumerate(row.ключи()):
            if key in taken:
                raise ValueError
            taken[key] = row
    return taken


def предпросмотр_импорта_steam(
    пакет: bytes, действующие: dict | None, *, демо: bool = False,
) -> tuple[tuple[str, ...], ...]:
    """Причины идут в порядке записей JSON. Пустой кортеж означает новый профиль."""
    try:
        rows = _профили(_разобрать(пакет))
        if not rows:
            raise ValueError
    except (ValueError, RecursionError):
        raise ОшибкаИмпорта("Файл профилей отклонён") from None
    try:
        taken = _занятые_ключи(действующие, демо)
    except ValueError:
        raise ОшибкаПрофилей("Не удалось проверить действующие профили") from None

    counts = Counter(key for row in rows for key in enumerate(row.ключи()))
    result = []
    for row in rows:
        reasons = row.ошибки(демо)
        keys = tuple(enumerate(row.ключи()))
        reasons.extend(_ПОВТОРЫ[i] for i, value in keys if value and counts[i, value] > 1)
        if taken.get(keys[0]) == row:
            # При повторе внутри пакета даже точное совпадение требует проверки.
            if not reasons:
                reasons.append("Уже есть")
        else:
            reasons.extend(_КОНФЛИКТЫ[key[0]] for key in keys if key in taken)
        result.append(tuple(reasons))
    return tuple(result)


def _обычный(info: os.stat_result) -> bool:
    return (
        stat.S_ISREG(info.st_mode) and not _точка_перенаправления(info)
        and info.st_nlink == 1 and info.st_size <= МАКСИМУМ_БАЙТ
    )


def прочитать_профили_для_импорта(path: Path) -> dict | None:
    """Только отсутствие файла в доступном каталоге означает отсутствие профилей."""
    try:
        if path.name != "steam_accounts.json" or ".." in path.parts or _сетевой_путь(path):
            raise ValueError
        if not _каталог_и_родители_обычные(path.parent):
            raise ValueError
        try:
            initial = path.lstat()
        except FileNotFoundError:
            if not _каталог_и_родители_обычные(path.parent):
                raise ValueError from None
            return None
        if not _обычный(initial):
            raise ValueError
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            before = os.fstat(stream.fileno())
            if not _обычный(before) or not _тот_же_файл(initial, before) or not _каталог_и_родители_обычные(path.parent):
                raise ValueError
            raw = stream.read(МАКСИМУМ_БАЙТ + 1)
            after = os.fstat(stream.fileno())
            final = path.lstat()
            if (len(raw) != before.st_size or not _метаданные_дескриптора_не_менялись(before, after)
                    or not _обычный(after) or not _обычный(final) or not _тот_же_файл(after, final)
                    or not _каталог_и_родители_обычные(path.parent)):
                raise ValueError
        data = _разобрать(raw)
        if data is None:
            raise ValueError
        _занятые_ключи(data, False)
        return data
    except (OSError, ValueError, RecursionError):
        raise ОшибкаПрофилей("Локальная конфигурация недоступна для проверки") from None
