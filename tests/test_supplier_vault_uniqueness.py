"""Проверки уникальности цифровых материалов на синтетической SQLite."""
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from threading import Barrier

import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import (
    ЗашифрованноеХранилищеВыдачи, КонфликтМатериала, ОтчётУникальностиМатериалов,
)
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки


class Decoder:
    товар_поставщика_id = 42
    схема_id = "synthetic-v1"

    def __init__(self, supplier):
        self.поставщик_id = supplier

    def декодировать(self, data, quantity):
        values = json.loads(data)
        assert len(values) == quantity
        return [value.encode("utf-8") if is_bytes else value for value, is_bytes in values]


def vault(store, keys=None, current="v1"):
    return ЗашифрованноеХранилищеВыдачи(
        store, keyring=keys or {"v1": b"A" * 32}, текущий_ключ_id=current,
        проверить_доступ=lambda *_: True,
    )


def receive(instance, supplier, order, *codes):
    payload = json.dumps([(code.decode("utf-8") if isinstance(code, bytes) else code, isinstance(code, bytes)) for code in codes])
    response = ОтветЗакупки(order, СостояниеЗакупки.ВЫДАН, 42, len(codes), 100, payload)
    return instance.импортировать_поставку(
        supplier, response, товар_поставщика_id=42, локальный_товар_id="product",
        декодер=Decoder(supplier),
    )


def test_different_suppliers_and_manual_stock_cannot_repeat_material(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "store.sqlite3")
    protected = vault(store)
    assert receive(protected, "supplier-a", "order-a", "FAKE-ONE", "FAKE-TWO")
    assert receive(protected, "supplier-a", "order-a", "FAKE-ONE", "FAKE-TWO") is False
    for attempt in (
        lambda: receive(protected, "supplier-b", "order-b", "FAKE-ONE"),
        lambda: receive(protected, "supplier-a", "order-c", b"FAKE-TWO"),
        lambda: protected._импортировать_ручные_материалы("product", "manual-a", ["FAKE-ONE"]),
        lambda: receive(protected, "supplier-c", "order-d", "FAKE-NEW", "FAKE-NEW"),
    ):
        with pytest.raises(КонфликтМатериала) as error:
            attempt()
        assert "FAKE-" not in str(error.value)
    assert protected.проверить_уникальность_всех_материалов() == ОтчётУникальностиМатериалов(1, 2, 0)
    assert len(store.свободные_единицы("product")) == 2


def test_key_rotation_and_missing_old_key_fail_closed(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "store.sqlite3")
    old = vault(store)
    assert receive(old, "supplier-a", "order-a", "FAKE-ONE")
    current = vault(store, {"v1": b"A" * 32, "v2": b"B" * 32}, "v2")
    with pytest.raises(КонфликтМатериала):
        receive(current, "supplier-b", "order-b", "FAKE-ONE")
    missing_old = vault(store, {"v2": b"B" * 32}, "v2")
    with pytest.raises(КонфликтМатериала, match="Недоступна версия ключа"):
        receive(missing_old, "supplier-b", "order-b", "FAKE-TWO")
    assert current.ротировать_ключ("supplier-a", "order-a")
    with pytest.raises(КонфликтМатериала):
        receive(missing_old, "supplier-b", "order-b", "FAKE-ONE")
    assert receive(missing_old, "supplier-b", "order-b", "FAKE-TWO")
    assert missing_old.проверить_уникальность_всех_материалов() == ОтчётУникальностиМатериалов(2, 2, 0)


def test_historical_duplicates_are_reported_and_block_further_import(tmp_path, monkeypatch):
    store = SQLiteТорговоеХранилище(tmp_path / "store.sqlite3")
    protected = vault(store)
    with monkeypatch.context() as patch:
        patch.setattr(protected, "_проверить_уникальность_материалов", lambda *_: None)
        assert receive(protected, "supplier-a", "order-a", "FAKE-ONE")
        assert receive(protected, "supplier-b", "order-b", "FAKE-ONE")
    assert protected.проверить_уникальность_всех_материалов() == ОтчётУникальностиМатериалов(2, 2, 1)
    with pytest.raises(КонфликтМатериала):
        receive(protected, "supplier-c", "order-c", "FAKE-THREE")
    assert len(store.свободные_единицы("product")) == 2


def test_legacy_and_tampered_receipts_do_not_allow_import_or_audit(tmp_path):
    path = tmp_path / "store.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    protected = vault(store)
    assert receive(protected, "supplier-a", "order-a", "FAKE-ONE")
    with sqlite3.connect(path) as db:
        db.execute("UPDATE supplier_inventory_imports SET delivery_hmac = ?", (b"X" * 32,))
    with pytest.raises(КонфликтМатериала):
        protected.проверить_уникальность_всех_материалов()
    with pytest.raises(КонфликтМатериала):
        receive(protected, "supplier-b", "order-b", "FAKE-TWO")
    store._импортировать_legacy_поставку("legacy", "legacy-order", "other", ("legacy-unit",))
    with pytest.raises(КонфликтМатериала, match="старые поставки"):
        protected.проверить_уникальность_всех_материалов()
    with pytest.raises(КонфликтМатериала):
        receive(protected, "supplier-c", "order-c", "FAKE-THREE")


def test_concurrent_different_suppliers_serialize_uniqueness_check(tmp_path):
    path = tmp_path / "store.sqlite3"
    stores = [SQLiteТорговоеХранилище(path), SQLiteТорговоеХранилище(path)]
    instances = [vault(store) for store in stores]
    barrier = Barrier(2)

    def import_one(index):
        barrier.wait(timeout=5)
        try:
            return receive(instances[index], f"supplier-{index}", f"order-{index}", "FAKE-ONE")
        except КонфликтМатериала:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(import_one, range(2)))
    assert sorted(results) == [False, True]
    assert instances[0].проверить_уникальность_всех_материалов() == ОтчётУникальностиМатериалов(1, 1, 0)
