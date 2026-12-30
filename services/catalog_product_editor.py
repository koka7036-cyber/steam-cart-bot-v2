"""Создание черновиков и ограниченное редактирование локального каталога."""
from __future__ import annotations

import os
import re
import unicodedata
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal

from product_catalog import catalog_record
from product_model import BuyerDetails, Product
from runtime.process_guards import acquire_store_data_lock
from services.delivery_plan import СпособВыдачи
from services.digital_binding_editor import (
    BindingBusy, BindingConflict, BindingInputError, BindingStorageError,
    DemoDigitalBindingEditor, DigitalBindingEditor, _hash, _identity, _plain_directory,
    _plain_path, _revision, _validate_catalog,
)

_MISSING_REVISION = _hash(b"steam-cart-catalog:missing:v1")
_DRAFT_FIELDS = frozenset(("purchase_price", "sale_price", "currency", "delivery_method", "risk_level"))
_CREATE_FIELDS = frozenset(("product_id", "name", "category", "purchase_price", "sale_price",
                            "currency", "delivery_method", "risk_level"))


def _text(value, label, limit):
    if (not isinstance(value, str) or not 1 <= len(value) <= limit
            or value != value.strip()
            or any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in value)):
        raise BindingInputError(f"Поле «{label}» должно содержать от 1 до {limit} символов без управляющих знаков.")
    return value


def _price(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,8})?", value, re.ASCII):
        raise BindingInputError("Цена должна быть неотрицательным десятичным числом без экспоненты.")
    return Decimal(value)


def _draft(fields):
    if not isinstance(fields, dict) or set(fields) not in (_CREATE_FIELDS, _CREATE_FIELDS | {"description"}):
        raise BindingInputError("Укажите все поля нового товара.")
    product_id = fields["product_id"]
    _identity("FunPay", product_id)
    name = _text(fields["name"], "Название", 160)
    category = _text(fields["category"], "Категория", 80)
    try:
        details = BuyerDetails(description_ru=fields.get("description"))
    except ValueError:
        raise BindingInputError("Описание должно содержать до 2000 символов без управляющих знаков.") from None
    return Product(product_id=product_id, name=name, category=category, source="local",
                   source_product_id=product_id, quantity=0, catalog_active=False, local_draft_editable=True,
                   buyer_details=details,
                   **_draft_details({key: fields[key] for key in _DRAFT_FIELDS}))


def _draft_details(fields):
    if not isinstance(fields, dict) or set(fields) != _DRAFT_FIELDS:
        raise BindingInputError("Укажите все параметры черновика.")
    currency = fields["currency"]
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency, re.ASCII):
        raise BindingInputError("Укажите трёхбуквенный код валюты заглавными латинскими буквами.")
    method = fields["delivery_method"]
    if not isinstance(method, str) or method not in {m.value for m in СпособВыдачи}:
        raise BindingInputError("Выберите допустимый способ выдачи.")
    risk = fields["risk_level"]
    if not isinstance(risk, str) or risk not in ("low", "medium", "high"):
        raise BindingInputError("Выберите допустимый уровень риска.")
    return dict(purchase_price=_price(fields["purchase_price"]), sale_price=_price(fields["sale_price"]),
                currency=currency, delivery_method=method, risk_level=risk)


def _editable_draft(product):
    return (product.local_draft_editable is True and product.catalog_active is False
            and ((product.source == "local" and product.source_product_id == product.product_id)
                 or product.source in ("LittleFox", "G-Engine")) and product.quantity == 0
            and all(getattr(product, field) is None for field in (
                "funpay_lot_id", "funpay_sets_per_item", "funpay_units_per_item",
                "playerok_item_id", "playerok_sets_per_item", "playerok_units_per_item")))


def _product(products, product_id):
    _identity("FunPay", product_id)
    product = next((p for p in products if p.product_id == product_id), None)
    if product is None:
        raise BindingInputError("Товар не найден в локальном каталоге.")
    return product


def _snapshot(product, revision):
    return {"версия": revision, "товар_id": product.product_id, "название": product.name,
            "категория": product.category, "активен": product.catalog_active,
            "способ": product.delivery_method, "валюта": product.currency,
            "закупка": str(product.purchase_price), "продажа": str(product.sale_price),
            "риск": product.risk_level, "черновик_редактируемый": _editable_draft(product)}


class _CatalogProducts:
    def status(self):
        with self._mutex:
            products, revision, _ = self._load()
            return {"версия": revision, "товары": [
                {"товар_id": p.product_id, "название": p.name, "категория": p.category,
                 "активен": p.catalog_active} for p in products]}

    def read(self, product_id):
        with self._mutex:
            products, revision, _ = self._load()
            return _snapshot(_product(products, product_id), revision)

    def create(self, fields, expected_revision):
        product = _draft(fields)
        return self._create_product(product, expected_revision)

    def create_supplier_draft(self, fields, source, source_product_id, expected_revision):
        """Создать неактивный черновик с сохранением идентификатора поставщика."""
        if source not in ("LittleFox", "G-Engine"):
            raise BindingInputError("Неизвестный поставщик.")
        _text(source_product_id, "ID товара поставщика", 256)
        product = replace(_draft(fields), source=source, source_product_id=source_product_id)
        return self._create_product(product, expected_revision)

    def _create_product(self, product, expected_revision):
        _revision(expected_revision)
        with self._mutex, self._guard():
            products, revision, source = self._load()
            if revision != expected_revision:
                raise BindingConflict("Каталог изменился. Загрузите его заново.")
            if any(p.product_id == product.product_id for p in products):
                raise BindingConflict("Товар с таким идентификатором уже существует.")
            if any((p.source, p.source_product_id) == (product.source, product.source_product_id) for p in products):
                raise BindingConflict("Товар поставщика уже присутствует в локальном каталоге.")
            updated = (*products, product)
            self._persist_product(updated, revision, source, product.product_id, creating=True)
            return self.read(product.product_id)

    def update(self, product_id, name, category, expected_revision):
        _identity("FunPay", product_id)
        name = _text(name, "Название", 160)
        category = _text(category, "Категория", 80)
        _revision(expected_revision)
        with self._mutex, self._guard():
            products, revision, source = self._load()
            if revision != expected_revision:
                raise BindingConflict("Каталог изменился. Загрузите его заново.")
            current = _product(products, product_id)
            if (current.name, current.category) != (name, category):
                updated = tuple(replace(p, name=name, category=category) if p is current else p
                                for p in products)
                self._persist_product(updated, revision, source, product_id, creating=False)
            return self.read(product_id)


    def update_draft(self, product_id, fields, expected_revision):
        _identity("FunPay", product_id)
        details = _draft_details(fields)
        _revision(expected_revision)
        with self._mutex, self._guard():
            products, revision, source = self._load()
            if revision != expected_revision:
                raise BindingConflict("Каталог изменился. Загрузите его заново.")
            current = _product(products, product_id)
            if not _editable_draft(current):
                raise BindingConflict("Параметры доступны только для неактивного локального черновика без связей.")
            updated = tuple(replace(p, **details) if p is current else p for p in products)
            if updated != products:
                self._persist_draft(updated, revision, source, product_id)
            return self.read(product_id)


class CatalogProductEditor(_CatalogProducts, DigitalBindingEditor):
    """Файловый редактор с общей блокировкой, историей и проверкой версии."""

    @contextmanager
    def _guard(self):
        try:
            _plain_directory(self.path.parent)
            try:
                self.path.lstat()
            except FileNotFoundError:
                pass
            else:
                _plain_path(self.path)
            handle = acquire_store_data_lock(self.path.parent)
        except OSError as exc:
            raise BindingStorageError("Не удалось безопасно открыть каталог.") from exc
        if handle is None:
            raise BindingBusy("Хранилище занято. Остановите торговый сервис перед изменением каталога.")
        try:
            yield
        finally:
            handle.close()

    def _load(self):
        try:
            _plain_directory(self.path.parent)
            try:
                self.path.lstat()
            except FileNotFoundError:
                return (), _MISSING_REVISION, None
        except OSError as exc:
            raise BindingStorageError("Каталог недоступен или повреждён.") from exc
        return super()._load()

    def _persist_product(self, products, revision, records, product_id, *, creating):
        if creating:
            target = _product(products, product_id)
            updated_records = [*(records or []), catalog_record(target)]
            self._persist_records(updated_records, revision, "Каталог", product_id,
                                  "создание черновика" + (" (каталог отсутствовал)" if records is None else ""),
                                  missing=records is None)
        else:
            self._persist_fields(products, revision, records, "Каталог", product_id,
                                 ("name", "category"), "изменение названия и категории")


    def _persist_draft(self, products, revision, records, product_id):
        self._persist_fields(products, revision, records, "Каталог", product_id,
                             _DRAFT_FIELDS, "изменение параметров черновика")


class DemoCatalogProductEditor(_CatalogProducts):
    """Изолированный редактор общего демонстрационного каталога."""

    def __init__(self, binding_editor: DemoDigitalBindingEditor):
        self._binding = binding_editor
        self._mutex = binding_editor._mutex

    def _guard(self):
        return self._binding._guard()

    def _load(self):
        return self._binding._load()

    def _persist_product(self, products, revision, source, product_id, *, creating):
        _validate_catalog(products)
        self._binding._products = products


    def _persist_draft(self, products, revision, source, product_id):
        _validate_catalog(products)
        self._binding._products = products
