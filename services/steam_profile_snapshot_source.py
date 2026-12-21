"""Проверенные снимки ASF по профилям Steam без записи на склад."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
import time
from typing import Any

from services.steam_account_inventory import SteamAccountInventorySnapshot
from services.steam_asset_identity import (
    разобрать_идентификатор_единицы,
    сформировать_идентификатор_единицы,
)
from services.steam_asf_inventory_adapter import snapshot_from_asf_inventory_page


class НеподтверждённаяПривязкаSteam(ValueError):
    """ASF не подтвердил владельца запрошенного инвентаря."""


def подтвердить_владельца_steam(проверить_привязку, bot_name: str, owner: str) -> None:
    try:
        identity = проверить_привязку(bot_name, owner)
    except Exception:
        raise НеподтверждённаяПривязкаSteam("Не удалось подтвердить SteamID64 профиля ASF") from None
    if (
        not isinstance(identity, Mapping)
        or identity.get("состояние") != "подтверждено"
        or identity.get("подключено") is not True
        or identity.get("совпадает") is not True
    ):
        raise НеподтверждённаяПривязкаSteam("SteamID64 одного из профилей ASF не подтверждён")


@dataclass(frozen=True, slots=True)
class ПодтверждённыеСнимкиПрофилейSteam:
    """Полные снимки и их порядок; данные не содержат сессии или credentials.

    ``получено_монотонно`` существует только в памяти текущего процесса и не
    является пригодной для сохранения датой или доказательством сессии.
    """

    порядок_профилей: tuple[str, ...]
    снимки: tuple[SteamAccountInventorySnapshot, ...]
    steamid64_по_профилям: tuple[str, ...]
    имя_профиля_по_steamid64: Mapping[str, str]
    получено_монотонно: float = field(default_factory=time.monotonic)


def прочитать_подтверждённые_снимки_профилей_steam(
    конфигурация: Mapping[str, Any],
    проверить_привязку: Callable[[str, str], Mapping[str, Any]],
    прочитать_инвентарь: Callable[[str], Mapping[str, Any]],
) -> ПодтверждённыеСнимкиПрофилейSteam:
    """Проверить все ASF identity bindings, затем получить полные снимки.

    Ни один inventory GET не выполняется, пока не подтверждены все настроенные
    профили. Функция только читает ASF и строит owner-scoped snapshots; она не
    меняет конфигурацию, склад или резервы. Сетевые функции передаются явно,
    поэтому тесты не требуют ASF или авторизованных Steam-аккаунтов.
    """
    if not isinstance(конфигурация, Mapping):
        raise ValueError("Конфигурация профилей Steam недоступна")
    accounts = конфигурация.get("accounts")
    active = конфигурация.get("active")
    if not isinstance(accounts, dict) or not accounts or len(accounts) > 32:
        raise ValueError("Список профилей Steam не подтверждён")
    if not callable(проверить_привязку) or not callable(прочитать_инвентарь):
        raise ValueError("Функции проверки ASF недоступны")

    profile_order = (
        (active, *(name for name in accounts if name != active))
        if isinstance(active, str) and active in accounts
        else tuple(accounts)
    )
    profiles: list[tuple[str, str, str, str]] = []
    owners: set[str] = set()
    for profile_name in profile_order:
        account = accounts.get(profile_name)
        if (
            not isinstance(profile_name, str)
            or not profile_name.strip()
            or len(profile_name) > 80
            or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in profile_name)
            or not isinstance(account, Mapping)
        ):
            raise ValueError("Профиль Steam изменился во время проверки")
        owner = account.get("steam_id")
        bot_name = account.get("asf_bot")
        display_name = account.get("display_name")
        if (
            not isinstance(owner, str)
            or not isinstance(bot_name, str)
            or not bot_name
            or len(bot_name) > 128
            or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in bot_name)
            or "/" in bot_name
            or "\\" in bot_name
            or not isinstance(display_name, str)
            or not display_name.strip()
            or len(display_name) > 80
            or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in display_name)
            or owner in owners
        ):
            raise ValueError("Привязка Steam-профиля не подтверждена")
        try:
            canonical_owner = разобрать_идентификатор_единицы(
                сформировать_идентификатор_единицы(owner, "1"),
            ).steamid64
        except (TypeError, ValueError):
            raise ValueError("В профиле задан некорректный SteamID64") from None
        if canonical_owner != owner:
            raise ValueError("SteamID64 профиля задан неканонически")
        owners.add(owner)
        profiles.append((profile_name, canonical_owner, bot_name, display_name.strip()))

    # Validate all identities before any inventory call to avoid partial batch results.
    for _profile_name, owner, bot_name, _display_name in profiles:
        подтвердить_владельца_steam(проверить_привязку, bot_name, owner)

    snapshots: list[SteamAccountInventorySnapshot] = []
    names_by_owner: dict[str, str] = {}
    for profile_name, owner, bot_name, display_name in profiles:
        try:
            page = прочитать_инвентарь(bot_name)
            snapshot = snapshot_from_asf_inventory_page(page, owner)
        except Exception:
            raise ValueError("Не удалось получить полный снимок ASF для профиля Steam") from None
        if snapshot.steamid64 != owner:
            raise ValueError("Владелец снимка ASF не совпадает с профилем Steam")
        snapshots.append(snapshot)
        names_by_owner[owner] = display_name

    return ПодтверждённыеСнимкиПрофилейSteam(
        tuple(profile_name for profile_name, *_ in profiles),
        tuple(snapshots),
        tuple(owner for _, owner, *_ in profiles),
        MappingProxyType(names_by_owner),
    )
