"""Проверки локального редактора сведений для покупателя."""
import json

import pytest

from product_catalog import load_catalog, save_catalog
from product_model import Product
from runtime.process_guards import acquire_store_data_lock
from services.catalog_activity_editor import CatalogActivityEditor
from services.catalog_buyer_details_editor import CatalogBuyerDetailsEditor, DemoCatalogBuyerDetailsEditor
from services.digital_binding_editor import (
    BindingBusy, BindingConflict, BindingInputError, BindingStorageError, DemoDigitalBindingEditor,
)


def product():
    return Product(product_id="key-1", category="keys", name="Ключ", source="local",
                   source_product_id="src", purchase_price=1, sale_price=2, currency="RUB",
                   quantity=7, delivery_method="key", risk_level="low")


def details(**changes):
    return dict.fromkeys(("description_ru", "description_en", "activation_ru", "activation_en",
                          "warranty_ru", "warranty_en", "region_ru", "region_en")) | changes


@pytest.fixture
def catalog(tmp_path):
    path = tmp_path / "products.json"
    save_catalog(path, (product(),))
    return path


def test_save_preserves_other_fields_and_backup(catalog):
    raw = json.loads(catalog.read_text(encoding="utf-8"))
    raw[0]["future"] = {"x": "keep"}
    catalog.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    before = catalog.read_bytes()
    editor = CatalogBuyerDetailsEditor(catalog, catalog.parent / "var" / "digital-binding-history")
    initial = editor.read("key-1")
    saved = editor.save("key-1", details(description_ru="Описание", activation_en="Open Steam"), initial["версия"])
    assert saved["сведения"]["description_ru"] == "Описание"
    assert load_catalog(catalog)[0].buyer_details.activation_en == "Open Steam"
    assert json.loads(catalog.read_text(encoding="utf-8"))[0]["future"] == {"x": "keep"}
    assert next(editor.history_directory.glob("*.catalog.json")).read_bytes() == before
    assert editor.save("key-1", saved["сведения"], saved["версия"]) == saved
    assert len(list(editor.history_directory.glob("*.catalog.json"))) == 1
    cleared = editor.save("key-1", details(), saved["версия"])
    assert cleared["сведения"] == details()
    assert "buyer_details" not in json.loads(catalog.read_text(encoding="utf-8"))[0]


def test_lock_conflict_and_invalid_input(catalog):
    editor = CatalogBuyerDetailsEditor(catalog, catalog.parent / "var" / "digital-binding-history")
    initial = editor.read("key-1")
    before = catalog.read_bytes()
    handle = acquire_store_data_lock(catalog.parent)
    assert handle is not None
    try:
        with pytest.raises(BindingBusy):
            editor.save("key-1", details(description_ru="Текст"), initial["версия"])
    finally:
        handle.close()
    assert catalog.read_bytes() == before
    for value in (None, {}, details(description_ru=123), details(region_en="x" * 2001),
                  details(warranty_ru="bad" + chr(0) + "text"), details(extra="x")):
        with pytest.raises(BindingInputError):
            editor.save("key-1", value, initial["версия"])
    assert catalog.read_bytes() == before
    CatalogActivityEditor(catalog, editor.history_directory).save("key-1", True, initial["версия"])
    with pytest.raises(BindingConflict):
        editor.save("key-1", details(description_ru="Текст"), initial["версия"])


def test_demo_shares_state_and_detects_conflicts():
    binding = DemoDigitalBindingEditor((product(),))
    editor = DemoCatalogBuyerDetailsEditor(binding)
    initial = editor.read("key-1")
    saved = editor.save("key-1", details(region_ru="Европа"), initial["версия"])
    assert binding.products()[0].buyer_details.region_ru == "Европа"
    with pytest.raises(BindingConflict):
        binding.save("FunPay", "key-1", "123", 1, initial["версия"])
    assert saved["версия"] != initial["версия"]


def test_history_failure_keeps_catalog(catalog, monkeypatch):
    import services.digital_binding_editor as base
    editor = CatalogBuyerDetailsEditor(catalog, catalog.parent / "var" / "digital-binding-history")
    initial = editor.read("key-1")
    before = catalog.read_bytes()
    def fail(*args):
        raise OSError("test")
    monkeypatch.setattr(base, "_record_history", fail)
    with pytest.raises(BindingStorageError):
        editor.save("key-1", details(description_ru="Текст"), initial["версия"])
    assert catalog.read_bytes() == before
    assert not list(catalog.parent.glob(".products.json.*"))
