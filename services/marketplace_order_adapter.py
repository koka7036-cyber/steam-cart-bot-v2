"""Read-only projections of existing marketplace ledger records.

The adapters never persist state or infer product identity. A caller must pass
an explicitly confirmed product ID; unmapped or malformed records fail closed.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from services.trading_core import Заказ, СостояниеЗаказа
from product_model import Product


@dataclass(frozen=True)
class РезультатПроекции:
    заказ: Заказ | None
    причина: str | None = None

    def __post_init__(self) -> None:
        if (self.заказ is None) == (self.причина is None):
            raise ValueError("Результат должен содержать заказ или причину отказа")
        if self.причина is not None and (not isinstance(self.причина, str) or not self.причина):
            raise ValueError("Причина отказа должна быть непустой строкой")


_СОСТОЯНИЯ_FUNPAY = {
    "awaiting_input": СостояниеЗаказа.ОПЛАЧЕН,
    "input_received": СостояниеЗаказа.В_ОБРАБОТКЕ,
    "reserved": СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
    "sending": СостояниеЗаказа.ВЫДАЁТСЯ,
    "delivery_uncertain": СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА,
    "offer_sent": СостояниеЗаказа.ВЫДАН,
    "offer_pending_confirmation": СостояниеЗаказа.ВЫДАН,
    "completed": СостояниеЗаказа.ЗАВЕРШЁН,
    "cancelled": СостояниеЗаказа.ОТМЕНЁН,
    "refunded": СостояниеЗаказа.ВОЗВРАТ,
    "review": СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
    "retry_required": СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
    "refund_review": СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
    "completion_review": СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
}

_СОСТОЯНИЯ_PLAYEROK = {
    "paid": СостояниеЗаказа.ОПЛАЧЕН,
    "pending": СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ,
    "sent": СостояниеЗаказа.ВЫДАН,
    "confirmed": СостояниеЗаказа.ЗАВЕРШЁН,
    "rolled_back": СостояниеЗаказа.ВОЗВРАТ,
    "problem": СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
    "problem_resolved": СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА,
}

_ДОПУСТИМЫЕ_СОСТОЯНИЯ_ВЫДАЧИ_PLAYEROK = {
    "awaiting_trade_url",
    "manual_review",
    "needs_review",
    "awaiting_payment",
    "sent",
    "confirmed",
    "rolled_back",
    "problem",
    "problem_resolved",
}


def _отказ(причина: str) -> РезультатПроекции:
    return РезультатПроекции(None, причина)


def _идентификатор(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if not normalized or len(normalized) > 128 or any(
        ord(char) < 32
        or 0x7F <= ord(char) <= 0x9F
        or 0xD800 <= ord(char) <= 0xDFFF
        or char in "\u2028\u2029"
        for char in normalized
    ):
        return None
    if "http://" in normalized.lower() or "https://" in normalized.lower():
        return None
    return normalized


def _количество(value: Any) -> int | None:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        return None
    return value


def _проецировать(
    record: Any,
    *,
    площадка: str,
    идентификатор: Any,
    товар_id: Any,
    количество: Any,
    состояние: СостояниеЗаказа,
) -> РезультатПроекции:
    if not isinstance(record, Mapping):
        return _отказ("record_invalid")
    safe_id = _идентификатор(идентификатор)
    if not safe_id:
        return _отказ("stable_order_id_missing")
    safe_product_id = _идентификатор(товар_id)
    if not safe_product_id:
        return _отказ("product_identity_missing")
    safe_quantity = _количество(количество)
    if safe_quantity is None:
        return _отказ("quantity_invalid")
    try:
        order = Заказ(
            площадка=площадка,
            идентификатор=safe_id,
            товар_id=safe_product_id,
            количество=safe_quantity,
            состояние=состояние,
            ключ_идемпотентности=f"{площадка}:{safe_id}",
        )
    except (TypeError, ValueError):
        return _отказ("record_invalid")
    return РезультатПроекции(order)


def проецировать_funpay_заказ(record: Any, *, товар_id: str | None = None) -> РезультатПроекции:
    """Преобразовать FunPay ledger record без изменения исходной записи."""
    if not isinstance(record, Mapping):
        return _отказ("record_invalid")
    order_number = record.get("funpay_order_number")
    if (
        not isinstance(order_number, str)
        or not order_number.isascii()
        or not order_number.isalnum()
        or not 4 <= len(order_number) <= 24
    ):
        return _отказ("stable_order_id_missing")
    raw_state = record.get("status")
    state = (
        _СОСТОЯНИЯ_FUNPAY.get(raw_state, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА)
        if isinstance(raw_state, str)
        else СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
    )
    return _проецировать(
        record,
        площадка="FunPay",
        идентификатор=order_number.upper(),
        товар_id=товар_id,
        количество=record.get("sets_total"),
        состояние=state,
    )


def проецировать_playerok_заказ(record: Any, *, товар_id: str | None = None) -> РезультатПроекции:
    """Преобразовать Playerok ledger record с приоритетом review-состояний."""
    if not isinstance(record, Mapping):
        return _отказ("record_invalid")
    fulfillment = record.get("fulfillment_status")
    platform_status = record.get("platform_status")
    if not isinstance(fulfillment, str) or fulfillment not in _ДОПУСТИМЫЕ_СОСТОЯНИЯ_ВЫДАЧИ_PLAYEROK:
        state = СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
    elif (
        fulfillment in {"sent", "confirmed", "rolled_back"}
        and platform_status != fulfillment
    ):
        state = СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
    elif fulfillment in {"needs_review", "manual_review", "problem", "problem_resolved", "rolled_back"}:
        state = (
            СостояниеЗаказа.ВОЗВРАТ
            if fulfillment == "rolled_back"
            else СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
        )
    else:
        state = (
            _СОСТОЯНИЯ_PLAYEROK.get(platform_status, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА)
            if isinstance(platform_status, str)
            else СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
        )
    return _проецировать(
        record,
        площадка="Playerok",
        идентификатор=record.get("deal_id"),
        товар_id=товар_id,
        количество=record.get("sets"),
        состояние=state,
    )


def разрешить_и_проецировать_playerok_заказ(
    record: Any,
    products: Iterable[Product],
) -> РезультатПроекции:
    """Разрешить Playerok товар только по уникальному точному item_id в каталоге."""
    if not isinstance(record, Mapping):
        return _отказ("record_invalid")
    item_id = record.get("item_id")
    if not isinstance(item_id, str) or not item_id or len(item_id) > 256:
        return _отказ("product_identity_missing")
    try:
        values = tuple(products)
    except (TypeError, ValueError):
        return _отказ("catalog_invalid")
    matches = [
        product for product in values
        if isinstance(product, Product) and product.playerok_item_id == item_id
    ]
    if not matches:
        return _отказ("product_identity_missing")
    if len(matches) != 1:
        return _отказ("product_mapping_conflict")
    product = matches[0]
    if product.playerok_sets_per_item != record.get("sets"):
        return _отказ("product_mapping_quantity_mismatch")
    return проецировать_playerok_заказ(record, товар_id=product.product_id)

def разрешить_и_проецировать_funpay_заказ(
    record: Any,
    products: Iterable[Product],
    *,
    подтверждённый_lot_id: str | None = None,
) -> РезультатПроекции:
    """Проецировать заказ по подтверждённому площадкой ID лота этого заказа.

    Вызывающая сторона обязана независимо подтвердить связь ID с номером
    заказа. Кандидат, найденный по описанию, и поля произвольного события
    для этого не подходят. Результат не разрешает резервирование или выдачу.
    """
    if not isinstance(record, Mapping):
        return _отказ("record_invalid")
    if (
        not isinstance(подтверждённый_lot_id, str)
        or not подтверждённый_lot_id.isascii()
        or not подтверждённый_lot_id.isdigit()
        or not 1 <= len(подтверждённый_lot_id) <= 32
        or int(подтверждённый_lot_id) <= 0
    ):
        return _отказ("product_identity_missing")
    lot_id = str(int(подтверждённый_lot_id))
    try:
        values = tuple(products)
    except (TypeError, ValueError):
        return _отказ("catalog_invalid")
    matches = [
        product for product in values
        if isinstance(product, Product) and product.funpay_lot_id == lot_id
    ]
    if not matches:
        return _отказ("product_identity_missing")
    if len(matches) != 1:
        return _отказ("product_mapping_conflict")
    product = matches[0]
    sets_per_item = record.get("sets_per_item")
    if (
        type(sets_per_item) is not int
        or sets_per_item not in (1, 5)
        or product.funpay_sets_per_item != sets_per_item
    ):
        return _отказ("product_mapping_quantity_mismatch")
    quantity = record.get("quantity")
    sets_total = record.get("sets_total")
    if (
        type(quantity) is not int
        or not 1 <= quantity <= 100
        or type(sets_total) is not int
        or sets_total != quantity * sets_per_item
    ):
        return _отказ("quantity_invalid")
    if record.get("payment_terms_mismatch") is not None and record.get("payment_terms_mismatch") is not False:
        return _отказ("payment_terms_mismatch")
    return проецировать_funpay_заказ(record, товар_id=product.product_id)
