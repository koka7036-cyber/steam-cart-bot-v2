"""Проверки безопасного facade импорта зашифрованных поставок."""
import sqlite3

import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи
from services.supplier_inventory import импортировать_выданную_поставку
from services.supplier_littlefox_decoder import ДекодерПоставкиLittleFox
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки
from services.trading_core import Заказ, СостояниеЗаказа


def ответ(*, order_id="LF-SECURE-0001", product_id=42, status=СостояниеЗакупки.ВЫДАН,
          quantity=1, material="FAKE-DIGITAL-MATERIAL-DO-NOT-STORE-PLAINTEXT"):
    return ОтветЗакупки(order_id, status, product_id, quantity, 200, material)


def vault(store):
    return ЗашифрованноеХранилищеВыдачи(
        store,
        keyring={"test-v1": b"K" * 32},
        текущий_ключ_id="test-v1",
        проверить_доступ=lambda *_args: True,
    )


def test_supplier_inventory_facade_imports_material_only_through_encrypted_vault(tmp_path):
    raw = "FAKE-DIGITAL-MATERIAL-DO-NOT-STORE-PLAINTEXT"
    purchase = ответ(material=raw)
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    encrypted_store = vault(store)
    decoder = ДекодерПоставкиLittleFox(товар_поставщика_id=42)

    result = импортировать_выданную_поставку(
        encrypted_store, "LittleFox", purchase, товар_поставщика_id=42,
        локальный_товар_id="secure-product", декодер=decoder,
    )

    assert result is True
    unit_ids = store.свободные_единицы("secure-product")
    assert len(unit_ids) == 1
    assert unit_ids[0] != raw
    assert raw.encode() not in path.read_bytes()
    assert raw not in repr(store.аудит_заказа("LittleFox", purchase.идентификатор))
    assert импортировать_выданную_поставку(
        encrypted_store, "LittleFox", purchase, товар_поставщика_id=42,
        локальный_товар_id="secure-product", декодер=decoder,
    ) is False


def test_supplier_inventory_facade_rejects_plain_sqlite_storage(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")

    with pytest.raises(ValueError, match="только через зашифрованное хранилище"):
        импортировать_выданную_поставку(
            store, "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="secure-product",
            декодер=ДекодерПоставкиLittleFox(товар_поставщика_id=42),
        )

    assert store.свободные_единицы("secure-product") == ()
    assert store.аудит_заказа("LittleFox", "LF-SECURE-0001") == ()


def test_sqlite_rejects_plaintext_supplier_import_bypass(tmp_path):
    raw = "PLAINTEXT-SUPPLIER-MATERIAL-MUST-NOT-BE-STORED"
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)

    with pytest.raises(ValueError, match="зашифрованное хранилище"):
        store.импортировать_поставку("LittleFox", "LF-PLAIN-0001", "product", (raw,))

    assert store.свободные_единицы("product") == ()
    assert raw.encode() not in path.read_bytes()
    assert store.аудит_заказа("LittleFox", "LF-PLAIN-0001") == ()


def test_supplier_inventory_facade_rejects_decoder_for_another_product(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    encrypted_store = vault(store)

    with pytest.raises(RuntimeError, match="товару"):
        импортировать_выданную_поставку(
            encrypted_store, "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="secure-product",
            декодер=ДекодерПоставкиLittleFox(товар_поставщика_id=43),
        )

    assert store.свободные_единицы("secure-product") == ()


def test_v6_schema_migration_preserves_inventory_and_creates_import_journal(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["existing-asset", "reserved-asset"])
    reserve = store.создать(
        Заказ("Тест", "v6-order", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН,
              "test:v6-order"),
        1,
    )
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN material_released")
        connection.execute("DROP TABLE supplier_inventory_import_units")
        connection.execute("DROP TABLE supplier_inventory_imports")
        connection.execute("PRAGMA user_version = 6")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 11
    assert migrated.свободные_единицы("steam-set") == ("reserved-asset",)
    assert migrated.получить_резерв(reserve.идентификатор) == reserve
    assert migrated.проверить_целостность().здорово is True
    with sqlite3.connect(path) as connection:
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'",
            )
        }
    assert {
        "supplier_inventory_imports", "supplier_inventory_import_units",
        "supplier_delivery_materials",
    }.issubset(tables)
