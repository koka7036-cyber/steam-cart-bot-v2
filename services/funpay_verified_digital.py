"""Проверка цифровой покупки FunPay по полному заказу SDK и независимой связи с лотом.

Источник связи должен быть подключён доверенным кодом приложения. Кандидаты
Cardinal по описанию, локальные записи и произвольные поля заказа ему не заменяют.
Модуль не обращается к сети и не выполняет торговых операций.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
import re

from services.digital_marketplace_binding import ПодтверждённаяПокупка


_НОМЕР = re.compile(r"[A-Z0-9]{4,24}\Z", re.ASCII)
_ЛОТ = re.compile(r"[1-9][0-9]{0,31}\Z", re.ASCII)

_ПРИЧИНЫ = {
    "order_id_invalid": "Некорректный номер заказа FunPay.",
    "sdk_contract_invalid": "Тип полного заказа или статус SDK не настроен.",
    "order_invalid": "Нет полного заказа FunPay из доверенного SDK.",
    "order_mismatch": "Номер полного заказа не совпадает с запрошенным.",
    "seller_mismatch": "Заказ не подтверждён для текущего продавца.",
    "payment_unconfirmed": "Полный заказ не имеет статуса оплаченного.",
    "quantity_invalid": "Количество продаж не подтверждено полным заказом.",
    "link_source_missing": "Доверенный источник связи заказа с лотом не подключён.",
    "link_unavailable": "Доверенный источник связи временно недоступен.",
    "link_missing": "Нет независимо подтверждённой связи заказа с лотом.",
    "link_invalid": "Подтверждение связи заказа с лотом некорректно.",
    "link_mismatch": "Связь с лотом относится к другому заказу или продавцу.",
    "quantity_mismatch": "Количество продаж не совпадает с подтверждением связи.",
}


@dataclass(frozen=True)
class СвязьЗаказаСЛотомFunPay:
    """Результат доверенного независимого источника, не кандидат Cardinal.

    Создающий объект адаптер обязан независимо установить точный ID лота
    конкретного заказа продавца и количество продаж. Конструктор сам этого
    не проверяет. При отсутствии доказательства источник возвращает None.
    """
    заказ_id: str
    продавец_id: int
    лот_id: str
    продаж: int


@dataclass(frozen=True)
class РезультатПроверкиFunPay:
    покупка: ПодтверждённаяПокупка | None
    причина: str | None

    def __post_init__(self):
        if (self.покупка is None) == (self.причина is None):
            raise ValueError("Нужна покупка или причина отказа")
        if self.причина is not None and self.причина not in _ПРИЧИНЫ:
            raise ValueError("Неизвестная причина отказа")

    @property
    def описание(self) -> str:
        return _ПРИЧИНЫ[self.причина] if self.причина else "Заказ и связь с лотом подтверждены."


def проверить_цифровой_заказ_funpay(
    номер: str,
    заказ: object,
    *,
    продавец_id: int,
    тип_полного_заказа: type,
    оплаченный_статус: Enum,
    источник_связи: Callable[[str, int], СвязьЗаказаСЛотомFunPay | None] | None = None,
) -> РезультатПроверкиFunPay:
    """Проверить полный Order из авторизованного account.get_order.

    Тип, статус PAID и ID продавца задаёт доверенная сборка интеграции из
    установленного SDK и авторизованного аккаунта. Источник связи обязан
    независимо подтверждать заказ, продавца, лот и количество. У SDK Order
    нет гарантированного поля ID лота. Без источника функция отказывает.
    Она не резервирует товар и не разрешает выдачу.
    """
    def отказ(причина):
        return РезультатПроверкиFunPay(None, причина)

    if not isinstance(номер, str) or not _НОМЕР.fullmatch(номер):
        return отказ("order_id_invalid")
    if (not isinstance(тип_полного_заказа, type)
            or not isinstance(оплаченный_статус, Enum)
            or оплаченный_статус.name != "PAID"):
        return отказ("sdk_contract_invalid")
    if type(заказ) is not тип_полного_заказа:
        return отказ("order_invalid")
    if getattr(заказ, "id", None) != номер:
        return отказ("order_mismatch")
    if (type(продавец_id) is not int or продавец_id <= 0
            or type(getattr(заказ, "seller_id", None)) is not int
            or заказ.seller_id != продавец_id):
        return отказ("seller_mismatch")
    if getattr(заказ, "status", None) is not оплаченный_статус:
        return отказ("payment_unconfirmed")
    количество = getattr(заказ, "amount", None)
    return _проверить_связь_funpay(номер, продавец_id, количество, источник_связи)


def _проверить_связь_funpay(номер, продавец_id, количество, источник_связи):
    связь, причина = _проверить_связь_заказа_funpay(номер, продавец_id, количество, источник_связи)
    if связь is None:
        return РезультатПроверкиFunPay(None, причина)
    return РезультатПроверкиFunPay(
        ПодтверждённаяПокупка("FunPay", номер, связь.лот_id, количество, True), None,
    )


def _проверить_связь_заказа_funpay(номер, продавец_id, количество, источник_связи):
    """Проверить независимую связь после проверки статуса доверенным адаптером."""
    def отказ(причина):
        return None, причина

    if not isinstance(номер, str) or not _НОМЕР.fullmatch(номер):
        return отказ("order_id_invalid")
    if type(продавец_id) is not int or продавец_id <= 0:
        return отказ("seller_mismatch")
    if type(количество) is not int or not 1 <= количество <= 10_000:
        return отказ("quantity_invalid")
    if источник_связи is None:
        return отказ("link_source_missing")
    if not callable(источник_связи):
        return отказ("link_invalid")
    try:
        связь = источник_связи(номер, продавец_id)
    except Exception:
        return отказ("link_unavailable")
    if связь is None:
        return отказ("link_missing")
    if (type(связь) is not СвязьЗаказаСЛотомFunPay
            or not isinstance(связь.лот_id, str) or not _ЛОТ.fullmatch(связь.лот_id)
            or not isinstance(связь.заказ_id, str) or not _НОМЕР.fullmatch(связь.заказ_id)
            or type(связь.продавец_id) is not int or связь.продавец_id <= 0
            or type(связь.продаж) is not int or not 1 <= связь.продаж <= 10_000):
        return отказ("link_invalid")
    if связь.заказ_id != номер or связь.продавец_id != продавец_id:
        return отказ("link_mismatch")
    if связь.продаж != количество:
        return отказ("quantity_mismatch")
    return связь, None
