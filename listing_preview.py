"""Массовый локальный предпросмотр лотов. Сетевых вызовов и записи нет."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
import json
import re
from string import Formatter
import unicodedata

from product_model import Product
from services.sqlite_trading_read_model import ОстаткиТовараЯдра

_PLATFORMS = {"FunPay", "Playerok"}
_FIELDS = {"name", "category", "delivery", "price", "currency", "units"}
_KEYS = {"product_id", "platform", "category", "source_category", "units_per_lot", "lots", "language", "title", "description"}


def listing_price(value):
    """Цена локального черновика в валюте товара."""
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,8})?", value, re.ASCII):
        raise ValueError("Некорректная цена черновика")
    return Decimal(value)


def _text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(
        ord(c) < 32 and c not in "\n\t" or 127 <= ord(c) <= 159 for c in value
    ):
        raise ValueError("Некорректный текст черновика")
    return value.strip()


def validate_listing_template(template):
    template = _text(template, 2000)
    for _, field, spec, conversion in Formatter().parse(template):
        if field is not None and (field not in _FIELDS or spec or conversion):
            raise ValueError("Недопустимое поле шаблона")
    return template


def _render(template, product, units, limit):
    template = validate_listing_template(template)
    values = {"name": product.name, "category": product.category, "delivery": product.delivery_method,
              "price": format(product.sale_price, "f"), "currency": product.currency, "units": str(units)}
    return _text(template.format_map(values), limit)


def _normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def build_listing_preview(products, inventory, requests):
    """Проверить пакет по локальным привязкам и свободным единицам ядра.

    Количество единиц на лот указывает оператор. Данные площадок не запрашиваются.
    """
    if (not isinstance(products, (tuple, list)) or not isinstance(inventory, (tuple, list))
            or any(not isinstance(p, Product) for p in products)
            or any(not isinstance(s, ОстаткиТовараЯдра) for s in inventory)
            or not isinstance(requests, list) or not 1 <= len(requests) <= 100):
        raise ValueError("Некорректный каталог, склад или пакет")
    by_id = {p.product_id: p for p in products}
    stocks = {s.товар_id: s.доступно for s in inventory}
    if len(by_id) != len(products) or len(stocks) != len(inventory):
        raise ValueError("Повторные идентификаторы каталога или склада")
    bindings = Counter((platform, identity) for p in products for platform, identity in (
        ("FunPay", p.funpay_lot_id), ("Playerok", p.playerok_item_id)) if identity)
    bound_names = defaultdict(set)
    for product in products:
        for platform, identity in (("FunPay", product.funpay_lot_id), ("Playerok", product.playerok_item_id)):
            if identity:
                bound_names[(platform, _normalized(product.name))].add(product.product_id)
    result, allocations = [], defaultdict(int)
    for request in requests:
        if not isinstance(request, dict) or not _KEYS <= set(request) or set(request) - _KEYS - {"price", "translations"}:
            raise ValueError("Некорректные поля черновика")
        override = listing_price(request["price"]) if "price" in request else None
        pid = _text(request["product_id"], 256)
        platform = request["platform"]
        category = _text(request["category"], 256)
        source_category = _text(request["source_category"], 256)
        if not isinstance(platform, str) or platform not in _PLATFORMS or request["language"] not in ("ru", "en"):
            raise ValueError("Площадка или язык не поддерживается")
        units, lots = request["units_per_lot"], request["lots"]
        if any(type(n) is not int or not 1 <= n <= 100000 for n in (units, lots)):
            raise ValueError("Количество должно быть положительным целым")
        translations = request.get("translations")
        if "translations" in request:
            if (not isinstance(translations, dict) or set(translations) != {"ru", "en"}
                    or any(not isinstance(fields, dict) or set(fields) != {"title", "description"}
                           for fields in translations.values())
                    or any(translations[request["language"]][field] != request[field]
                           for field in ("title", "description"))):
                raise ValueError("Некорректные двуязычные шаблоны")
            for fields in translations.values():
                for template in fields.values():
                    validate_listing_template(template)
        product = by_id.get(pid)
        row = {"product_id": pid, "platform": platform, "category": category,
               "language": request["language"], "lots": lots, "units_per_lot": units,
               "action": None, "title": None, "description": None, "price": None,
               "currency": None, "binding": None, "issues": []}
        result.append(row)
        if product is None:
            row["issues"].append("Товар отсутствует в локальном каталоге.")
            continue
        if override is not None:
            product = replace(product, sale_price=override)
        binding = product.funpay_lot_id if platform == "FunPay" else product.playerok_item_id
        row.update(binding=binding, action="обновление" if binding else "создание",
                   title=_render(request["title"], product, units, 256),
                   description=_render(request["description"], product, units, 2000),
                   price=format(product.sale_price, "f"), currency=product.currency)
        if translations is not None:
            row["translations"] = {
                language: {"title": _render(fields["title"], product, units, 256),
                           "description": _render(fields["description"], product, units, 2000)}
                for language, fields in translations.items()
            }
        if binding and bindings[(platform, binding)] != 1:
            row["issues"].append("Привязка лота повторяется в каталоге.")
        if product.category != source_category:
            row["issues"].append("Категория товара не совпадает с заданным сопоставлением.")
        if product.sale_price <= 0:
            row["issues"].append("Цена продажи должна быть положительной.")
        elif product.sale_price < product.purchase_price:
            row["issues"].append("Цена продажи ниже локальной себестоимости.")
        if pid not in stocks:
            row["issues"].append("Свободный остаток ядра не подтверждён.")
        allocations[pid] += units * lots
    keys = Counter((r["platform"], r["product_id"]) for r in result)
    titles = Counter((r["platform"], _normalized(r["title"])) for r in result if r["title"])
    for row in result:
        if keys[(row["platform"], row["product_id"])] > 1:
            row["issues"].append("Товар повторяется на одной площадке в пакете.")
        if row["title"] and titles[(row["platform"], _normalized(row["title"]))] > 1:
            row["issues"].append("Название лота повторяется в пакете.")
        pid = row["product_id"]
        if row["title"] and bound_names[(row["platform"], _normalized(row["title"]))] - {pid}:
            row["issues"].append("Название совпадает с другим локально привязанным товаром.")
        if pid in stocks and allocations[pid] > stocks[pid]:
            row["issues"].append("Суммарная потребность пакета превышает свободный остаток.")
        row["ready"] = not row["issues"]
    encoded = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {"revision": sha256(encoded).hexdigest(), "rows": result, "dry_run": True,
            "notice": "Категории и привязки заданы локально. Комиссии, состояние и дубликаты на площадках требуют отдельной проверки."}
