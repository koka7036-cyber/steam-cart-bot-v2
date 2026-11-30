"""Проверки изолированного SQLite-репозитория торгового ядра."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

from services.sqlite_trading_store import (
    КонфликтРезервирования,
    НедостаточноЕдиниц,
    ОшибкаТорговогоХранилища,
    SQLiteТорговоеХранилище,
)
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеРезерва


def заказ(order_id: str, *, product_id: str = "steam-set", quantity: int = 1) -> Заказ:
    return Заказ("Тест", order_id, product_id, quantity, СостояниеЗаказа.ОПЛАЧЕН, f"test:{order_id}")


def test_reservation_is_atomic_persistent_and_audited(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-1", "asset-2"])
    assert store.аудит_заказа("inventory", "steam-set") == ("inventory_units_added",)

    reserve = store.зарезервировать(заказ("order-1", quantity=2), "reserve-1", 2)

    assert reserve.единицы == ("asset-1", "asset-2")
    assert reserve.состояние is СостояниеРезерва.СОЗДАН
    assert store.свободные_единицы("steam-set") == ()
    assert store.получить_резерв("reserve-1") == reserve
    assert store.получить_заказ("Тест", "order-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert store.аудит_заказа("Тест", "order-1") == ("reservation_created",)
    assert store.проверить_целостность().здорово is True

    reopened = SQLiteТорговоеХранилище(path)
    assert reopened.получить_резерв("reserve-1") == reserve
    assert reopened.свободные_единицы("steam-set") == ()


def test_reservation_retry_returns_original_reservation_without_consuming_more(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1", "asset-2"])

    original = store.зарезервировать(заказ("order-1"), "reserve-1", 1)
    retry = store.зарезервировать(заказ("order-1"), "new-reservation-id", 1)

    assert retry == original
    assert store.свободные_единицы("steam-set") == ("asset-2",)
    assert store.аудит_заказа("Тест", "order-1") == ("reservation_created",)


def test_reservation_manager_protocol_creates_idempotent_reservation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1", "asset-2"])

    first = store.создать(заказ("order-1"), 1)
    retry = store.создать(заказ("order-1"), 1)

    assert first == retry
    assert first.идентификатор
    assert store.получить(first.идентификатор) == first
    assert store.свободные_единицы("steam-set") == ("asset-2",)


@pytest.mark.parametrize(("changed_order", "units"), [
    (заказ("order-1", product_id="different-product"), 1),
    (заказ("order-1", quantity=2), 2),
])
def test_idempotency_conflict_does_not_change_existing_reservation(tmp_path, changed_order, units):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1", "asset-2"])
    original = store.зарезервировать(заказ("order-1"), "reserve-1", 1)

    with pytest.raises(КонфликтРезервирования):
        store.зарезервировать(changed_order, "reserve-2", units)

    assert store.получить_резерв("reserve-1") == original
    assert store.свободные_единицы("steam-set") == ("asset-2",)


def test_insufficient_inventory_leaves_no_partial_order_or_reservation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1"])

    with pytest.raises(НедостаточноЕдиниц):
        store.зарезервировать(заказ("order-1", quantity=2), "reserve-1", 2)

    assert store.свободные_единицы("steam-set") == ("asset-1",)
    assert store.получить_резерв("reserve-1") is None
    assert store.аудит_заказа("Тест", "order-1") == ()


def test_unpaid_order_cannot_reserve_inventory(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1"])
    unpaid = Заказ("Тест", "order-1", "steam-set", 1, СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, "test:order-1")

    with pytest.raises(КонфликтРезервирования):
        store.зарезервировать(unpaid, "reserve-1", 1)

    assert store.свободные_единицы("steam-set") == ("asset-1",)
    assert store.аудит_заказа("Тест", "order-1") == ()


def test_concurrent_reservations_cannot_allocate_the_same_unit(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1"])

    def reserve(order_id: str):
        try:
            return store.зарезервировать(заказ(order_id), f"reserve-{order_id}", 1)
        except НедостаточноЕдиниц:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(reserve, ("order-1", "order-2")))

    successes = [result for result in results if result is not None]
    assert len(successes) == 1
    assert successes[0].единицы == ("asset-1",)
    assert store.свободные_единицы("steam-set") == ()


def test_duplicate_inventory_unit_is_rejected_without_partial_insert(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1"])

    with pytest.raises(КонфликтРезервирования):
        store.добавить_единицы("steam-set", ["asset-2", "asset-1"])

    assert store.свободные_единицы("steam-set") == ("asset-1",)


def test_released_reservation_cannot_be_replayed_implicitly(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1", "asset-2"])
    reserve = store.зарезервировать(заказ("order-1"), "reserve-1", 1)

    released = store.освободить_резерв(
        reserve.идентификатор,
        подтверждённое_состояние=СостояниеЗаказа.ОТМЕНЁН,
    )
    assert released.состояние is СостояниеРезерва.ОСВОБОЖДЁН
    assert store.получить_заказ("Тест", "order-1").состояние is СостояниеЗаказа.ОТМЕНЁН
    assert store.свободные_единицы("steam-set") == ("asset-1", "asset-2")
    with pytest.raises(КонфликтРезервирования):
        store.зарезервировать(заказ("order-1"), "reserve-2", 1)
    next_reserve = store.зарезервировать(заказ("order-2"), "reserve-2", 1)
    assert next_reserve.единицы == ("asset-1",)


@pytest.mark.parametrize("status", [None, СостояниеЗаказа.ОПЛАЧЕН, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА])
def test_reservation_cannot_be_released_without_confirmed_cancel_or_refund(tmp_path, status):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1"])
    reserve = store.зарезервировать(заказ("order-1"), "reserve-1", 1)

    with pytest.raises(КонфликтРезервирования):
        store.освободить_резерв(reserve.идентификатор, подтверждённое_состояние=status)

    assert store.свободные_единицы("steam-set") == ()
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.СОЗДАН


def test_schema_migrations_are_idempotent_and_report_version(tmp_path):
    path = tmp_path / "trading.sqlite3"
    first = SQLiteТорговоеХранилище(path)
    second = SQLiteТорговоеХранилище(path)

    assert first.версия_схемы() == second.версия_схемы() == 1


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), 301, True])
def test_invalid_database_timeout_is_rejected(tmp_path, timeout):
    with pytest.raises(ValueError):
        SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3", timeout=timeout)


def test_unknown_future_schema_version_is_rejected_without_modification(tmp_path):
    path = tmp_path / "trading.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 999")

    with pytest.raises(ОшибкаТорговогоХранилища, match="новее поддерживаемой"):
        SQLiteТорговоеХранилище(path)

    with sqlite3.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 999


def test_failed_schema_migration_rolls_back_all_ddl(tmp_path):
    path = tmp_path / "trading.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE orders (existing TEXT)")

    with pytest.raises(sqlite3.OperationalError):
        SQLiteТорговоеХранилище(path)

    with sqlite3.connect(path) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert tables == {"orders"}
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 0


def test_incomplete_existing_schema_is_rejected_without_repair_attempt(tmp_path):
    path = tmp_path / "trading.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 1")
        connection.execute("CREATE TABLE orders (existing TEXT)")

    with pytest.raises(ОшибкаТорговогоХранилища, match="неполная"):
        SQLiteТорговоеХранилище(path)

    with sqlite3.connect(path) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert tables == {"orders"}


def test_integrity_check_detects_orphaned_reserved_inventory_unit(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-1"])
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE inventory_units SET state = 'reserved', reservation_id = 'missing' WHERE unit_id = 'asset-1'"
        )

    report = store.проверить_целостность()

    assert report.здорово is False
    assert "обособленная зарезервированная единица" in report.ошибки


def test_order_identifiers_with_control_characters_are_rejected(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1"])
    malformed = Заказ("Te\nst", "order-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "test:order-1")

    with pytest.raises(ValueError, match="некорректно"):
        store.зарезервировать(malformed, "reserve-1", 1)


def test_inventory_batch_has_a_finite_size_limit(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")

    with pytest.raises(ValueError, match="лимит"):
        store.добавить_единицы("steam-set", (f"asset-{index}" for index in range(10_001)))

    assert store.свободные_единицы("steam-set") == ()
