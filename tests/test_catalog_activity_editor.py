"""Проверки изменения активности локального каталога без торговых подключений."""
import hashlib
import json
import os

import pytest

from product_catalog import load_catalog, save_catalog
from product_model import Product
from runtime.process_guards import acquire_store_data_lock
from services.catalog_activity_editor import CatalogActivityEditor, DemoCatalogActivityEditor
from services.digital_binding_editor import (
    BindingBusy, BindingConflict, BindingInputError, BindingStorageError, DemoDigitalBindingEditor,
    DigitalBindingEditor,
)


def product(**changes):
    values = dict(product_id="key-1", category="keys", name="Ключ", source="local",
                  source_product_id="src", purchase_price=1, sale_price=2, currency="RUB",
                  quantity=7, delivery_method="key", risk_level="low")
    return Product(**(values | changes))


@pytest.fixture
def catalog(tmp_path):
    path = tmp_path / "products.json"
    save_catalog(path, (product(), product(product_id="key-2", catalog_active=False)))
    return path


def editor_for(catalog):
    return CatalogActivityEditor(catalog, catalog.parent / "var" / "digital-binding-history")


def test_read_write_history_and_noop(catalog):
    editor = editor_for(catalog)
    history = editor.history_directory
    before = catalog.read_bytes()
    snapshot = editor.read("key-1")
    assert snapshot == {"версия": hashlib.sha256(before).hexdigest(), "товар_id": "key-1",
                        "название": "Ключ", "активен": None}
    assert not history.exists()
    saved = editor.save("key-1", True, snapshot["версия"])
    assert saved["активен"] is True and saved["версия"] != snapshot["версия"]
    assert load_catalog(catalog)[1].catalog_active is False
    backups = list(history.glob("*.catalog.json"))
    operations = list(history.glob("*.operation.json"))
    assert len(backups) == len(operations) == 1
    assert backups[0].read_bytes() == before
    operation = json.loads(operations[0].read_text(encoding="utf-8"))
    assert operation["копия"] == backups[0].name
    assert operation["sha256_до"] == snapshot["версия"]
    assert operation["sha256_после"] == saved["версия"]
    assert operation["товар_id"] == "key-1"
    assert operation["действие"] == "изменение активности"
    assert editor.save("key-1", True, saved["версия"]) == saved
    assert len(list(history.glob("*.catalog.json"))) == 1
    disabled = editor.save("key-1", False, saved["версия"])
    assert disabled["активен"] is False
    assert len(list(history.glob("*.catalog.json"))) == 2


def test_store_lock_and_cross_editor_compare_and_swap(catalog):
    editor = editor_for(catalog)
    binding = DigitalBindingEditor(catalog, editor.history_directory)
    revision = editor.read("key-1")["версия"]
    original = catalog.read_bytes()
    lock = acquire_store_data_lock(catalog.parent)
    assert lock is not None
    try:
        with pytest.raises(BindingBusy):
            editor.save("key-1", True, revision)
        assert catalog.read_bytes() == original
        assert not editor.history_directory.exists()
    finally:
        lock.close()
    editor.save("key-1", True, revision)
    current = catalog.read_bytes()
    with pytest.raises(BindingConflict):
        editor.save("key-1", False, revision)
    with pytest.raises(BindingConflict):
        binding.save("FunPay", "key-1", "123", 1, revision)
    assert catalog.read_bytes() == current


def test_unknown_fields_and_precise_numbers_survive(catalog):
    data = json.loads(catalog.read_text(encoding="utf-8"))
    data[0]["future"] = {"number": "PLACEHOLDER", "list": ["значение", None]}
    data[1]["other"] = "untouched"
    text = json.dumps(data, ensure_ascii=False).replace('"PLACEHOLDER"', "1.2345678901234567890123456789")
    catalog.write_text(text, encoding="utf-8")
    editor = editor_for(catalog)
    editor.save("key-1", True, editor.read("key-1")["версия"])
    actual = catalog.read_text(encoding="utf-8")
    assert "1.2345678901234567890123456789" in actual
    records = json.loads(actual)
    assert records[0]["future"]["list"] == ["значение", None]
    assert records[1]["other"] == "untouched"
    assert records[0]["quantity"] == 7


def test_external_change_during_history_is_not_overwritten(catalog, monkeypatch):
    import services.digital_binding_editor as base

    editor = editor_for(catalog)
    original = catalog.read_bytes()
    revision = editor.read("key-1")["версия"]
    record_history = base._record_history
    external = original + b"\n"

    def change_after_history(*args):
        record_history(*args)
        catalog.write_bytes(external)

    monkeypatch.setattr(base, "_record_history", change_after_history)
    with pytest.raises(BindingConflict):
        editor.save("key-1", True, revision)
    assert catalog.read_bytes() == external
    assert next(editor.history_directory.glob("*.catalog.json")).read_bytes() == original
    assert not list(catalog.parent.glob(".products.json.*"))


def test_history_failure_does_not_replace_catalog(catalog, monkeypatch):
    import services.digital_binding_editor as base

    editor = editor_for(catalog)
    original = catalog.read_bytes()
    revision = editor.read("key-1")["версия"]
    write_new = base._write_new

    def fail_metadata(path, contents):
        if path.name.endswith(".operation.json"):
            raise OSError("test failure")
        write_new(path, contents)

    monkeypatch.setattr(base, "_write_new", fail_metadata)
    with pytest.raises(BindingStorageError):
        editor.save("key-1", True, revision)
    assert catalog.read_bytes() == original
    assert next(editor.history_directory.glob("*.catalog.json")).read_bytes() == original
    assert not list(catalog.parent.glob(".products.json.*"))


def test_hardlinked_catalog_refused(catalog):
    try:
        os.link(catalog, catalog.parent / "other.json")
    except OSError:
        pytest.skip("Файловая система не поддерживает жёсткие ссылки")
    with pytest.raises(BindingStorageError):
        editor_for(catalog).read("key-1")


@pytest.mark.parametrize("active", [None, 0, 1, "true", "", [], {}])
def test_invalid_activity_does_not_write(catalog, active):
    editor = editor_for(catalog)
    original = catalog.read_bytes()
    revision = editor.read("key-1")["версия"]
    with pytest.raises(BindingInputError):
        editor.save("key-1", active, revision)
    assert catalog.read_bytes() == original
    assert not editor.history_directory.exists()


@pytest.mark.parametrize("identity,revision", [("", "a" * 64), ("x\n", "a" * 64),
                                               ("missing", "a" * 64), ("key-1", "invalid")])
def test_invalid_identity_or_revision(catalog, identity, revision):
    editor = editor_for(catalog)
    original = catalog.read_bytes()
    with pytest.raises((BindingInputError, BindingConflict)):
        editor.save(identity, True, revision)
    assert catalog.read_bytes() == original


def test_demo_shares_state_and_revision_with_binding_editor():
    binding = DemoDigitalBindingEditor((product(),))
    activity = DemoCatalogActivityEditor(binding)
    initial = activity.read("key-1")
    active = activity.save("key-1", True, initial["версия"])
    assert binding.read("FunPay", "key-1")["активен"] is True
    bound = binding.save("FunPay", "key-1", "123", 2, active["версия"])
    with pytest.raises(BindingConflict):
        activity.save("key-1", False, active["версия"])
    disabled = activity.save("key-1", False, bound["версия"])
    assert disabled["активен"] is False
    assert binding.read("FunPay", "key-1")["лот_id"] == "123"
    with pytest.raises(BindingInputError):
        binding.save("Playerok", "key-1", "item-1", 1, disabled["версия"])
