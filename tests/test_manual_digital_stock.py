"""Ручной склад использует только временную SQLite и синтетические материалы."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import sqlite3

import pytest

from services.manual_digital_stock import ManualStockImporter, ManualStockError, ManualStockConflict, ManualStockDashboard
from services.sqlite_trading_store import SQLiteТорговоеХранилище, MANUAL_STOCK_SOURCE
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи, ОшибкаХранилищаВыдачи
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки


def vault(store, keys=None, current="v1"):
    return ЗашифрованноеХранилищеВыдачи(
        store, keyring=keys or {"v1": b"A" * 32}, текущий_ключ_id=current,
        проверить_доступ=lambda *_: False,
    )


class Decoder:
    товар_поставщика_id = 42
    схема_id = "test-v1"

    def __init__(self, source):
        self.поставщик_id = source

    def декодировать(self, data, quantity):
        return tuple(json.loads(data))


def supplier_import(v, keys, source="FakeSupplier", batch="s1"):
    response = ОтветЗакупки(batch, СостояниеЗакупки.ВЫДАН, 42, len(keys), 100, json.dumps(keys))
    return v.импортировать_поставку(source, response, товар_поставщика_id=42,
                                    локальный_товар_id="p", декодер=Decoder(source))


def test_preview_validation_and_confirmation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "store.db")
    importer = ManualStockImporter(vault(store))
    assert importer.preview("p", "batch-1", ("FAKE-ONE",)).quantity == 1
    assert not store.свободные_единицы("p")
    for keys in ([], (), ("a", "a"), (" ",), ("a\nb",), ("a" * 4097,), ("x",) * 101, (1,)):
        with pytest.raises(ManualStockError):
            importer.preview("p", "batch-1", keys)
    for product, batch in (("", "b"), ("p", "../x"), ("p", ""), ("p", "b\n")):
        with pytest.raises(ManualStockError):
            importer.preview(product, batch, ("FAKE-ONE",))
    with pytest.raises(ManualStockError):
        importer.apply("p", "b", ("FAKE-ONE",))
    assert not store.свободные_единицы("p")


def test_encrypted_idempotent_and_conflicting_replay(tmp_path):
    path = tmp_path / "store.db"
    store = SQLiteТорговоеХранилище(path)
    importer = ManualStockImporter(vault(store))
    assert importer.apply("p", "b", ("SYNTHETIC-SECRET-1", "SYNTHETIC-SECRET-2"), confirmed=True).created
    assert not importer.apply("p", "b", ("SYNTHETIC-SECRET-1", "SYNTHETIC-SECRET-2"), confirmed=True).created
    with pytest.raises(ManualStockConflict):
        importer.apply("p", "b", ("SYNTHETIC-SECRET-3",), confirmed=True)
    with pytest.raises(ManualStockConflict):
        importer.apply("other", "c", ("SYNTHETIC-SECRET-1",), confirmed=True)
    assert len(store.свободные_единицы("p")) == 2
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM audit_log WHERE action='manual_stock_imported'").fetchone()[0] == 1
        for table in ("inventory_units", "supplier_inventory_imports", "supplier_delivery_materials", "audit_log"):
            for row in db.execute("SELECT * FROM " + table):
                assert "SYNTHETIC-SECRET" not in repr(row)
    assert b"SYNTHETIC-SECRET" not in path.read_bytes()


def test_supplier_manual_overlap_both_directions_and_namespace(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "store.db")
    v = vault(store)
    importer = ManualStockImporter(v)
    assert supplier_import(v, ("SYNTHETIC-SUPPLIER",))
    with pytest.raises(ManualStockConflict):
        importer.apply("p", "m1", ("SYNTHETIC-SUPPLIER",), confirmed=True)
    assert importer.apply("p", "m2", ("SYNTHETIC-MANUAL",), confirmed=True).created
    with pytest.raises(ОшибкаХранилищаВыдачи):
        supplier_import(v, ("SYNTHETIC-MANUAL",), batch="s2")
    with pytest.raises(ОшибкаХранилищаВыдачи):
        supplier_import(v, ("OTHER",), source=MANUAL_STOCK_SOURCE, batch="m3")
    assert len(store.свободные_единицы("p")) == 2


def test_rotation_requires_old_key_and_preserves_duplicate_detection(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "store.db")
    ManualStockImporter(vault(store)).apply("p", "b", ("SYNTHETIC-ROTATE",), confirmed=True)
    new_only = vault(store, {"v2": b"B" * 32}, "v2")
    with pytest.raises(ManualStockConflict):
        ManualStockImporter(new_only).apply("p", "c", ("OTHER",), confirmed=True)
    rotated = vault(store, {"v1": b"A" * 32, "v2": b"B" * 32}, "v2")
    assert rotated.ротировать_ключ(MANUAL_STOCK_SOURCE, "b")
    with pytest.raises(ManualStockConflict):
        ManualStockImporter(new_only).apply("p", "c", ("SYNTHETIC-ROTATE",), confirmed=True)
    assert not ManualStockImporter(new_only).apply("p", "b", ("SYNTHETIC-ROTATE",), confirmed=True).created


def test_concurrent_batches_cannot_insert_same_material(tmp_path):
    path = tmp_path / "store.db"
    stores = [SQLiteТорговоеХранилище(path) for _ in range(4)]
    def run(i):
        try:
            return ManualStockImporter(vault(stores[i])).apply("p", f"b{i}", ("SYNTHETIC-RACE",), confirmed=True).created
        except ManualStockConflict:
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(run, range(4))) == 1
    assert len(stores[0].свободные_единицы("p")) == 1


def test_tampered_ciphertext_blocks_new_import(tmp_path):
    path = tmp_path / "store.db"
    store = SQLiteТорговоеХранилище(path)
    importer = ManualStockImporter(vault(store))
    importer.apply("p", "b", ("SYNTHETIC-FIRST",), confirmed=True)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE supplier_delivery_materials SET ciphertext = ?", (b"x" * 32,))
    with pytest.raises(ManualStockConflict):
        importer.apply("p", "c", ("SYNTHETIC-SECOND",), confirmed=True)
    with pytest.raises(ManualStockConflict):
        importer.apply("p", "b", ("SYNTHETIC-FIRST",), confirmed=True)
    assert len(store.свободные_единицы("p")) == 1


def test_dashboard_audit_is_guarded_and_read_only(tmp_path):
    path = tmp_path / "store.db"
    store = SQLiteТорговоеХранилище(path)
    importer = ManualStockImporter(vault(store))
    importer.apply("p", "m1", ("SYNTHETIC-AUDIT-1", "SYNTHETIC-AUDIT-2"), confirmed=True)
    events = []

    @contextmanager
    def guard():
        events.append("locked")
        try:
            yield
        finally:
            events.append("released")

    @contextmanager
    def open_importer():
        events.append("opened")
        yield importer

    with sqlite3.connect(path) as db:
        before = tuple(db.iterdump())
    report = ManualStockDashboard(lambda: (), guard, open_importer).audit()
    with sqlite3.connect(path) as db:
        assert tuple(db.iterdump()) == before
    assert (report.поставок, report.единиц, report.повторов) == (1, 2, 0)
    assert "SYNTHETIC-AUDIT" not in repr(report)
    assert events == ["locked", "opened", "released"]
