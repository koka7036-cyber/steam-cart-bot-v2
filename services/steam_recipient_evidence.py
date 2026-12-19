"""Проверка независимой аттестации получателя для конкретного заказа FunPay."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import time

from funpay_risk import получатель_подтверждён_для_предпросмотра
from services.marketplace_order_adapter import проецировать_funpay_заказ
from services.steam_offer_service import normalize_steam_account_id, STEAM_ID64_BASE
from services.trading_core import Заказ, СостояниеЗаказа


@dataclass(frozen=True, slots=True)
class ПодтверждённыйПолучательSteam:
    """Снимок ручной аттестации. Не является разрешением на выдачу."""

    площадка: str
    заказ_id: str
    steamid64: str = field(repr=False)
    оператор_id: int = field(repr=False)
    подтверждено_в: int


def подтвердить_получателя_funpay(
    заказ: Заказ,
    запись: Mapping,
    partner_id: object,
    *,
    сейчас: int | None = None,
) -> ПодтверждённыйПолучательSteam:
    """Сверить текущую запись FunPay, заказ и отдельно полученный partner ID.

    Источник доверия — существующий локальный журнал с аттестацией оператора.
    Вызывающая сторона обязана перечитать журнал перед критической операцией.
    """
    if not isinstance(заказ, Заказ) or заказ.площадка != "FunPay" or not isinstance(запись, Mapping):
        raise ValueError("Для подтверждения нужен заказ FunPay и его запись")
    if заказ.состояние not in {
        СостояниеЗаказа.ОПЛАЧЕН,
        СостояниеЗаказа.В_ОБРАБОТКЕ,
        СостояниеЗаказа.РЕЗЕРВ_СОЗДАН,
        СостояниеЗаказа.ВЫДАЁТСЯ,
    }:
        raise ValueError("Состояние заказа не допускает подтверждение получателя")
    if (запись.get("key") != f"fp-order-{заказ.идентификатор}"
            or запись.get("funpay_refunded") or запись.get("steam_trade_offer_id")):
        raise ValueError("Запись FunPay не соответствует активному заказу")
    projected = проецировать_funpay_заказ(запись, товар_id=заказ.товар_id)
    if projected.заказ != заказ:
        raise ValueError("Запись FunPay не соответствует активному заказу")
    if not получатель_подтверждён_для_предпросмотра(dict(запись), partner_id):
        raise ValueError("Независимая аттестация получателя не подтверждена")
    evidence = запись["expected_recipient_verification"]
    now = int(time.time()) if сейчас is None else сейчас
    if isinstance(now, bool) or not isinstance(now, int) or evidence["verified_at"] > now:
        raise ValueError("Время аттестации получателя задано некорректно")
    account_id = normalize_steam_account_id(evidence["expected_partner_id"])
    return ПодтверждённыйПолучательSteam(
        заказ.площадка, заказ.идентификатор, str(STEAM_ID64_BASE + int(account_id)),
        evidence["verified_by"], evidence["verified_at"],
    )
