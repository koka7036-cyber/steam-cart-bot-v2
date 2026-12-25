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
    if покупка.оплата_подтверждена is not True:
        raise ValueError("Оплата не подтверждена")
    return _проецировать_цифровую_позицию(
        покупка.площадка, покупка.заказ_id, покупка.лот_id, покупка.продаж,
        СостояниеЗаказа.ОПЛАЧЕН, товары,
    )


def проецировать_возврат_funpay(возврат, товары: Iterable[Product]) -> Заказ:
    """Сверить полный подтверждённый возврат с каталогом без изменения склада."""
    from services.funpay_verified_refund import ПодтверждённыйВозвратFunPay

    if type(возврат) is not ПодтверждённыйВозвратFunPay:
        raise ValueError("Требуется подтверждённый возврат FunPay")
    return _проецировать_цифровую_позицию(
        "FunPay", возврат.заказ_id, возврат.лот_id, возврат.продаж,
        СостояниеЗаказа.ВОЗВРАТ, товары,
    )


def _проецировать_цифровую_позицию(
    площадка: str, заказ_id: str, лот_id: str, продаж: int,
    состояние: СостояниеЗаказа, товары: Iterable[Product],
) -> Заказ:
    if площадка not in ("FunPay", "Playerok"):
        raise ValueError("Площадка не поддерживается")
    if not isinstance(заказ_id, str) or not _ЗАКАЗ.fullmatch(заказ_id):
        raise ValueError("Некорректный номер заказа")
    if площадка == "FunPay" and (
        not заказ_id.isascii() or not заказ_id.isalnum()
        or not 4 <= len(заказ_id) <= 24
        or заказ_id != заказ_id.upper()
    ):
        raise ValueError("Некорректный номер заказа FunPay")
    pattern = _ЛОТ_FUNPAY if площадка == "FunPay" else _ЛОТ_PLAYEROK
    if not isinstance(лот_id, str) or not pattern.fullmatch(лот_id):
        raise ValueError("Некорректный идентификатор лота")
    if type(продаж) is not int or not 1 <= продаж <= _МАКС_ПРОДАЖ:
        raise ValueError("Некорректное число продаж")
    try:
        catalog = tuple(islice(товары, 100_001))
    except TypeError:
        raise ValueError("Некорректный каталог") from None
    if len(catalog) > 100_000 or any(not isinstance(item, Product) for item in catalog):
        raise ValueError("Некорректный каталог")
    id_field, units_field = (
        ("funpay_lot_id", "funpay_units_per_item")
        if площадка == "FunPay"
        else ("playerok_item_id", "playerok_units_per_item")
    )
    matches = [item for item in catalog if getattr(item, id_field) == лот_id]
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
    quantity = продаж * units
    if quantity > _МАКС_ЕДИНИЦ:
        raise ValueError("Количество единиц превышает допустимый предел")
    return Заказ(
        площадка=площадка,
        идентификатор=заказ_id,
        товар_id=product.product_id,
        количество=quantity,
        состояние=состояние,
        ключ_идемпотентности=f"{площадка}:{заказ_id}",
    )
