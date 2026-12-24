"""Чистая проекция подтверждённой цифровой покупки в модель ядра."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import islice
import re

from product_model import Product
from services.delivery_plan import СпособВыдачи
from services.trading_core import Заказ, СостояниеЗаказа


@dataclass(frozen=True)
class ПодтверждённаяПокупка:
    """Данные, связь и оплату которых независимо проверил доверенный адаптер.

    Сам объект подтверждения не проверяет площадку и не разрешает выдачу.
    """

    площадка: str
    заказ_id: str
    лот_id: str
    продаж: int
    оплата_подтверждена: bool


_ЗАКАЗ = re.compile(r"[A-Za-z0-9._-]{1,128}\Z", re.ASCII)
_ЛОТ_FUNPAY = re.compile(r"[1-9][0-9]{0,31}\Z", re.ASCII)
_ЛОТ_PLAYEROK = re.compile(r"[A-Za-z0-9._-]{1,128}\Z", re.ASCII)
_СПОСОБЫ = frozenset(СпособВыдачи) - {СпособВыдачи.STEAM_TRADE}
_МАКС_ПРОДАЖ = 10_000
_МАКС_ЕДИНИЦ = 1_000_000


def проецировать_цифровую_покупку(
    покупка: ПодтверждённаяПокупка,
    товары: Iterable[Product],
) -> Заказ:
    """Сверить точную привязку и количество. Хранилище и выдача не вызываются."""
    if type(покупка) is not ПодтверждённаяПокупка:
        raise ValueError("Требуется подтверждённая покупка")
    if покупка.площадка not in ("FunPay", "Playerok"):
        raise ValueError("Площадка не поддерживается")
    if not isinstance(покупка.заказ_id, str) or not _ЗАКАЗ.fullmatch(покупка.заказ_id):
        raise ValueError("Некорректный номер заказа")
    if покупка.площадка == "FunPay" and (
        not покупка.заказ_id.isascii() or not покупка.заказ_id.isalnum()
        or not 4 <= len(покупка.заказ_id) <= 24
        or покупка.заказ_id != покупка.заказ_id.upper()
    ):
        raise ValueError("Некорректный номер заказа FunPay")
    pattern = _ЛОТ_FUNPAY if покупка.площадка == "FunPay" else _ЛОТ_PLAYEROK
    if not isinstance(покупка.лот_id, str) or not pattern.fullmatch(покупка.лот_id):
        raise ValueError("Некорректный идентификатор лота")
    if покупка.оплата_подтверждена is not True:
        raise ValueError("Оплата не подтверждена")
    if type(покупка.продаж) is not int or not 1 <= покупка.продаж <= _МАКС_ПРОДАЖ:
        raise ValueError("Некорректное число продаж")
    try:
        catalog = tuple(islice(товары, 100_001))
    except TypeError:
        raise ValueError("Некорректный каталог") from None
    if len(catalog) > 100_000 or any(not isinstance(item, Product) for item in catalog):
        raise ValueError("Некорректный каталог")
    id_field, units_field = (
        ("funpay_lot_id", "funpay_units_per_item")
        if покупка.площадка == "FunPay"
        else ("playerok_item_id", "playerok_units_per_item")
    )
    matches = [item for item in catalog if getattr(item, id_field) == покупка.лот_id]
    if len(matches) != 1:
        raise ValueError("Привязка лота отсутствует или неоднозначна")
    product = matches[0]
    if sum(item.product_id == product.product_id for item in catalog) != 1:
        raise ValueError("Идентификатор товара неоднозначен")
    if (len(product.product_id) > 128 or "://" in product.product_id or any(
        ord(c) < 32 or 0x7F <= ord(c) <= 0x9F or 0xD800 <= ord(c) <= 0xDFFF or c in "\u2028\u2029"
        for c in product.product_id
    )):
        raise ValueError("Идентификатор товара некорректен")
    if product.catalog_active is not True:
        raise ValueError("Активность товара не подтверждена")
    if product.delivery_method not in _СПОСОБЫ:
        raise ValueError("Способ выдачи не поддерживается для цифровой привязки")
    units = getattr(product, units_field, None)
    if type(units) is not int or not 1 <= units <= 100_000:
        raise ValueError("Универсальная количественная привязка отсутствует")
    quantity = покупка.продаж * units
    if quantity > _МАКС_ЕДИНИЦ:
        raise ValueError("Количество единиц превышает допустимый предел")
    return Заказ(
        площадка=покупка.площадка,
        идентификатор=покупка.заказ_id,
        товар_id=product.product_id,
        количество=quantity,
        состояние=СостояниеЗаказа.ОПЛАЧЕН,
        ключ_идемпотентности=f"{покупка.площадка}:{покупка.заказ_id}",
    )
