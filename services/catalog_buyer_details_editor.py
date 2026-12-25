"""Локальное редактирование сведений для покупателя без публикации на площадках."""
from dataclasses import asdict, replace

from product_model import BuyerDetails
from services.catalog_activity_editor import _product
from services.digital_binding_editor import (
    BindingConflict, BindingInputError, DemoDigitalBindingEditor, DigitalBindingEditor,
    _identity, _revision,
)

_FIELDS = frozenset(("description_ru", "description_en", "activation_ru", "activation_en",
                     "warranty_ru", "warranty_en", "region_ru", "region_en"))


def _details(value):
    if not isinstance(value, dict) or set(value) != _FIELDS:
        raise BindingInputError("Передайте все поля сведений о товаре.")
    try:
        details = BuyerDetails(**value)
    except (TypeError, ValueError) as exc:
        raise BindingInputError("Проверьте текст сведений о товаре.") from exc
    return details if any(asdict(details).values()) else None


def _snapshot(products, revision, product_id):
    product = _product(products, product_id)
    values = asdict(product.buyer_details) if product.buyer_details else dict.fromkeys(sorted(_FIELDS))
    return {"версия": revision, "товар_id": product_id, "название": product.name, "сведения": values}


class _DetailsEditor:
    def read(self, product_id):
        with self._mutex:
            products, revision, _ = self._load()
            return _snapshot(products, revision, product_id)

    def save(self, product_id, details, expected_revision):
        _identity("FunPay", product_id)
        _revision(expected_revision)
        value = _details(details)
        with self._mutex, self._guard():
            products, revision, source = self._load()
            if revision != expected_revision:
                raise BindingConflict("Каталог изменился. Загрузите товар заново.")
            current = _product(products, product_id)
            if current.buyer_details != value:
                updated = tuple(replace(p, buyer_details=value) if p is current else p for p in products)
                self._persist_details(updated, revision, source, product_id)
            return self.read(product_id)


class CatalogBuyerDetailsEditor(_DetailsEditor, DigitalBindingEditor):
    """Сохраняет только сведения, с блокировкой, копией и проверкой версии."""
    def _persist_details(self, products, revision, records, product_id):
        self._persist_fields(products, revision, records, "Каталог", product_id,
                             ("buyer_details",), "изменение сведений для покупателя")


class DemoCatalogBuyerDetailsEditor(_DetailsEditor):
    """Изолированное редактирование общего демонстрационного каталога."""
    def __init__(self, binding_editor: DemoDigitalBindingEditor):
        self._binding = binding_editor
        self._mutex = binding_editor._mutex

    def _guard(self):
        return self._binding._guard()

    def _load(self):
        return self._binding._load()

    def _persist_details(self, products, revision, source, product_id):
        self._binding._products = products
