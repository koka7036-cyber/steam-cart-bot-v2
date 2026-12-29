"""Подготовка локального импорта Steam-карт без выдачи и внешних записей."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json

from services.steam_account_inventory import сформировать_кэш_инвентаря
from services.steam_account_inventory_projection import проектировать_остаток_аккаунта
from services.steam_inventory_warehouse_import import проверить_снимки_steam
from services.steam_set_product_rules import SteamSetProductRules, сформировать_карту_поступления_steam
from services.sqlite_trading_store import SQLiteТорговоеХранилище


class SteamStockImportConflict(ValueError):
    """Предпросмотр устарел, требуется новая сверка."""


class SteamStockImportBusy(RuntimeError):
    """Локальный склад занят другим процессом."""


def сверить_импорт_склада_steam(
    снимки, правила, хранилище, legacy, *, ожидаемый_отпечаток=None,
):
    """Подготовить или явно применить карту свободных единиц.

    Вызывающая сторона при записи удерживает межпроцессную блокировку данных
    и заново получает подтверждённые снимки и журналы. Передача отпечатка
    означает согласие применить именно повторно рассчитанный план.
    """
    проверить_снимки_steam(снимки)
    if not isinstance(правила, SteamSetProductRules) or not isinstance(хранилище, SQLiteТорговоеХранилище):
        raise ValueError("Правила и склад Steam не подтверждены")
    if not isinstance(legacy, tuple) or len(legacy) != 4:
        raise ValueError("Журналы Steam не подтверждены")
    if ожидаемый_отпечаток is not None and (
        not isinstance(ожидаемый_отпечаток, str) or len(ожидаемый_отпечаток) != 64
        or any(c not in "0123456789abcdef" for c in ожидаемый_отпечаток)
    ):
        raise ValueError("Некорректный отпечаток предпросмотра")
    orders, vouchers, consumed, consumed_by_owner = legacy
    units = {}
    observed = excluded = 0
    for snapshot in снимки.снимки:
        cache = сформировать_кэш_инвентаря(snapshot, 0)
        free = проектировать_остаток_аккаунта(
            cache, snapshot.steamid64, orders, vouchers, consumed, consumed_by_owner, strict=True,
        )
        free_assets = {asset for game in free["games"].values() for ids in game.values() for asset in ids}
        mapped = сформировать_карту_поступления_steam(snapshot, правила)
        observed += len(snapshot.cards)
        for card in snapshot.cards:
            if card.unit_id in mapped and card.asset_id in free_assets and card.tradable is True:
                units[card.unit_id] = mapped[card.unit_id]
            else:
                excluded += 1
    if len(units) > 10_000:
        raise ValueError("Импорт превышает лимит 10 000 единиц")
    report, new_units = хранилище.предпросмотреть_сверку_единиц(units) if units else (None, ())
    new = report.новых if report else 0
    available = report.свободных if report else 0
    blocked = report.заблокированных if report else 0
    payload = [sorted(units.items()), new_units, available, blocked]
    fingerprint = sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    if ожидаемый_отпечаток is not None:
        if fingerprint != ожидаемый_отпечаток:
            raise SteamStockImportConflict("План изменился. Выполните предпросмотр заново.")
        if units:
            хранилище.сверить_единицы_товаров(units, применить=True, ожидаемые_новые=new_units)
    return {
        "всего": observed, "исключено": excluded, "новых": new, "свободных": available,
        "заблокировано": blocked, "товары": dict(Counter(units.values())),
        "отпечаток": fingerprint, "применено": ожидаемый_отпечаток is not None,
    }
