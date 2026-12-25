"""Подтверждение полного возврата FunPay без изменения заказа или склада."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from services.funpay_verified_digital import (
    СвязьЗаказаСЛотомFunPay, _НОМЕР, _ПРИЧИНЫ, _проверить_связь_заказа_funpay,
)


@dataclass(frozen=True)
class ПодтверждённыйВозвратFunPay:
    заказ_id: str
    лот_id: str
    продаж: int


@dataclass(frozen=True)
class РезультатПроверкиВозвратаFunPay:
    возврат: ПодтверждённыйВозвратFunPay | None
    причина: str | None

    def __post_init__(self):
        if (self.возврат is None) == (self.причина is None):
            raise ValueError("Нужен подтверждённый возврат или причина отказа")
        if self.возврат is not None and type(self.возврат) is not ПодтверждённыйВозвратFunPay:
            raise ValueError("Некорректное подтверждение возврата")
        if self.причина is not None and self.причина not in _ПРИЧИНЫ and self.причина != "refund_unconfirmed":
            raise ValueError("Неизвестная причина отказа")

    @property
    def описание(self) -> str:
        if self.причина == "refund_unconfirmed":
            return "Полный возврат заказа не подтверждён FunPay."
        return _ПРИЧИНЫ[self.причина] if self.причина else "Полный возврат и связь с лотом подтверждены."


def _подтвердить_возврат_funpay(номер, продавец_id, количество, источник_связи):
    связь, причина = _проверить_связь_заказа_funpay(номер, продавец_id, количество, источник_связи)
    if связь is None:
        return РезультатПроверкиВозвратаFunPay(None, причина)
    return РезультатПроверкиВозвратаFunPay(
        ПодтверждённыйВозвратFunPay(номер, связь.лот_id, количество), None,
    )


def проверить_возврат_funpay(
    номер: str,
    заказ: object,
    *,
    продавец_id: int,
    тип_полного_заказа: type,
    возвращённый_статус: Enum,
    источник_связи: Callable[[str, int], СвязьЗаказаСЛотомFunPay | None] | None = None,
) -> РезультатПроверкиВозвратаFunPay:
    """Проверить полный заказ SDK и независимую связь. Частичный возврат требует оператора."""
    def отказ(причина):
        return РезультатПроверкиВозвратаFunPay(None, причина)

    if not isinstance(номер, str) or not _НОМЕР.fullmatch(номер):
        return отказ("order_id_invalid")
    if (not isinstance(тип_полного_заказа, type)
            or not isinstance(возвращённый_статус, Enum)
            or возвращённый_статус.name != "REFUNDED"):
        return отказ("sdk_contract_invalid")
    if type(заказ) is not тип_полного_заказа:
        return отказ("order_invalid")
    if getattr(заказ, "id", None) != номер:
        return отказ("order_mismatch")
    if (type(продавец_id) is not int or продавец_id <= 0
            or type(getattr(заказ, "seller_id", None)) is not int
            or заказ.seller_id != продавец_id):
        return отказ("seller_mismatch")
    if getattr(заказ, "status", None) is not возвращённый_статус:
        return отказ("refund_unconfirmed")
    return _подтвердить_возврат_funpay(номер, продавец_id, getattr(заказ, "amount", None), источник_связи)
