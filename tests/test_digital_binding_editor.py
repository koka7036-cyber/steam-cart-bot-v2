"""Проверки локального редактора без торговых сервисов."""
import hashlib
import json
import os

import pytest

from product_catalog import load_catalog, save_catalog
from product_model import Product
from runtime.process_guards import acquire_store_data_lock
from services.digital_binding_editor import (
    BindingBusy, BindingConflict, BindingInputError, BindingStorageError,
    DemoDigitalBindingEditor, DigitalBindingEditor,
)


def product(**changes):
    values = dict(product_id="key-1", category="keys", name="Ключ", source="local",
                  source_product_id="src", purchase_price=1, sale_price=2, currency="RUB",
                  quantity=7, delivery_method="key", risk_level="low", catalog_active=True)
    return Product(**(values | changes))


@pytest.fixture
def catalog(tmp_path):
    path = tmp_path / "products.json"
    save_catalog(path, (product(), product(product_id="key-2", funpay_lot_id="123",
                                          funpay_units_per_item=2)))
    return path


@pytest.mark.parametrize(("platform", "listing", "units"), [
    ("FunPay", "456", 3), ("Playerok", "item-123", 8),
])
def test_local_roundtrip(catalog, platform, listing, units):
    editor = DigitalBindingEditor(catalog, catalog.parent / 'var' / 'digital-binding-history')
    before = catalog.read_bytes()
    snapshot = editor.read(platform, "key-1")
    assert snapshot["версия"] == hashlib.sha256(before).hexdigest()
    assert snapshot["лот_id"] is None
    assert catalog.read_bytes() == before
    assert not list(catalog.parent.glob("*.lock"))
    saved = editor.save(platform, "key-1", listing, units, snapshot["версия"])
    assert saved["лот_id"] == listing
    assert saved["единиц"] == units
    assert saved["наборов"] is None
    assert saved["версия"] != snapshot["версия"]
    products = load_catalog(catalog)
    assert products[0].purchase_price == 1 and products[0].sale_price == 2
    assert products[0].quantity == 7
    assert products[1].funpay_lot_id == "123"
    removed = editor.remove(platform, "key-1", saved["версия"])
    assert removed["лот_id"] is None and removed["единиц"] is None


def test_conflict_and_busy_never_change_catalog(catalog):
    editor = DigitalBindingEditor(catalog, catalog.parent / 'var' / 'digital-binding-history')
    old = editor.read("FunPay", "key-1")
    lock = acquire_store_data_lock(catalog.parent)
    assert lock is not None
    original = catalog.read_bytes()
    try:
        with pytest.raises(BindingBusy):
            editor.save("FunPay", "key-1", "456", 1, old["версия"])
        assert catalog.read_bytes() == original
    finally:
        lock.close()
    editor.save("Playerok", "key-1", "item-1", 1, old["версия"])
    changed = catalog.read_bytes()
    with pytest.raises(BindingConflict):
        editor.save("FunPay", "key-1", "456", 1, old["версия"])
    assert catalog.read_bytes() == changed


@pytest.mark.parametrize(("platform", "listing", "units"), [
    ("FunPay", "123", 1), ("FunPay", "00123", 1), ("FunPay", "0", 1),
    ("FunPay", "１２３", 1), ("Playerok", "../item", 1),
    ("Playerok", "item", True), ("Playerok", "item", 0), ("Playerok", "item", 100001),
    ("Other", "456", 1),
])
def test_invalid_input_never_writes(catalog, platform, listing, units):
    editor = DigitalBindingEditor(catalog, catalog.parent / 'var' / 'digital-binding-history')
    revision = editor.read("FunPay", "key-1")["версия"]
    original = catalog.read_bytes()
    with pytest.raises(BindingInputError):
        editor.save(platform, "key-1", listing, units, revision)
    assert catalog.read_bytes() == original


@pytest.mark.parametrize("changes", [
    {"catalog_active": None}, {"catalog_active": False},
    {"delivery_method": "steam_trade"}, {"delivery_method": "unknown"},
])
def test_only_active_digital_products_can_be_bound(changes):
    editor = DemoDigitalBindingEditor((product(**changes),))
    snap = editor.read("FunPay", "key-1")
    with pytest.raises(BindingInputError):
        editor.save("FunPay", "key-1", "456", 1, snap["версия"])


def test_legacy_is_displayed_and_explicitly_replaced():
    editor = DemoDigitalBindingEditor((product(funpay_lot_id="456", funpay_sets_per_item=5),))
    snapshot = editor.read("FunPay", "key-1")
    assert snapshot["наборов"] == 5 and snapshot["единиц"] is None
    saved = editor.save("FunPay", "key-1", "456", 5, snapshot["версия"])
    assert saved["наборов"] is None and saved["единиц"] == 5
    assert editor.products()[0].funpay_units_per_item == 5


def test_unknown_json_fields_and_numeric_precision_preserved(catalog):
    raw = json.loads(catalog.read_text(encoding="utf-8"))
    raw[0]["extra"] = "NUMBER_PLACEHOLDER"
    text = json.dumps(raw, ensure_ascii=False).replace('"NUMBER_PLACEHOLDER"', '1.2345678901234567890123456789')
    catalog.write_text(text, encoding="utf-8")
    editor = DigitalBindingEditor(catalog, catalog.parent / 'var' / 'digital-binding-history')
    rev = editor.read("FunPay", "key-1")["версия"]
    editor.save("FunPay", "key-1", "456", 3, rev)
    assert "1.2345678901234567890123456789" in catalog.read_text(encoding="utf-8")
    assert json.loads(catalog.read_text(encoding="utf-8"))[0]["extra"] > 1


@pytest.mark.parametrize("contents", [b"{", b'{"a":1}', b'[{"a":1,"a":2}]', b"[NaN]", b"\xff"])
def test_corrupt_catalog_refused(catalog, contents):
    catalog.write_bytes(contents)
    with pytest.raises(BindingStorageError):
        DigitalBindingEditor(catalog, catalog.parent / 'var' / 'digital-binding-history').read("FunPay", "key-1")
    assert catalog.read_bytes() == contents


def test_duplicate_product_or_listing_refused(catalog):
    records = json.loads(catalog.read_text(encoding="utf-8"))
    records[0]["product_id"] = records[1]["product_id"]
    catalog.write_text(json.dumps(records), encoding="utf-8")
    with pytest.raises(BindingStorageError):
        DigitalBindingEditor(catalog, catalog.parent / 'var' / 'digital-binding-history').read("FunPay", "key-1")


def test_hardlinked_catalog_refused(catalog, tmp_path):
    try:
        os.link(catalog, tmp_path / "other.json")
    except OSError:
        pytest.skip("Файловая система не поддерживает жёсткие ссылки")
    with pytest.raises(BindingStorageError):
        DigitalBindingEditor(catalog, catalog.parent / 'var' / 'digital-binding-history').read("FunPay", "key-1")


def test_bad_identity_and_revision_are_rejected(catalog):
    editor = DigitalBindingEditor(catalog, catalog.parent / 'var' / 'digital-binding-history')
    for platform, product_id in [("FunPay", "../x\n"), ("FunPay", ""), ("Other", "key-1")]:
        with pytest.raises(BindingInputError):
            editor.read(platform, product_id)
    with pytest.raises(BindingInputError):
        editor.remove("FunPay", "key-1", "")



def test_history_precedes_replace_and_keeps_exact_original(catalog):
    history = catalog.parent / "var" / "digital-binding-history"
    editor = DigitalBindingEditor(catalog, history)
    original = catalog.read_bytes()
    snapshot = editor.read("FunPay", "key-1")
    assert not history.exists()
    saved = editor.save("FunPay", "key-1", "456", 3, snapshot["версия"])
    assert (history / "README.md").read_text(encoding="utf-8").startswith("# История цифровых привязок")
    backups = list(history.glob("*.catalog.json"))
    operations = list(history.glob("*.operation.json"))
    assert len(backups) == len(operations) == 1
    assert backups[0].read_bytes() == original
    record = json.loads(operations[0].read_text(encoding="utf-8"))
    assert record["копия"] == backups[0].name
    assert record["sha256_до"] == snapshot["версия"]
    assert record["sha256_после"] == saved["версия"]
    assert record["действие"] == "сохранение"
    editor.remove("FunPay", "key-1", saved["версия"])
    assert len(list(history.glob("*.catalog.json"))) == 2
    assert backups[0].read_bytes() == original


def test_history_failure_keeps_catalog_unchanged(catalog, monkeypatch):
    import services.digital_binding_editor as module

    history = catalog.parent / "var" / "digital-binding-history"
    editor = DigitalBindingEditor(catalog, history)
    original = catalog.read_bytes()
    revision = editor.read("FunPay", "key-1")["версия"]
    write_new = module._write_new

    def fail_metadata(path, contents):
        if path.name.endswith(".operation.json"):
            raise OSError("test failure")
        write_new(path, contents)

    monkeypatch.setattr(module, "_write_new", fail_metadata)
    with pytest.raises(BindingStorageError):
        editor.save("FunPay", "key-1", "456", 3, revision)
    assert catalog.read_bytes() == original
    assert next(history.glob("*.catalog.json")).read_bytes() == original
    assert not list(catalog.parent.glob(".products.json.*"))


def test_history_directory_must_be_inside_project_var(catalog):
    editor = DigitalBindingEditor(catalog, catalog.parent / "other" / "digital-binding-history")
    original = catalog.read_bytes()
    revision = editor.read("FunPay", "key-1")["версия"]
    with pytest.raises(BindingStorageError):
        editor.save("FunPay", "key-1", "456", 3, revision)
    assert catalog.read_bytes() == original
    assert not (catalog.parent / "other").exists()


def test_linked_history_directory_refused(catalog):
    history = catalog.parent / "var" / "digital-binding-history"
    history.parent.mkdir()
    target = catalog.parent / "elsewhere"
    target.mkdir()
    try:
        history.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("Нет разрешения на создание символических ссылок")
    editor = DigitalBindingEditor(catalog, history)
    original = catalog.read_bytes()
    revision = editor.read("FunPay", "key-1")["версия"]
    with pytest.raises(BindingStorageError):
        editor.save("FunPay", "key-1", "456", 3, revision)
    assert catalog.read_bytes() == original
    assert not list(target.iterdir())


def test_noop_does_not_create_history(catalog):
    history = catalog.parent / "var" / "digital-binding-history"
    editor = DigitalBindingEditor(catalog, history)
    revision = editor.read("FunPay", "key-1")["версия"]
    assert editor.remove("FunPay", "key-1", revision)["версия"] == revision
    assert not history.exists()
