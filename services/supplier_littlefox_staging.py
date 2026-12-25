"""Безсетевой предпросмотр подготовки товара LittleFox из нормализованного каталога."""
from __future__ import annotations

import re
from decimal import Decimal

from services.supplier_catalog_staging import (
    StagingConflict, _field, _revision, prepare_supplier_product,
)
from supplier_model import ТоварПоставщика


def _копейки(цена: Decimal) -> int:
    # Не округляем дробные копейки даже при ограниченной точности Decimal.
    numerator, denominator = цена.as_integer_ratio()
    amount, remainder = divmod(numerator * 100, denominator)
    if remainder or not 1 <= amount <= 100_000_000:
        raise ValueError("Цена LittleFox должна быть положительным целым числом копеек в допустимом диапазоне")
    return amount


def prepare_littlefox_staging(staging, catalog, source, external_id, mapping, quantity=1):
    """Проверить выбранный товар и расчёт количества без сети и записи.

    Каталог передаёт вызывающая сторона после проверки адаптером LittleFox.
    Цена локального товара остаётся базовой ценой за единицу. Оптовый расчёт
    относится только к предпросмотру и не создаёт закупку или складской остаток.
    """
    source = _field(source, 128)
    if (not isinstance(external_id, str)
            or not re.fullmatch(r"[1-9][0-9]{0,9}", external_id, re.ASCII)
            or int(external_id) > 2**31 - 1):
        raise ValueError("Некорректный ID товара LittleFox")
    if type(quantity) is not int or not 1 <= quantity <= 100:
        raise ValueError("Количество LittleFox должно быть от 1 до 100")
    if not isinstance(catalog, (list, tuple)) or len(catalog) > 10_000:
        raise ValueError("Некорректный каталог LittleFox")
    if any(not isinstance(item, ТоварПоставщика) or item.поставщик != source for item in catalog):
        raise ValueError("Каталог содержит товары другого поставщика")
    ids = [item.идентификатор_товара for item in catalog]
    if len(set(ids)) != len(ids):
        raise StagingConflict("Каталог содержит повторные ID")
    matches = [item for item in catalog if item.идентификатор_товара == external_id]
    if len(matches) != 1:
        raise StagingConflict("Товар LittleFox отсутствует в каталоге")
    item = matches[0]
    if item.валюта != "RUB":
        raise ValueError("Предпросмотр закупки LittleFox поддерживает только RUB")
    base_kopeks = _копейки(item.цена_единицы)
    tiers = []
    for tier in item.оптовые_цены:
        if tier.валюта != "RUB" or _копейки(tier.цена_единицы) != tier.цена_в_копейках:
            raise ValueError("Оптовая цена LittleFox не подтверждена в копейках")
        tiers.append({"minimum": tier.минимальное_количество, "kopeks": tier.цена_в_копейках})
    eligible = [tier for tier in tiers if tier["minimum"] <= quantity]
    unit_kopeks = eligible[-1]["kopeks"] if eligible else base_kopeks
    total = unit_kopeks * quantity
    if total > 100_000_000:
        raise ValueError("Итоговая сумма LittleFox превышает допустимый предел")
    availability = ("unknown" if item.доступно is None else
                    "available" if item.доступно >= quantity else "insufficient")
    quote = {"quantity": quantity, "unit_price_kopeks": unit_kopeks,
             "total_kopeks": total, "currency": "RUB", "availability": availability,
             "tier_minimum": eligible[-1]["minimum"] if eligible else None}
    result = prepare_supplier_product(item, mapping)
    product = result["product"]
    if any(p.product_id == product["product_id"] or
           (p.source, p.source_product_id) == (product["source"], product["source_product_id"])
           for p in staging.read_products()):
        raise StagingConflict("Товар уже есть в рабочем каталоге")
    staging._check_staged(product)
    revision = _revision({"prepared": result, "tiers": tiers, "quote": quote})
    return {**result, "quote": quote, "revision": revision}


def save_littlefox_staging(staging, catalog, source, external_id, mapping, quantity, revision, *, confirm):
    """Сохранить только в подготовленный каталог после повторной проверки."""
    if confirm is not True:
        raise ValueError("Требуется подтверждение подготовки")
    result = prepare_littlefox_staging(staging, catalog, source, external_id, mapping, quantity)
    if not isinstance(revision, str) or revision != result["revision"]:
        raise StagingConflict("Данные или расчёт изменились. Повторите предпросмотр")
    product = result["product"]
    staging._persist([product], {product["product_id"]: result["supplier_metadata"]})
    return result
