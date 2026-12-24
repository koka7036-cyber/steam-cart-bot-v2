"""Проверка события Playerok перед проекцией цифровой покупки.

Событие должно поступить из доверенной очереди. Количество продаж требует
отдельного подтверждения. Поле sets в старом журнале описывает размер набора
Steam и не подтверждает количество покупок.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re

from services.digital_marketplace_binding import ПодтверждённаяПокупка
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.trading_core import ТорговоеСобытие


@dataclass(frozen=True)
class ПодтверждённоеКоличествоPlayerok:
    """Количество из независимо проверенного источника, связанное со сделкой.

    Создавать только в доверенном адаптере этого источника. Локальный sets,
    название объявления и факт оплаты не подтверждают число продаж.
    """

    заказ_id: str
    лот_id: str
    продаж: int


@dataclass(frozen=True)
class РезультатПроверкиЦифровогоPlayerok:
    покупка: ПодтверждённаяПокупка | None
    причина: str | None = None

    def __post_init__(self):
        if (self.покупка is None) == (self.причина is None):
            raise ValueError("Нужна покупка или причина отказа")


_ID = re.compile(r"[A-Za-z0-9._-]{1,128}\Z", re.ASCII)


def _отказ(причина: str) -> РезультатПроверкиЦифровогоPlayerok:
    return РезультатПроверкиЦифровогоPlayerok(None, причина)


def проверить_цифровой_заказ_playerok(
    record: object,
    event: ТорговоеСобытие,
    *,
    количество: ПодтверждённоеКоличествоPlayerok | None = None,
) -> РезультатПроверкиЦифровогоPlayerok:
    """Проверить локальные свидетельства без записи, резерва и выдачи.

    Подтверждение количества не создаётся из журнала или цены. Без отдельного
    источника количества функция возвращает отказ.
    """
    if not isinstance(record, Mapping):
        return _отказ("record_invalid")
    if type(event) is not ТорговоеСобытие or event.источник != "Playerok":
        return _отказ("paid_event_missing")
    deal_id, item_id = record.get("deal_id"), record.get("item_id")
    if not isinstance(deal_id, str) or not _ID.fullmatch(deal_id):
        return _отказ("deal_identity_missing")
    if not isinstance(item_id, str) or not _ID.fullmatch(item_id):
        return _отказ("listing_identity_missing")
    if record.get("mapping_conflict", False) is not False:
        return _отказ("mapping_conflict")
    if record.get("platform_status") != "paid":
        return _отказ("payment_unconfirmed")
    sets = record.get("sets")
    if sets is not None and (type(sets) is not int or sets not in (1, 5)):
        return _отказ("legacy_sets_invalid")
    fulfillment = record.get("fulfillment_status")
    # Старый журнал помечает цифровой товар без legacy sets как needs_review.
    # Любое иное состояние проверки или завершения требует ручной сверки.
    if not (
        (fulfillment == "needs_review" and sets is None)
        or (fulfillment == "awaiting_trade_url" and sets in (1, 5))
    ):
        return _отказ("fulfillment_requires_review")
    expected = нормализовать_playerok_событие({
        "deal_id": deal_id, "item_id": item_id, "sets": sets,
        "event_type": "ITEM_PAID", "status": "paid",
    })
    if (
        expected is None or event.заказ_id != deal_id or event.тип != expected.тип
        or event.идентификатор != expected.идентификатор
        or event.ключ_идемпотентности != expected.ключ_идемпотентности
    ):
        return _отказ("paid_event_mismatch")
    if type(количество) is not ПодтверждённоеКоличествоPlayerok:
        return _отказ("sales_quantity_unconfirmed")
    if количество.заказ_id != deal_id or количество.лот_id != item_id:
        return _отказ("sales_identity_mismatch")
    if type(количество.продаж) is not int or not 1 <= количество.продаж <= 10_000:
        return _отказ("sales_quantity_invalid")
    return РезультатПроверкиЦифровогоPlayerok(
        ПодтверждённаяПокупка("Playerok", deal_id, item_id, количество.продаж, True)
    )
