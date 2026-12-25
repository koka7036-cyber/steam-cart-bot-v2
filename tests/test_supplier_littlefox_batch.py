"""Пакетная подготовка LittleFox на синтетическом каталоге."""
from dataclasses import replace
from decimal import Decimal

import pytest

from services.supplier_catalog_staging import DemoSupplierCatalogStaging, StagingConflict, SupplierCatalogStaging
from supplier_model import СтупеньОптовойЦены, ТоварПоставщика


def item(identity="42", **changes):
    base = ТоварПоставщика("LittleFox", identity, "Тестовый товар " + identity, Decimal("19.99"), "RUB", 8,
                           (СтупеньОптовойЦены(5, Decimal("17.25"), "RUB", 1725),))
    return replace(base, **changes)


def entry(identity, quantity):
    return {"external_id": identity, "quantity": quantity, "mapping": {
        "product_id": "local-" + identity, "category": "Ключи", "sale_price": "30",
        "currency": "RUB", "delivery_method": "key", "risk_level": "manual"}}


@pytest.fixture
def setup(tmp_path):
    (tmp_path / 'listing_snapshots.py').touch()
    catalog = [item(), item("43", доступно=None)]
    reads = []

    def read(source):
        reads.append(source)
        return tuple(catalog)

    store = SupplierCatalogStaging(tmp_path, read, lambda: (), source_names=lambda: ["LittleFox", "Other"],
                                   littlefox_sources=lambda: ["LittleFox"])
    return store, catalog, reads, tmp_path


def test_batch_quotes_each_item_and_commits_together(setup):
    store, _, reads, path = setup
    entries = [entry("42", 5), entry("43", 1)]
    plan = store.littlefox_preview_batch("LittleFox", entries)
    assert reads == ["LittleFox"]
    assert not (path / "var").exists()
    assert [i["quote"]["total_kopeks"] for i in plan["items"]] == [8625, 1999]
    assert [i["quote"]["availability"] for i in plan["items"]] == ["available", "unknown"]
    assert all(i["product"]["quantity"] == 0 for i in plan["items"])
    with pytest.raises(ValueError):
        store.littlefox_save_batch("LittleFox", entries, plan["revision"], confirm=False)
    assert reads == ["LittleFox"]
    assert store.littlefox_save_batch("LittleFox", entries, plan["revision"], confirm=True) == plan
    assert reads == ["LittleFox", "LittleFox"]
    assert len(store.records()) == 2
    with pytest.raises(StagingConflict):
        store.littlefox_save_batch("LittleFox", entries, plan["revision"], confirm=True)


@pytest.mark.parametrize("entries", [
    [], [entry("42", True)], [entry("042", 1)], [entry("42", 101)],
    [entry("42", 1), entry("42", 2)], [{"external_id": "42", "mapping": {}}],
])
def test_invalid_structure_never_reads_supplier(setup, entries):
    store, _, reads, _ = setup
    with pytest.raises(ValueError):
        store.littlefox_preview_batch("LittleFox", entries)
    assert reads == []


def test_changed_quote_or_mapping_rejects_whole_batch(setup):
    store, catalog, _, _ = setup
    entries = [entry("42", 5), entry("43", 1)]
    plan = store.littlefox_preview_batch("LittleFox", entries)
    catalog[0] = item(оптовые_цены=(СтупеньОптовойЦены(5, Decimal("17.24"), "RUB", 1724),))
    with pytest.raises(StagingConflict):
        store.littlefox_save_batch("LittleFox", entries, plan["revision"], confirm=True)
    catalog[0] = item()
    entries[1]["quantity"] = 2
    with pytest.raises(StagingConflict):
        store.littlefox_save_batch("LittleFox", entries, plan["revision"], confirm=True)
    assert store.records() == []


def test_duplicate_local_ids_and_missing_supplier_are_rejected(setup):
    store, _, _, _ = setup
    entries = [entry("42", 1), entry("43", 1)]
    entries[1]["mapping"]["product_id"] = "local-42"
    with pytest.raises(ValueError):
        store.littlefox_preview_batch("LittleFox", entries)
    with pytest.raises(StagingConflict):
        store.littlefox_preview_batch("LittleFox", [entry("44", 1)])
    with pytest.raises(ValueError):
        store.littlefox_preview_batch("Other", [entry("42", 1)])
    assert store.records() == []


def test_database_failure_rolls_back_whole_batch(setup, monkeypatch):
    store, _, _, _ = setup
    initial = store.littlefox_preview("LittleFox", "42", entry("42", 1)["mapping"], 1)
    store.littlefox_save("LittleFox", "42", entry("42", 1)["mapping"], 1, initial["revision"], confirm=True)
    store.read_source = lambda source: (item("43"), item("44"))
    entries = [entry("43", 5), entry("44", 1)]
    plan = store.littlefox_preview_batch("LittleFox", entries)
    event = store._event

    def fail_second(db, record, operation):
        if record["product"]["product_id"] == "local-44":
            raise ValueError("Тестовый сбой журнала")
        return event(db, record, operation)

    monkeypatch.setattr(store, "_event", fail_second)
    with pytest.raises(ValueError, match="Тестовый сбой"):
        store.littlefox_save_batch("LittleFox", entries, plan["revision"], confirm=True)
    assert [r["product"]["product_id"] for r in store.records()] == ["local-42"]


def test_demo_batch_is_memory_only():
    store = DemoSupplierCatalogStaging((item(), item("43")), littlefox_source="LittleFox")
    entries = [entry("42", 1), entry("43", 5)]
    plan = store.littlefox_preview_batch("LittleFox", entries)
    store.littlefox_save_batch("LittleFox", entries, plan["revision"], confirm=True)
    assert len(store.records()) == 2
