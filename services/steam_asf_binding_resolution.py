"""Разрешение ожидаемых владельцев выбранных ASF-профилей без доступа к сети."""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
import re

from services.steam_asset_identity import сформировать_идентификатор_единицы

_BOT = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)


def resolve_expected_steam_ids(
    accounts: Mapping, bot_names: Sequence[str],
) -> tuple[dict[str, str], dict[str, str]]:
    """Вернуть ожидаемые SteamID64 и причины отказа по исходным именам ASF.

    Привязка считается пригодной только при единственном профиле, единственном
    владельце и каноническом SteamID64. Это ожидаемый ID из конфигурации,
    фактического владельца подтверждает отдельная проверка ASF.
    """
    if not isinstance(accounts, Mapping):
        raise ValueError("Список профилей Steam задан некорректно.")
    if (not isinstance(bot_names, (list, tuple)) or not 1 <= len(bot_names) <= 8
            or any(not isinstance(bot, str) or not _BOT.fullmatch(bot) for bot in bot_names)
            or len({bot.casefold() for bot in bot_names}) != len(bot_names)):
        raise ValueError("Выберите от 1 до 8 разных профилей ASF.")

    by_bot = defaultdict(list)
    names = Counter()
    owners = Counter()
    for name, account in accounts.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(account, Mapping):
            raise ValueError("Список профилей Steam задан некорректно.")
        names[name.strip().casefold()] += 1
        raw_bot = account.get("asf_bot")
        if raw_bot is None or raw_bot == "":
            continue
        if not isinstance(raw_bot, str):
            raise ValueError("Список привязок ASF задан некорректно.")
        bot = raw_bot.strip()
        if not _BOT.fullmatch(bot):
            raise ValueError("Список привязок ASF задан некорректно.")
        owner = account.get("steam_id")
        try:
            if not isinstance(owner, str):
                raise ValueError()
            сформировать_идентификатор_единицы(owner, "1")
        except (ValueError, TypeError):
            owner = None
        if owner is not None:
            owners[owner] += 1
        by_bot[bot.casefold()].append((name, raw_bot, owner))

    expected, reasons = {}, {}
    for bot in bot_names:
        matches = by_bot.get(bot.casefold(), [])
        if not matches:
            reasons[bot] = "нет привязки"
        elif len(matches) != 1:
            reasons[bot] = "неоднозначная привязка"
        else:
            name, raw_bot, owner = matches[0]
            if names[name.strip().casefold()] != 1 or (owner is not None and owners[owner] != 1):
                reasons[bot] = "неоднозначная привязка"
            elif name != name.strip() or raw_bot != raw_bot.strip() or owner is None:
                reasons[bot] = "некорректная привязка"
            else:
                expected[bot] = owner
    return expected, reasons
