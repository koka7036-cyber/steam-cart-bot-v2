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


def _external_id(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,9}", value, re.ASCII)
            or int(value) > 2**31 - 1):
        raise ValueError("Некорректный ID товара LittleFox")
    return value


def _catalog_index(catalog, source):
    source = _field(source, 128)
    if not isinstance(catalog, (list, tuple)) or len(catalog) > 10_000:
        raise ValueError("Некорректный каталог LittleFox")
    index = {}
    for item in catalog:
        if not isinstance(item, ТоварПоставщика) or item.поставщик != source:
            raise ValueError("Каталог содержит товары другого поставщика")
        if item.идентификатор_товара in index:
            raise StagingConflict("Каталог содержит повторные ID")
        index[item.идентификатор_товара] = item
    return index


def _prepare_item(item, mapping, quantity):
    if type(quantity) is not int or not 1 <= quantity <= 100:
        raise ValueError("Количество LittleFox должно быть от 1 до 100")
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
    revision = _revision({"prepared": result, "tiers": tiers, "quote": quote})
    return {**result, "quote": quote, "revision": revision}


def _check_products(staging, products):
    ids = {p["product_id"] for p in products}
    sources = {(p["source"], p["source_product_id"]) for p in products}
    if len(ids) != len(products) or len(sources) != len(products):
        raise ValueError("Повторный товар в пакете LittleFox")
    if any(p.product_id in ids or (p.source, p.source_product_id) in sources
           for p in staging.read_products()):
        raise StagingConflict("Товар уже есть в рабочем каталоге")
    staged = [r["product"] for r in staging.records()]
    if any(p["product_id"] in ids or (p["source"], p["source_product_id"]) in sources for p in staged):
        raise StagingConflict("Товар уже есть в подготовленном каталоге")
    if len(staged) + len(products) > 1000:
        raise ValueError("Достигнут лимит подготовленных товаров")


def prepare_littlefox_staging(staging, catalog, source, external_id, mapping, quantity=1):
    """Проверить выбранный товар и расчёт количества без сети и записи.

    Каталог передаёт вызывающая сторона после проверки адаптером LittleFox.
    Цена локального товара остаётся базовой ценой за единицу. Оптовый расчёт
    относится только к предпросмотру и не создаёт закупку или складской остаток.
    """
    external_id = _external_id(external_id)
    index = _catalog_index(catalog, source)
    if external_id not in index:
        raise StagingConflict("Товар LittleFox отсутствует в каталоге")
    result = _prepare_item(index[external_id], mapping, quantity)
    _check_products(staging, [result["product"]])
    return result


def validate_littlefox_batch(entries):
    """Проверить структуру до обращения к каталогу поставщика."""
    if not isinstance(entries, list) or not 1 <= len(entries) <= 50:
        raise ValueError("Выберите от 1 до 50 товаров LittleFox")
    if any(not isinstance(e, dict) or set(e) != {"external_id", "mapping", "quantity"} for e in entries):
        raise ValueError("Некорректная запись пакета LittleFox")
    if any(type(e["quantity"]) is not int or not 1 <= e["quantity"] <= 100 for e in entries):
        raise ValueError("Количество LittleFox должно быть от 1 до 100")
    if any(not isinstance(e["mapping"], dict) for e in entries):
        raise ValueError("Некорректное сопоставление")
    identities = [_external_id(e["external_id"]) for e in entries]
    if len(set(identities)) != len(identities):
        raise ValueError("Повторный ID LittleFox в пакете")
    return identities


def prepare_littlefox_batch(staging, catalog, source, entries):
    """Проверить пакет по одному снимку каталога с отдельной ценой каждого товара."""
    source = _field(source, 128)
    identities = validate_littlefox_batch(entries)
    index = _catalog_index(catalog, source)
    if any(identity not in index for identity in identities):
        raise StagingConflict("Часть товаров LittleFox отсутствует в каталоге")
    items = [_prepare_item(index[identity], entry["mapping"], entry["quantity"])
             for identity, entry in zip(identities, entries)]
    _check_products(staging, [item["product"] for item in items])
    plan = {"source": source, "items": items}
    return {**plan, "revision": _revision(plan)}


def save_littlefox_batch(staging, catalog, source, entries, revision, *, confirm):
    """Повторно проверить весь пакет и записать его одной транзакцией."""
    if confirm is not True:
        raise ValueError("Требуется подтверждение подготовки")
    result = prepare_littlefox_batch(staging, catalog, source, entries)
    if not isinstance(revision, str) or revision != result["revision"]:
        raise StagingConflict("Данные или расчёт пакета изменились. Повторите предпросмотр")
    items = result["items"]
    staging._persist([item["product"] for item in items],
                     {item["product"]["product_id"]: item["supplier_metadata"] for item in items})
    return result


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
