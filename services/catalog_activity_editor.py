"""Проверяемое изменение локальной отметки активности товара."""
from dataclasses import replace

from services.digital_binding_editor import (
    BindingConflict, BindingInputError, DemoDigitalBindingEditor, DigitalBindingEditor,
    _identity, _revision,
)


def _product(products, product_id):
    # Общая проверка идентификатора с редактором цифровых привязок.
    _identity("FunPay", product_id)
    product = next((p for p in products if p.product_id == product_id), None)
    if product is None:
        raise BindingInputError("Товар не найден в локальном каталоге.")
    return product


def _snapshot(products, revision, product_id):
    product = _product(products, product_id)
    return {"версия": revision, "товар_id": product_id, "название": product.name,
            "активен": product.catalog_active}


class _Activity:
    def read(self, product_id):
        with self._mutex:
            products, revision, _ = self._load()
            return _snapshot(products, revision, product_id)

    def save(self, product_id, active, expected_revision):
        _identity("FunPay", product_id)
        _revision(expected_revision)
        if type(active) is not bool:
            raise BindingInputError("Выберите активное или неактивное состояние.")
        with self._mutex, self._guard():
            products, revision, source = self._load()
            if revision != expected_revision:
                raise BindingConflict("Каталог изменился. Загрузите товар заново.")
            current = _product(products, product_id)
            if current.catalog_active is not active:
                updated = tuple(replace(p, catalog_active=active,
                                        local_draft_editable=p.local_draft_editable if not active else False)
                                if p is current else p for p in products)
                self._persist_activity(updated, revision, source, product_id)
            return self.read(product_id)


class CatalogActivityEditor(_Activity, DigitalBindingEditor):
    """Использует блокировку, резервирование и журнал редактора привязок."""

    def _persist_activity(self, products, revision, records, product_id):
        self._persist_fields(products, revision, records, "Каталог", product_id,
                             ("catalog_active", "local_draft_editable"), "изменение активности")


class DemoCatalogActivityEditor(_Activity):
    """Работает с тем же каталогом в памяти, что и демонстрационные привязки."""

    def __init__(self, binding_editor: DemoDigitalBindingEditor):
        self._binding = binding_editor
        self._mutex = binding_editor._mutex

    def _guard(self):
        return self._binding._guard()

    def _load(self):
        return self._binding._load()

    def _persist_activity(self, products, revision, source, product_id):
        self._binding._products = products
