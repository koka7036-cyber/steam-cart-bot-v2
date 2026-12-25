"""Проверки безопасного редактирования каталога на временных данных."""
import json
from dataclasses import replace
from decimal import Decimal

import pytest

from product_catalog import catalog_record
from services.catalog_activity_editor import CatalogActivityEditor, DemoCatalogActivityEditor
from services.catalog_product_editor import CatalogProductEditor, DemoCatalogProductEditor
from services.digital_binding_editor import (
    BindingBusy, BindingConflict, BindingInputError, BindingStorageError,
    DemoDigitalBindingEditor,
)
from runtime.process_guards import acquire_store_data_lock


def fields(**changes):
    return {"product_id": "test-key", "name": "Ключ", "category": "Ключи",
            "purchase_price": "12.34567890", "sale_price": "25.50", "currency": "RUB",
            "delivery_method": "key", "risk_level": "low", **changes}


@pytest.fixture
def editor(tmp_path):
    return CatalogProductEditor(tmp_path / "products.json", tmp_path / "var" / "digital-binding-history")


def test_create_first_draft_and_edit_without_changing_other_fields(editor):
    initial = editor.status()
    assert initial["товары"] == []
    created = editor.create(fields(), initial["версия"])
    assert created["активен"] is False
    assert created["закупка"] == "12.34567890"
    raw = json.loads(editor.path.read_text(encoding="utf-8"))[0]
    assert raw["source"] == "local" and raw["source_product_id"] == "test-key"
    assert raw["quantity"] == 0
    assert raw["funpay_lot_id"] is None and raw["playerok_item_id"] is None
    changed = editor.update("test-key", "Новое имя", "Другая категория", created["версия"])
    assert changed["название"] == "Новое имя"
    updated = json.loads(editor.path.read_text(encoding="utf-8"))[0]
    assert updated == {**raw, "name": "Новое имя", "category": "Другая категория"}
    operations = list(editor.history_directory.glob("*.operation.json"))
    assert len(operations) == 2
    assert any("отсутствовал" in p.read_text(encoding="utf-8") for p in operations)


def test_preserves_unknown_precise_numbers_and_fields(editor):
    editor.path.write_text("[]", encoding="utf-8")
    created = editor.create(fields(), editor.status()["версия"])
    raw = editor.path.read_text(encoding="utf-8")
    raw = raw.replace('"product_id":', '"extra": 1.2345678901234567890123456789, "product_id":', 1)
    editor.path.write_text(raw, encoding="utf-8")
    current = editor.read("test-key")
    editor.update("test-key", "Новое имя", "Ключи", current["версия"])
    assert "1.2345678901234567890123456789" in editor.path.read_text(encoding="utf-8")


def test_conflicts_and_noop(editor):
    first = editor.status()["версия"]
    created = editor.create(fields(), first)
    with pytest.raises(BindingConflict):
        editor.create(fields(product_id="second"), first)
    with pytest.raises(BindingConflict):
        editor.create(fields(), created["версия"])
    before = editor.path.read_bytes()
    assert editor.update("test-key", "Ключ", "Ключи", created["версия"]) == created
    assert editor.path.read_bytes() == before
    CatalogActivityEditor(editor.path, editor.history_directory).save("test-key", True, created["версия"])
    with pytest.raises(BindingConflict):
        editor.update("test-key", "Имя", "Ключи", created["версия"])


@pytest.mark.parametrize("changes", [
    {"purchase_price": "-1"}, {"sale_price": "1e10"}, {"sale_price": "NaN"},
    {"sale_price": "1.123456789"}, {"currency": "rub"}, {"risk_level": "unknown"},
    {"delivery_method": "unknown"}, {"name": "Имя\nстрока"}, {"category": ""},
    {"product_id": " bad"}, {"quantity": 100},
])
def test_reject_invalid_fields_without_writes(editor, changes):
    revision = editor.status()["версия"]
    with pytest.raises(BindingInputError):
        editor.create(fields(**changes), revision)
    assert not editor.path.exists()


def test_lock_and_history_failure_are_fail_closed(editor, monkeypatch):
    revision = editor.status()["версия"]
    handle = acquire_store_data_lock(editor.path.parent)
    assert handle is not None
    try:
        with pytest.raises(BindingBusy):
            editor.create(fields(), revision)
    finally:
        handle.close()
    import services.digital_binding_editor as module
    def fail(*args):
        raise OSError("history unavailable")
    monkeypatch.setattr(module, "_record_history", fail)
    with pytest.raises(BindingStorageError):
        editor.create(fields(), revision)
    assert not editor.path.exists()


def test_external_file_appearing_at_install_is_never_overwritten(editor, monkeypatch):
    import services.digital_binding_editor as module
    real_link = module.os.link
    def race(source, destination):
        destination.write_bytes(b"[]")
        return real_link(source, destination)
    monkeypatch.setattr(module.os, "link", race)
    with pytest.raises(BindingConflict):
        editor.create(fields(), editor.status()["версия"])
    assert editor.path.read_bytes() == b"[]"


def test_demo_shares_state_with_other_editors():
    binding = DemoDigitalBindingEditor(())
    editor = DemoCatalogProductEditor(binding)
    created = editor.create(fields(), editor.status()["версия"])
    activity = DemoCatalogActivityEditor(binding)
    active = activity.save("test-key", True, created["версия"])
    assert active["активен"] is True
    assert binding.read("FunPay", "test-key")["активен"] is True
    with pytest.raises(BindingConflict):
        editor.update("test-key", "Имя", "Ключи", created["версия"])
    updated = editor.update("test-key", "Имя", "Ключи", active["версия"])
    assert updated["активен"] is True
    assert binding.products()[0].purchase_price == Decimal("12.34567890")


def test_corrupt_catalog_is_never_replaced(editor):
    editor.path.write_bytes(b"{broken")
    with pytest.raises(BindingStorageError):
        editor.status()
    with pytest.raises(BindingStorageError):
        editor.create(fields(), "0" * 64)
    assert editor.path.read_bytes() == b"{broken"

def draft_fields(**changes):
    return {"purchase_price": "10.12345678", "sale_price": "30.50", "currency": "USD",
            "delivery_method": "manual", "risk_level": "medium", **changes}


def test_draft_details_preserve_other_fields_and_backup(editor):
    created = editor.create(fields(), editor.status()["версия"])
    raw = editor.path.read_text(encoding="utf-8")
    raw = raw.replace('"product_id":', '"extra": 1.2345678901234567890123456789, "product_id":', 1)
    editor.path.write_text(raw, encoding="utf-8")
    original_bytes = editor.path.read_bytes()
    before = editor.read("test-key")
    assert before["черновик_редактируемый"] is True and before["риск"] == "low"
    changed = editor.update_draft("test-key", draft_fields(), before["версия"])
    assert changed["закупка"] == "10.12345678" and changed["продажа"] == "30.50"
    assert changed["валюта"] == "USD" and changed["способ"] == "manual" and changed["риск"] == "medium"
    assert changed["название"] == created["название"] and changed["активен"] is False
    assert "1.2345678901234567890123456789" in editor.path.read_text(encoding="utf-8")
    assert any(p.read_bytes() == original_bytes for p in editor.history_directory.glob("*.catalog.json"))
    saved = editor.path.read_bytes()
    assert editor.update_draft("test-key", draft_fields(), changed["версия"]) == changed
    assert editor.path.read_bytes() == saved
    with pytest.raises(BindingConflict):
        editor.update_draft("test-key", draft_fields(sale_price="40"), before["версия"])


@pytest.mark.parametrize("changes", [
    {"purchase_price": "-1"}, {"sale_price": "1e10"}, {"currency": "usd"},
    {"delivery_method": "unknown"}, {"risk_level": "unknown"}, {"quantity": 1},
])
def test_invalid_draft_fields_are_not_written(editor, changes):
    created = editor.create(fields(), editor.status()["версия"])
    before = editor.path.read_bytes()
    with pytest.raises(BindingInputError):
        editor.update_draft("test-key", draft_fields(**changes), created["версия"])
    assert editor.path.read_bytes() == before


def test_activation_permanently_removes_draft_edit_permission(editor):
    created = editor.create(fields(), editor.status()["версия"])
    activity = CatalogActivityEditor(editor.path, editor.history_directory)
    active = activity.save("test-key", True, created["версия"])
    assert editor.read("test-key")["черновик_редактируемый"] is False
    inactive = activity.save("test-key", False, active["версия"])
    snap = editor.read("test-key")
    assert snap["черновик_редактируемый"] is False
    assert "local_draft_editable" not in json.loads(editor.path.read_text(encoding="utf-8"))[0]
    before = editor.path.read_bytes()
    with pytest.raises(BindingConflict):
        editor.update_draft("test-key", draft_fields(), inactive["версия"])
    assert editor.path.read_bytes() == before


def test_legacy_inactive_product_never_gains_draft_permission(editor):
    editor.create(fields(), editor.status()["версия"])
    raw = json.loads(editor.path.read_text(encoding="utf-8"))
    del raw[0]["local_draft_editable"]
    editor.path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    snapshot = editor.read("test-key")
    assert snapshot["черновик_редактируемый"] is False
    with pytest.raises(BindingConflict):
        editor.update_draft("test-key", draft_fields(), snapshot["версия"])


@pytest.mark.parametrize("changes", [
    {"source": "supplier"}, {"source_product_id": "other"}, {"quantity": 1},
    {"funpay_lot_id": "123", "funpay_units_per_item": 1},
    {"playerok_item_id": "item-1", "playerok_units_per_item": 1},
])
def test_draft_marker_does_not_override_other_eligibility_checks(changes):
    binding = DemoDigitalBindingEditor(())
    editor = DemoCatalogProductEditor(binding)
    created = editor.create(fields(), editor.status()["версия"])
    product = replace(binding.products()[0], **changes)
    binding = DemoDigitalBindingEditor((product,))
    editor = DemoCatalogProductEditor(binding)
    snapshot = editor.read("test-key")
    assert snapshot["черновик_редактируемый"] is False
    with pytest.raises(BindingConflict):
        editor.update_draft("test-key", draft_fields(), snapshot["версия"])
    assert binding.products() == (product,)


def test_demo_draft_activation_and_conflict():
    binding = DemoDigitalBindingEditor(())
    editor = DemoCatalogProductEditor(binding)
    created = editor.create(fields(), editor.status()["версия"])
    changed = editor.update_draft("test-key", draft_fields(), created["версия"])
    with pytest.raises(BindingConflict):
        editor.update_draft("test-key", draft_fields(), created["версия"])
    activity = DemoCatalogActivityEditor(binding)
    active = activity.save("test-key", True, changed["версия"])
    inactive = activity.save("test-key", False, active["версия"])
    assert editor.read("test-key")["черновик_редактируемый"] is False
    with pytest.raises(BindingConflict):
        editor.update_draft("test-key", draft_fields(), inactive["версия"])

def test_draft_details_keep_buyer_description():
    binding = DemoDigitalBindingEditor(())
    editor = DemoCatalogProductEditor(binding)
    editor.create(fields(), editor.status()["версия"])
    product = replace(binding.products()[0], buyer_details={"description_ru": "Описание"})
    binding = DemoDigitalBindingEditor((product,))
    editor = DemoCatalogProductEditor(binding)
    snapshot = editor.read("test-key")
    assert snapshot["черновик_редактируемый"] is True
    editor.update_draft("test-key", draft_fields(), snapshot["версия"])
    assert binding.products()[0].buyer_details.description_ru == "Описание"
