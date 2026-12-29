"""Подсчёт полных Steam-наборов по свежим снимкам и свободным единицам ядра."""
from collections import Counter

from services.steam_account_inventory import сформировать_кэш_инвентаря
from services.steam_account_inventory_projection import проектировать_остаток_аккаунта
from services.steam_inventory_warehouse_import import проверить_снимки_steam
from services.steam_set_product_rules import SteamSetProductRules, сформировать_карту_поступления_steam


def рассчитать_свободные_наборы_steam(профили, правила, legacy, прочитать_свободные):
    """Вернуть число полных наборов по каждому владельцу в порядке профилей.

    Карточки должны одновременно присутствовать в свежем снимке, быть доступны
    после legacy-фильтра и числиться свободными за тем же товаром в ядре.
    """
    проверить_снимки_steam(профили)
    if not isinstance(правила, SteamSetProductRules) or not isinstance(legacy, tuple) or len(legacy) != 4:
        raise ValueError("Правила и журналы Steam не подтверждены")
    if not callable(прочитать_свободные):
        raise ValueError("Чтение свободного склада недоступно")
    candidates = {}
    for snapshot in профили.снимки:
        cache = сформировать_кэш_инвентаря(snapshot, 0)
        free = проектировать_остаток_аккаунта(cache, snapshot.steamid64, *legacy, strict=True)
        assets = {asset for game in free["games"].values() for ids in game.values() for asset in ids}
        mapped = сформировать_карту_поступления_steam(snapshot, правила)
        for card in snapshot.cards:
            if card.unit_id in mapped and card.asset_id in assets and card.tradable is True:
                candidates[card.unit_id] = mapped[card.unit_id]
    if len(candidates) > 10_000:
        raise ValueError("Проверка превышает лимит 10 000 карточек")
    available = прочитать_свободные(candidates)
    if not isinstance(available, set) or not available <= candidates.keys():
        raise ValueError("Свободные единицы склада не подтверждены")
    result = {product: [] for product in правила.товары()}
    for snapshot in профили.снимки:
        counts = Counter()
        for card in snapshot.cards:
            if card.unit_id in available:
                counts[(candidates[card.unit_id], (card.class_id, card.instance_id))] += 1
        for product in result:
            result[product].append(min(counts[(product, pair)] for pair in правила.классы(product)))
    проверить_снимки_steam(профили)
    return {product: tuple(counts) for product, counts in result.items()}
