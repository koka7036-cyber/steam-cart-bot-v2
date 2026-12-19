"""Идемпотентная связь существующего FunPay-резерва с торговым ядром."""
from __future__ import annotations

from collections.abc import Callable, Mapping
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
)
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
    if (
        len(asset_ids) != order.количество * КАРТ_НА_НАБОРЕ
        or len(asset_ids) != len(set(asset_ids))
    ):
        raise ValueError("Резерв FunPay должен содержать ровно пять уникальных карточек на набор")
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
