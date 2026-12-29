"""План точного резерва Playerok без записи и внешних торговых действий."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import time

from product_model import Product
from services.playerok_verified_digital import проверить_цифровой_заказ_playerok
from services.sqlite_trading_store import (
    КонфликтРезервирования, НедостаточноЕдиниц, SQLiteТорговоеХранилище,
)
from services.steam_account_inventory import (
    проверить_класс_steam, сформировать_кэш_инвентаря,
)
from services.steam_account_inventory_projection import проектировать_остаток_аккаунта
from services.steam_asset_identity import разобрать_идентификатор_единицы
from services.steam_inventory_warehouse_import import проверить_снимки_steam
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules, проверить_состав_набора_steam
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеРезерва


@dataclass(frozen=True, slots=True)
class ПланРезерваSteamPlayerok:
    заказ: Заказ
    единицы: tuple[str, ...]
    steamid64: str


def спланировать_резерв_steam_playerok(*, record, event, quantity, catalog, rules, snapshots, store, legacy):
    """Вернуть точные единицы одного профиля или None для не-Steam товара.

    legacy содержит журналы FunPay, ваучеров и списаний с владельцами. Повтор
    возвращает только уже сохранённый совпадающий резерв. План требует отдельной
    атомарной фиксации ядром с fencing token события.
    """
    if not isinstance(record, Mapping) or not isinstance(catalog, Sequence) or isinstance(catalog, (str, bytes)):
        raise ValueError("Журнал или каталог Playerok не подтверждён")
    if any(not isinstance(p, Product) for p in catalog):
        raise ValueError("Каталог Playerok не подтверждён")
    item_id = record.get("item_id")
    if not isinstance(item_id, str) or not item_id:
        return None
    matches = [p for p in catalog if p.playerok_item_id == item_id]
    if not any(p.delivery_method == "steam_trade" for p in matches):
        return None
    if (len(matches) != 1 or matches[0].catalog_active is not True
            or sum(p.product_id == matches[0].product_id for p in catalog) != 1):
        raise ValueError("Steam-объявление Playerok неоднозначно или отключено")
    product = matches[0]
    if type(product.playerok_sets_per_item) is not int or product.playerok_sets_per_item not in (1, 5):
        raise ValueError("Размер продажи Steam-наборов не подтверждён")
    if record.get("sets") is not None and record["sets"] != product.playerok_sets_per_item:
        raise ValueError("Размер набора в журнале не совпадает с каталогом")
    verified = проверить_цифровой_заказ_playerok(record, event, количество=quantity)
    if verified.покупка is None:
        raise ValueError("Заказ Playerok не подтверждён: " + str(verified.причина))
    if (not isinstance(rules, SteamSetProductRules) or not isinstance(store, SQLiteТорговоеХранилище)
            or not isinstance(snapshots, ПодтверждённыеСнимкиПрофилейSteam)):
        raise ValueError("Склад, правила или снимки Steam не подтверждены")
    owners, _ = проверить_снимки_steam(snapshots)
    classes = rules.классы(product.product_id)
    count = verified.покупка.продаж * product.playerok_sets_per_item
    if count * len(classes) > 10_000:
        raise ValueError("Превышен лимит точного Steam-резерва")
    order = Заказ("Playerok", verified.покупка.заказ_id, product.product_id, count,
                  СостояниеЗаказа.ОПЛАЧЕН, f"Playerok:{verified.покупка.заказ_id}")
    if not isinstance(legacy, tuple) or len(legacy) != 4:
        raise ValueError("Журналы резервов Steam не подтверждены")
    orders, vouchers, consumed, consumed_by_owner = legacy
    if (not isinstance(orders, Mapping) or not isinstance(vouchers, Mapping)
            or not isinstance(consumed, (tuple, list)) or not isinstance(consumed_by_owner, Mapping)):
        raise ValueError("Журналы резервов Steam не подтверждены")
    existing = store.получить_резерв_заказа("Playerok", order.идентификатор)
    if existing is not None:
        saved = store.получить_заказ("Playerok", order.идентификатор)
        if (existing.состояние is not СостояниеРезерва.СОЗДАН
                or existing.заказ_id != f"Playerok:{order.идентификатор}"
                or existing.товар_id != order.товар_id or saved is None
                or saved.товар_id != order.товар_id or saved.количество != count
                or saved.ключ_идемпотентности != order.ключ_идемпотентности
                or saved.состояние is not СостояниеЗаказа.РЕЗЕРВ_СОЗДАН):
            raise КонфликтРезервирования("Существующий резерв Playerok не совпадает с заказом")
        refs = tuple(map(разобрать_идентификатор_единицы, existing.единицы))
        if not refs or len({ref.steamid64 for ref in refs}) != 1 or refs[0].steamid64 not in owners:
            raise КонфликтРезервирования("Владелец существующего резерва не подтверждён")
        owner = refs[0].steamid64
        assets = tuple(ref.asset_id for ref in refs)
        проверить_состав_набора_steam(snapshots, rules, product.product_id, owner, assets, count)
        candidates = ((owner, existing.единицы),)
    else:
        candidates = None

    available = set(store.свободные_единицы(product.product_id)) if existing is None else set(existing.единицы)
    for snapshot in snapshots.снимки:
        owner = snapshot.steamid64
        if candidates is not None and owner != candidates[0][0]:
            continue
        cache = сформировать_кэш_инвентаря(snapshot, time.time())
        projected = проектировать_остаток_аккаунта(
            cache, owner, orders, vouchers, consumed, consumed_by_owner, strict=True,
        )
        free = {asset for game in projected["games"].values() for group in game.values() for asset in group}
        buckets = {pair: [] for pair in classes}
        for card in snapshot.cards:
            if card.tradable is not True or card.asset_id not in free or card.unit_id not in available:
                continue
            pair = проверить_класс_steam(card.class_id, card.instance_id)
            if pair in buckets:
                buckets[pair].append(card.unit_id)
        eligible = {unit for bucket in buckets.values() for unit in bucket}
        if candidates is not None:
            units = candidates[0][1]
            if not set(units).issubset(eligible):
                raise КонфликтРезервирования("Карты существующего резерва заняты или отсутствуют")
            return ПланРезерваSteamPlayerok(order, units, owner)
        if all(len(bucket) >= count for bucket in buckets.values()):
            units = tuple(unit for pair in classes for unit in sorted(buckets[pair])[:count])
            return ПланРезерваSteamPlayerok(order, units, owner)
    raise НедостаточноЕдиниц("Нет полного доступного Steam-комплекта одного владельца")
