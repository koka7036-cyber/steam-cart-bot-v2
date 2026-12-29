"""Локальные настройки пробного сравнения. Рабочий файл кандидатов не изменяется."""
from __future__ import annotations

from hashlib import sha256
from decimal import Decimal
import json
import re
import sqlite3
import threading

from services.listing_storage import listing_storage_path
from supplier_preview import supplier_comparison_report

FIELDS = frozenset({
    "catalog_source", "external_id", "sale_price", "sale_currency", "sale_fee_rate",
    "supplier_fee_rate", "lead_hours", "success", "returns", "risk", "exchange_rate_to_sale", "product_id",
})
REQUIRED = FIELDS - {"sale_fee_rate", "supplier_fee_rate", "exchange_rate_to_sale", "product_id"}


class MappingConflict(ValueError):
    """Настройки уже изменены другим запросом."""


def _encode(entries):
    return json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _revision(entries):
    return sha256(_encode(entries).encode("utf-8")).hexdigest()


def validate_mappings(entries, sources):
    if not isinstance(entries, list) or len(entries) > 100:
        raise ValueError("Некорректный список сопоставлений")
    result, identities = [], set()
    common = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - FIELDS or not REQUIRED <= set(entry):
            raise ValueError("Заполните обязательные поля сопоставления")
        row = {}
        for key, value in entry.items():
            if (not isinstance(value, str) or not value.strip() or len(value) > 128
                    or any(ord(char) < 32 for char in value)):
                raise ValueError("Некорректное поле сопоставления")
            row[key] = value.strip()
        if row["catalog_source"] not in sources or not re.fullmatch(r"[A-Z]{3}", row["sale_currency"]):
            raise ValueError("Проверьте источник и валюту")
        if "product_id" in row and (len(row["product_id"]) > 100 or not re.fullmatch(r"[\w.-]+", row["product_id"])):
            raise ValueError("Некорректный ID сравниваемого товара")
        for field in FIELDS - {"catalog_source", "external_id", "sale_currency", "product_id"}:
            if field in row and not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,8})?", row[field]):
                raise ValueError("Введите неотрицательные числа десятичной записью")
        identity = (row["catalog_source"], row["external_id"])
        if identity in identities:
            raise ValueError("Повторное сопоставление")
        identities.add(identity)
        settings = (row["sale_price"], row["sale_currency"], row.get("sale_fee_rate", "0"))
        product = row.get("product_id", "")
        if product in common and settings != common[product]:
            raise ValueError("Цена и комиссия продажи должны совпадать для одного товара")
        common[product] = settings
        # Проверяем числовые поля общей моделью без запроса каталога.
        currency = row["sale_currency"]
        if "exchange_rate_to_sale" in row:
            currency = "XXX" if currency != "XXX" else "ZZZ"
        probe = dict(row, supplier=row["catalog_source"], price="1", currency=currency,
                     available=1, availability_confirmed=True)
        supplier_comparison_report([probe], 1)
        if Decimal(row["sale_price"]) <= 0:
            raise ValueError("Цена продажи должна быть положительной")
        result.append(row)
    if len({row["catalog_source"] for row in result}) > 10:
        raise ValueError("Допустимо не более 10 источников")
    return result


class SupplierMappingStore:
    def __init__(self, project=None, sources=lambda: (), initial=lambda: ()):
        self.project, self.sources, self.initial = project, sources, initial
        self.lock = threading.Lock()
        self.memory = None

    def _connect(self, write):
        if self.project is None:
            return None
        try:
            path = listing_storage_path(self.project, "supplier-mappings.sqlite3", create=write)
        except FileNotFoundError:
            if not write:
                return None
            raise
        if not write and not path.exists():
            return None
        return sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"), uri=True, timeout=5)

    def _read(self, connection):
        if self.project is None and self.memory is not None:
            return self.memory, True
        if connection is not None:
            tables = {r[0] for r in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if tables - {"mappings"}:
                raise ValueError("Неизвестная схема сопоставлений")
            row = connection.execute("SELECT document FROM mappings WHERE id=1").fetchone() if tables else None
            if row:
                if len(row[0].encode("utf-8")) > 1024 * 1024:
                    raise ValueError("Список сопоставлений слишком велик")
                entries = json.loads(row[0])
                if not isinstance(entries, list) or any(
                    not isinstance(item, dict) or set(item) - FIELDS for item in entries
                ):
                    raise ValueError("Некорректное хранилище сопоставлений")
                sources = {item["catalog_source"] for item in entries}
                return validate_mappings(entries, sources), True
        initial = [{key: str(value) for key, value in item.items()
                    if key in FIELDS and type(value) in (str, int, float) and str(value).strip()}
                   for item in self.initial() if isinstance(item, dict)
                   and item.get("catalog_source") and item.get("external_id")]
        return initial, False

    def status(self):
        with self.lock:
            connection = self._connect(False)
            try:
                entries, saved = self._read(connection)
                return {"entries": entries, "revision": _revision(entries),
                        "sources": list(self.sources()), "saved": saved}
            finally:
                if connection is not None:
                    connection.close()

    def effective(self, fallback):
        with self.lock:
            connection = self._connect(False)
            try:
                entries, saved = self._read(connection)
                return entries if saved else (fallback() if callable(fallback) else fallback)
            finally:
                if connection is not None:
                    connection.close()

    def save(self, entries, revision):
        validated = validate_mappings(entries, set(self.sources()))
        encoded = _encode(validated)
        if len(encoded.encode("utf-8")) > 1024 * 1024:
            raise ValueError("Список сопоставлений слишком велик")
        with self.lock:
            connection = self._connect(True)
            try:
                if connection is not None:
                    tables = {r[0] for r in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
                    if tables - {"mappings"}:
                        raise ValueError("Неизвестная схема сопоставлений")
                    connection.execute("CREATE TABLE IF NOT EXISTS mappings (id INTEGER PRIMARY KEY, document TEXT NOT NULL)")
                    connection.commit()
                    connection.execute("BEGIN IMMEDIATE")
                current, _ = self._read(connection)
                if revision != _revision(current):
                    raise MappingConflict("Сопоставления изменились. Обновите список")
                if connection is None:
                    self.memory = validated
                else:
                    connection.execute("INSERT OR REPLACE INTO mappings VALUES (1, ?)", (encoded,))
                    connection.commit()
                return {"entries": validated, "revision": _revision(validated),
                        "sources": list(self.sources()), "saved": True}
            except Exception:
                if connection is not None:
                    connection.rollback()
                raise
            finally:
                if connection is not None:
                    connection.close()
