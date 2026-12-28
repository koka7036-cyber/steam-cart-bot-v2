"""Идемпотентная связь существующего FunPay-резерва с торговым ядром."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from copy import deepcopy
import hashlib
from typing import Any

from services.sqlite_trading_store import (
    НедостаточноЕдиниц,
    SQLiteТорговоеХранилище,
)
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_inventory_reservation_adapter import (
    КАРТ_НА_НАБОРЕ,
    SteamInventoryReservationAdapter,
    проверить_размер_набора_steam,
)
from services.steam_account_inventory import проверить_класс_steam
from services.steam_inventory_warehouse_import import проверить_снимки_steam
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules
from services.trading_core import (
    Заказ,
    Резерв,
    СостояниеЗаказа,
    СостояниеРезерва,
)


def связать_резерв_funpay_с_ядром(
    *,
    order: Заказ,
    funpay_record: Mapping[str, Any],
    store: SQLiteТорговоеХранилище,
    persist_reservation_link: Callable[[str], None],
    карт_на_наборе: int = КАРТ_НА_НАБОРЕ,
) -> Резерв:
    """Создать или повторно сверить exact core reserve, затем сохранить его ID.

    Сначала требует уже сохранённый legacy FunPay reserve и точное соответствие
    стабильного номера, SKU, числа наборов, Steam-владельца и asset ID. Core
    inventory должен заранее содержать те же owner-scoped unit ID. SQLite
    фиксирует резерв до вызова ``persist_reservation_link``; если запись JSON
    завершается ошибкой, повтор вызова найдёт резерв по заказу и безопасно
    повторит только запись ссылки. Вызывающая сторона обязана вызывать функцию
    под FunPay ledger lock и записывать ссылку в актуальную запись ledger.

    Функция не читает Steam/ASF, не меняет legacy stock cache и не подключена
    к FunPay runtime.
    """
    if not isinstance(order, Заказ) or order.площадка != "FunPay":
        raise ValueError("Для связи резерва требуется нормализованный заказ FunPay")
    if order.состояние not in {
        СостояниеЗаказа.ОПЛАЧЕН,
        СостояниеЗаказа.В_ОБРАБОТКЕ,
        СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
    }:
        raise ValueError("Резерв ядра разрешён только для оплаченного заказа")
    if not isinstance(funpay_record, Mapping):
        raise ValueError("Запись FunPay недоступна")
    if not isinstance(store, SQLiteТорговоеХранилище):
        raise ValueError("Торговое хранилище SQLite недоступно")
    if not callable(persist_reservation_link):
        raise ValueError("Сохранение ссылки на резерв недоступно")

    order_number = funpay_record.get("funpay_order_number")
    if (
        not isinstance(order_number, str)
        or not order_number.isascii()
        or not order_number.isalnum()
        or not 4 <= len(order_number) <= 24
    ):
        raise ValueError("Стабильный номер FunPay не подтверждён")
    order_number = order_number.upper()
    if (
        order.идентификатор != order_number
        or funpay_record.get("key") != f"fp-order-{order_number}"
        or order.ключ_идемпотентности != f"FunPay:{order_number}"
    ):
        raise ValueError("Номер или ключ заказа FunPay не совпадает")
    if funpay_record.get("status") != "reserved":
        raise ValueError("Legacy резерв FunPay не находится в подтверждённом состоянии")
    sets_total = funpay_record.get("sets_total")
    if type(sets_total) is not int or sets_total != order.количество:
        raise ValueError("Количество наборов FunPay не совпадает с нормализованным заказом")

    legacy_reservation = funpay_record.get("reservation")
    if not isinstance(legacy_reservation, Mapping):
        raise ValueError("В записи FunPay отсутствует сохранённый резерв")
    steamid64 = legacy_reservation.get("steamid64")
    raw_asset_ids = legacy_reservation.get("asset_ids")
    if not isinstance(raw_asset_ids, (list, tuple)) or isinstance(raw_asset_ids, (str, bytes)):
        raise ValueError("Список Steam asset ID в резерве FunPay повреждён")
    asset_ids: list[str] = []
    for asset_id in raw_asset_ids:
        if isinstance(asset_id, bool) or not isinstance(asset_id, (str, int)):
            raise ValueError("Steam asset ID в резерве FunPay задан некорректно")
        value = str(asset_id)
        if not value.isascii() or not value.isdigit() or str(int(value)) != value:
            raise ValueError("Steam asset ID в резерве FunPay задан неканонически")
        asset_ids.append(value)
    размер = проверить_размер_набора_steam(карт_на_наборе)
    if (
        len(asset_ids) != order.количество * размер
        or len(asset_ids) != len(set(asset_ids))
    ):
        raise ValueError("Число уникальных карточек FunPay не соответствует размеру наборов")
    try:
        expected_units = tuple(
            сформировать_идентификатор_единицы(steamid64, asset_id)
            for asset_id in asset_ids
        )
    except (TypeError, ValueError):
        raise ValueError("Steam-владелец резерва FunPay не подтверждён") from None

    linked_id = funpay_record.get("core_reservation_id")
    if linked_id is not None:
        if not isinstance(linked_id, str) or not linked_id or linked_id != linked_id.strip():
            raise ValueError("Ссылка FunPay на резерв ядра задана некорректно")
        reservation = store.получить_резерв(linked_id)
        if reservation is None:
            raise ValueError("ссылка FunPay не подтверждена сохранённым резервом ядра")
    else:
        reservation = store.получить_резерв_заказа("FunPay", order_number)

    if reservation is None:
        reserve_order = order
        if order.состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН:
            reserve_order = Заказ(
                площадка=order.площадка,
                идентификатор=order.идентификатор,
                товар_id=order.товар_id,
                количество=order.количество,
                состояние=СостояниеЗаказа.ОПЛАЧЕН,
                ключ_идемпотентности=order.ключ_идемпотентности,
            )
        reserve_id = "funpay-" + hashlib.sha256(
            f"FunPay:{order_number}".encode("ascii")
        ).hexdigest()[:32]
        try:
            reservation = SteamInventoryReservationAdapter(store).зарезервировать_наборы(
                reserve_order,
                reserve_id,
                steamid64,
                asset_ids,
                карт_на_наборе=размер,
            )
        except НедостаточноЕдиниц:
            raise ValueError("точные активы FunPay недоступны в общем складе") from None

    saved_order = store.получить_заказ("FunPay", order_number)
    if (
        reservation.состояние is not СостояниеРезерва.СОЗДАН
        or reservation.заказ_id != f"FunPay:{order_number}"
        or reservation.товар_id != order.товар_id
        or reservation.единицы != expected_units
        or saved_order is None
        or saved_order.товар_id != order.товар_id
        or saved_order.количество != order.количество
        or saved_order.ключ_идемпотентности != order.ключ_идемпотентности
        or saved_order.состояние is not СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
        or (linked_id is not None and reservation.идентификатор != linked_id)
    ):
        raise ValueError("Резерв ядра не совпадает с точным резервом FunPay")

    if linked_id is None:
        persist_reservation_link(reservation.идентификатор)
    return reservation


def связать_запись_funpay_с_ядром(
    *,
    order: Заказ,
    store: SQLiteТорговоеХранилище,
    правила: SteamSetProductRules,
    снимки: ПодтверждённыеСнимкиПрофилейSteam,
    ledger_lock,
    load_ledger: Callable[[], Mapping],
    save_ledger: Callable[[dict], None],
) -> Резерв:
    """Связать актуальную запись журнала с ядром под общей блокировкой FunPay.

    Требует свежий пакет снимков ASF и точный состав набора по классам.
    ``save_ledger`` обязан атомарно сохранять весь журнал или выбрасывать ошибку.
    При сбое записи SQLite-резерв остаётся и повтор восстанавливает ссылку.
    Функция не вызывается обработчиком заказов и не выполняет выдачу.
    """
    if not isinstance(order, Заказ) or order.площадка != "FunPay":
        raise ValueError("Для связи требуется нормализованный заказ FunPay")
    if not isinstance(правила, SteamSetProductRules):
        raise ValueError("Правила Steam-наборов не подтверждены")
    if not callable(load_ledger) or not callable(save_ledger):
        raise ValueError("Чтение и сохранение журнала FunPay недоступны")
    классы = правила.классы(order.товар_id)
    with ledger_lock:
        проверить_снимки_steam(снимки)
        ledger = load_ledger()
        if not isinstance(ledger, Mapping) or not isinstance(ledger.get("orders"), Mapping):
            raise ValueError("Журнал FunPay не подтверждён")
        key = f"fp-order-{order.идентификатор}"
        record = ledger["orders"].get(key)
        if not isinstance(record, Mapping) or not isinstance(record.get("reservation"), Mapping):
            raise ValueError("Запись резерва FunPay не найдена")
        owner = record["reservation"].get("steamid64")
        assets = record["reservation"].get("asset_ids")
        if not isinstance(owner, str) or not isinstance(assets, (list, tuple)):
            raise ValueError("Владелец или карточки резерва FunPay не подтверждены")
        snapshot = next((s for s in снимки.снимки if s.steamid64 == owner), None)
        if snapshot is None:
            raise ValueError("Владелец резерва отсутствует в снимках Steam")
        cards = {card.asset_id: card for card in snapshot.cards}
        counts = Counter()
        for asset in assets:
            if isinstance(asset, bool) or not isinstance(asset, (str, int)):
                raise ValueError("Некорректный asset ID резерва FunPay")
            card = cards.get(str(asset))
            if card is None:
                raise ValueError("Актив FunPay отсутствует в свежем снимке владельца")
            counts[проверить_класс_steam(card.class_id, card.instance_id)] += 1
        if counts != Counter({identity: order.количество for identity in классы}):
            raise ValueError("Состав резерва FunPay не соответствует правилам Steam-набора")

        def сохранить(reservation_id: str) -> None:
            updated = deepcopy(dict(ledger))
            updated["orders"][key]["core_reservation_id"] = reservation_id
            save_ledger(updated)

        return связать_резерв_funpay_с_ядром(
            order=order, funpay_record=record, store=store,
            persist_reservation_link=сохранить, карт_на_наборе=len(классы),
        )
