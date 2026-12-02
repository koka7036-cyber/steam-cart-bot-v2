"""Идемпотентный импорт подтверждённых поставок в локальный склад."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import sqlite3

import pytest

from services.sqlite_trading_store import (
    КонфликтРезервирования,
    SQLiteТорговоеХранилище,
)
from services.supplier_inventory import импортировать_выданную_поставку
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки, собрать_план_закупки
from services.trading_core import Заказ, СостояниеЗаказа
from supplier_model import ТоварПоставщика
from supplier_purchase_journal import SQLiteЖурналЗакупок
from tests.fakes.supplier import ЛокальнаяЗакупка, ЛокальныйПоставщик


def ответ(*, status=СостояниеЗакупки.ВЫДАН, order_id="LF-ORDER-1", quantity=2):
    delivery = "FAKE-KEY-1\nFAKE-KEY-2" if status is СостояниеЗакупки.ВЫДАН else None
    return ОтветЗакупки(order_id, status, 42, quantity, 200, delivery)


def test_confirmed_supplier_delivery_import_is_atomic_audited_and_idempotent(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    result = импортировать_выданную_поставку(
        store, "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="steam-set",
        единицы=("FAKE-KEY-1", "FAKE-KEY-2"),
    )

    assert result is True
    assert store.свободные_единицы("steam-set") == ("FAKE-KEY-1", "FAKE-KEY-2")
    assert store.аудит_заказа("LittleFox", "LF-ORDER-1") == ("supplier_delivery_imported",)
    assert импортировать_выданную_поставку(
        store, "LittleFox", ответ(), товар_поставщика_id=42, локальный_товар_id="steam-set",
        единицы=("FAKE-KEY-1", "FAKE-KEY-2"),
    ) is False
    assert store.свободные_единицы("steam-set") == ("FAKE-KEY-1", "FAKE-KEY-2")
    assert store.проверить_целостность().здорово is True

    with sqlite3.connect(path) as connection:
        details = connection.execute(
            "SELECT details_json FROM audit_log WHERE order_platform = 'LittleFox'"
        ).fetchone()[0]
    assert "FAKE-KEY" not in details
    assert "delivery_data" not in details
    assert "units_sha256" not in details


def test_fake_supplier_delivery_flows_into_the_shared_inventory_once(tmp_path):
    supplier = ЛокальныйПоставщик([
        ТоварПоставщика("Локальный поставщик", "42", "Тестовая карта", Decimal("199.00"), "RUB", 3),
    ])
    purchase_plan = собрать_план_закупки(
        ключ_идемпотентности="inventory-flow-0001",
        товар_id=42,
        количество=1,
        цена_единицы_коп=19900,
        доступно=3,
        максимум_итого_коп=19900,
        client_order_id="local-inventory-flow-1",
    )
    purchase = ЛокальнаяЗакупка(
        supplier, SQLiteЖурналЗакупок(tmp_path / "purchase.sqlite3"),
    ).создать(purchase_plan)
    stock = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    units = purchase.данные_выдачи.splitlines()

    assert импортировать_выданную_поставку(
        stock, "FakeSupplier", purchase, товар_поставщика_id=42,
        локальный_товар_id="steam-set", единицы=units,
    ) is True
    assert импортировать_выданную_поставку(
        stock, "FakeSupplier", purchase, товар_поставщика_id=42,
        локальный_товар_id="steam-set", единицы=units,
    ) is False
    assert supplier.количество_заказов == 1
    assert stock.свободные_единицы("steam-set") == ("FAKE-DELIVERY-000001",)


def test_supplier_import_requires_confirmed_delivery_and_exact_unit_count(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    processing = ответ(status=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ)

    with pytest.raises(ValueError, match="не подтверждена"):
        импортировать_выданную_поставку(
            store, "LittleFox", processing, товар_поставщика_id=42,
            локальный_товар_id="steam-set", единицы=(),
        )
    with pytest.raises(ValueError, match="Количество"):
        импортировать_выданную_поставку(
            store, "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="steam-set", единицы=("FAKE-KEY-1",),
        )
    assert store.свободные_единицы("steam-set") == ()
    with pytest.raises(ValueError, match="привязкой каталога"):
        импортировать_выданную_поставку(
            store, "LittleFox", ответ(), товар_поставщика_id=43,
            локальный_товар_id="steam-set", единицы=("FAKE-KEY-1", "FAKE-KEY-2"),
        )


def test_supplier_import_rejects_rebinding_provider_order_without_stock_change(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    imported = импортировать_выданную_поставку(
        store, "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="steam-set", единицы=("FAKE-KEY-1", "FAKE-KEY-2"),
    )
    assert imported is True

    with pytest.raises(КонфликтРезервирования, match="уже связан"):
        импортировать_выданную_поставку(
            store, "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="other-sku", единицы=("FAKE-KEY-1", "FAKE-KEY-2"),
        )
    with pytest.raises(КонфликтРезервирования, match="уже связан"):
        импортировать_выданную_поставку(
            store, "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="steam-set", единицы=("FAKE-KEY-1", "FAKE-KEY-3"),
        )
    assert store.свободные_единицы("steam-set") == ("FAKE-KEY-1", "FAKE-KEY-2")
    assert store.свободные_единицы("other-sku") == ()


def test_supplier_import_collision_rolls_back_stock_and_receipt_marker(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("other-sku", ["FAKE-KEY-2"])

    with pytest.raises(КонфликтРезервирования, match="уже зарегистрирована"):
        импортировать_выданную_поставку(
            store, "LittleFox", ответ(), товар_поставщика_id=42,
            локальный_товар_id="steam-set", единицы=("FAKE-KEY-1", "FAKE-KEY-2"),
        )

    assert store.свободные_единицы("steam-set") == ()
    assert store.свободные_единицы("other-sku") == ("FAKE-KEY-2",)
    assert store.аудит_заказа("LittleFox", "LF-ORDER-1") == ()
    assert импортировать_выданную_поставку(
        store, "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="steam-set", единицы=("FAKE-KEY-3", "FAKE-KEY-4"),
    ) is True
    assert store.свободные_единицы("steam-set") == ("FAKE-KEY-3", "FAKE-KEY-4")


def test_integrity_check_detects_supplier_receipt_whose_inventory_units_were_removed(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    импортировать_выданную_поставку(
        store, "LittleFox", ответ(), товар_поставщика_id=42,
        локальный_товар_id="steam-set", единицы=("FAKE-KEY-1", "FAKE-KEY-2"),
    )
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DELETE FROM inventory_units WHERE unit_id = 'FAKE-KEY-1'")

    report = store.проверить_целостность()

    assert report.здорово is False
    assert "нарушена ссылка внешнего ключа" in report.ошибки


def test_concurrent_supplier_import_replays_create_one_stock_batch(tmp_path):
    path = tmp_path / "trading.sqlite3"
    stores = [SQLiteТорговоеХранилище(path) for _ in range(2)]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda store: импортировать_выданную_поставку(
                store, "LittleFox", ответ(), товар_поставщика_id=42,
                локальный_товар_id="steam-set", единицы=("FAKE-KEY-1", "FAKE-KEY-2"),
            ),
            stores,
        ))

    assert sorted(results) == [False, True]
    assert stores[0].свободные_единицы("steam-set") == ("FAKE-KEY-1", "FAKE-KEY-2")
    assert stores[0].проверить_целостность().здорово is True


def test_v6_schema_migration_preserves_inventory_and_creates_import_journal(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["existing-asset", "reserved-asset"])
    reserve = store.создать(Заказ("Тест", "v6-order", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН,
                                 "test:v6-order"), 1)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN material_released")
        connection.execute("DROP TABLE supplier_inventory_import_units")
        connection.execute("DROP TABLE supplier_inventory_imports")
        connection.execute("PRAGMA user_version = 6")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 10
    assert migrated.свободные_единицы("steam-set") == ("reserved-asset",)
    assert migrated.получить_резерв(reserve.идентификатор) == reserve
    assert migrated.проверить_целостность().здорово is True
    with sqlite3.connect(path) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {
        "supplier_inventory_imports", "supplier_inventory_import_units",
        "supplier_delivery_materials",
    }.issubset(tables)
