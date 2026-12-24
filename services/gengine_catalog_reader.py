"""Безсетевой разбор снимков каталога ключей G-Engine.

Источник структуры — https://api.g-engine.net/v2.1/openapi.json
(OpenAPI 2.24.18, KeysStorefrontProductResponse и вложенные схемы).
Использование API требует согласованных условий и разрешённого IP. Валюта
цены в схеме не указана и должна быть подтверждена вызывающим кодом.
Модуль не содержит транспорта, ключей, закупок или активации.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
import unicodedata

from decimal_limits import is_within_monetary_range
from supplier_model import ТоварПоставщика

_MAX_PRODUCTS = 10_000
_MAX_OFFERS = 100_000


def _text(value, label, limit):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value)):
        raise ValueError(f"Некорректное поле {label}")
    return value.strip()


def _id(value):
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise ValueError("Некорректный идентификатор G-Engine")
    return value


def _decimal(value, *, money=False):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 80 or not re.fullmatch(r"-?\d+(?:\.\d+)?", value, re.ASCII):
        raise ValueError("Некорректное десятичное значение G-Engine")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError("Некорректное десятичное значение G-Engine") from None
    if not number.is_finite() or (money and (number < 0 or not is_within_monetary_range(number))):
        raise ValueError("Цена G-Engine вне поддерживаемого диапазона")
    return number


def _optional_count(value):
    if value is not None and (type(value) is not int or not 0 <= value <= 2**63 - 1):
        raise ValueError("Некорректный остаток или срок G-Engine")
    return value


def _currency(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{3}", value, re.ASCII):
        raise ValueError("Требуется явно подтверждённая трёхбуквенная валюта цены")
    return value


@dataclass(frozen=True)
class ПредложениеКлючаGEngine:
    товар_id: int
    название: str
    номинал_id: int
    номинал: Decimal
    единица: str
    требуется_активация: bool
    предложение_id: int
    цена: Decimal | None
    валюта: str
    остаток: int | None
    срок_секунд: int | None
    стабильность: Decimal | None

    def как_товар_поставщика(self) -> ТоварПоставщика:
        """Проекция предложения с ценой без требования активации.

        Неизвестный остаток остаётся неизвестным. Активация требует отдельного
        процесса, который этот модуль не реализует.
        """
        if self.цена is None or self.требуется_активация:
            raise ValueError("Нет цены или требуется отдельная активация")
        return ТоварПоставщика(
            "G-Engine", f"{self.товар_id}:{self.номинал_id}:{self.предложение_id}",
            f"{self.название} · {self.номинал} {self.единица}", self.цена, self.валюта, self.остаток,
        )


def декодировать_страницу_gengine(payload, *, валюта: str) -> tuple[ПредложениеКлючаGEngine, ...]:
    """Разобрать одну страницу GET /keys/storefront без сетевых обращений.

    Функция сохраняет неизвестные цену и остаток как None. Полноту всего
    каталога необходимо проверять при объединении страниц.
    """
    currency = _currency(валюта)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("Некорректная страница каталога G-Engine")
    total = payload.get("total")
    offset, limit = payload.get("offset"), payload.get("limit")
    if (type(total) is not int or not 0 <= total <= _MAX_PRODUCTS
            or (offset is not None and (type(offset) is not int or not 0 <= offset <= total))
            or (limit is not None and (type(limit) is not int or not 1 <= limit <= 100))
            or len(payload["items"]) > 100 or len(payload["items"]) > total
            or (limit is not None and len(payload["items"]) > limit)
            or (offset is not None and offset + len(payload["items"]) > total)):
        raise ValueError("Некорректная пагинация G-Engine")
    offers, products, denominations, listings = [], set(), set(), set()
    for product in payload["items"]:
        if not isinstance(product, dict) or not isinstance(product.get("denominations"), list):
            raise ValueError("Некорректный товар G-Engine")
        product_id = _id(product.get("id"))
        name = _text(product.get("name"), "name", 256)
        if product_id in products:
            raise ValueError("Повтор товара G-Engine")
        products.add(product_id)
        for denomination in product["denominations"]:
            if len(denominations) >= _MAX_OFFERS:
                raise ValueError("Превышен лимит номиналов G-Engine")
            if not isinstance(denomination, dict) or not isinstance(denomination.get("listings"), list):
                raise ValueError("Некорректный номинал G-Engine")
            denom_id = _id(denomination.get("id"))
            amount = _decimal(denomination.get("amount"))
            unit = _text(denomination.get("unit"), "unit", 64)
            activation = denomination.get("activation_required", False)
            if denom_id in denominations or amount is None or amount <= 0 or type(activation) is not bool:
                raise ValueError("Повтор или некорректный номинал G-Engine")
            denominations.add(denom_id)
            for listing in denomination["listings"]:
                if not isinstance(listing, dict):
                    raise ValueError("Некорректное предложение G-Engine")
                listing_id = _id(listing.get("id"))
                if listing_id in listings or len(offers) >= _MAX_OFFERS:
                    raise ValueError("Повтор или превышен лимит предложений G-Engine")
                listings.add(listing_id)
                offers.append(ПредложениеКлючаGEngine(
                    product_id, name, denom_id, amount, unit, activation, listing_id,
                    _decimal(listing.get("price"), money=True), currency,
                    _optional_count(listing.get("stock")), _optional_count(listing.get("delivery_seconds")),
                    _decimal(listing.get("stability")),
                ))
    return tuple(offers)


def декодировать_каталог_gengine(страницы, *, валюта: str) -> tuple[ПредложениеКлючаGEngine, ...]:
    """Проверить полноту страниц одного снимка до передачи предложений в SDK.

    При изменении total, пропуске, повторе или отсутствии offset для нескольких
    страниц снимок отклоняется. Сетевых вызовов здесь нет.
    """
    _currency(валюта)
    total = None
    position = 0
    products, denominations, listings = set(), set(), set()
    result = []
    for index, page in enumerate(страницы):
        if index >= _MAX_PRODUCTS or not isinstance(page, dict):
            raise ValueError("Некорректный снимок каталога G-Engine")
        offers = декодировать_страницу_gengine(page, валюта=валюта)
        current_total = page["total"]
        offset = page.get("offset")
        items = page["items"]
        if total is None:
            total = current_total
        if current_total != total or (offset is None and (index != 0 or len(items) != total)):
            raise ValueError("Изменился размер каталога или отсутствует смещение")
        if offset is not None and offset != position:
            raise ValueError("Нарушена последовательность страниц G-Engine")
        if not items and (position != total or index != 0):
            raise ValueError("Пустая страница неполного каталога")
        for product in items:
            identity = product["id"]
            if identity in products:
                raise ValueError("Повтор товара на разных страницах G-Engine")
            products.add(identity)
        for product in items:
            for denomination in product["denominations"]:
                identity = denomination["id"]
                if identity in denominations or len(denominations) >= _MAX_OFFERS:
                    raise ValueError("Повтор или превышен лимит номиналов G-Engine")
                denominations.add(identity)
        for offer in offers:
            if offer.предложение_id in listings:
                raise ValueError("Повтор предложения G-Engine")
            listings.add(offer.предложение_id)
        result.extend(offers)
        position += len(items)
        if position > total or len(result) > _MAX_OFFERS:
            raise ValueError("Превышен размер каталога G-Engine")
    if total is None or position != total:
        raise ValueError("Каталог G-Engine получен не полностью")
    return tuple(result)
