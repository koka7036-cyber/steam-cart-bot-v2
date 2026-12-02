"""Проверки изолированного SQLite-репозитория торгового ядра."""
from concurrent.futures import ThreadPoolExecutor
import multiprocessing
import sqlite3
import threading

import pytest

from services.sqlite_trading_store import (
    КонфликтРезервирования,
    НедостаточноЕдиниц,
    ОшибкаТорговогоХранилища,
    SQLiteТорговоеХранилище,
)
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.trading_core import (
    Выдача,
    Заказ,
    СостояниеЗаказа,
    СостояниеРезерва,
    СостояниеВыдачи,
    ТорговоеСобытие,
)


def заказ(order_id: str, *, product_id: str = "steam-set", quantity: int = 1) -> Заказ:
    return Заказ("Тест", order_id, product_id, quantity, СостояниеЗаказа.ОПЛАЧЕН, f"test:{order_id}")


def test_paid_order_intake_is_idempotent_and_does_not_reserve_inventory(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    paid = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")

    assert store.принять_оплаченный_заказ(paid) is True
    assert store.принять_оплаченный_заказ(paid) is False
    assert store.получить_заказ("Playerok", "deal-1") == paid
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert store.аудит_заказа("Playerok", "deal-1") == ("paid_order_ingested",)


def test_paid_order_intake_rejects_non_paid_or_conflicting_identity(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    pending = Заказ(
        "Playerok", "deal-1", "steam-set", 1,
        СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, "Playerok:deal-1",
    )
    paid = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    conflicting = Заказ("Playerok", "deal-1", "other", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")

    with pytest.raises(КонфликтРезервирования):
        store.принять_оплаченный_заказ(pending)
    assert store.принять_оплаченный_заказ(paid) is True
    with pytest.raises(КонфликтРезервирования):
        store.принять_оплаченный_заказ(conflicting)


def test_playerok_operational_apply_rejects_stale_snapshot_revision(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    paid_event = нормализовать_playerok_событие({
        "deal_id": "deal-race", "event_type": "ITEM_PAID", "status": "paid",
    })
    refund_event = нормализовать_playerok_событие({
        "deal_id": "deal-race", "event_type": "DEAL_ROLLED_BACK", "status": "rolled_back",
    })
    assert paid_event is not None and refund_event is not None
    store.принять_событие(paid_event)
    store.принять_событие(refund_event)
    stale_paid_claim = store.забрать_события(1, источник="Playerok")[0]
    paid = Заказ("Playerok", "deal-race", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-race")
    refunded = Заказ("Playerok", "deal-race", "steam-set", 1, СостояниеЗаказа.ВОЗВРАТ, "Playerok:deal-race")

    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=None)
    assert store.сохранить_снимок_заказа(refunded, ожидаемая_ревизия=1)
    assert store.сохранить_снимок_и_применить_playerok_событие(
        stale_paid_claim,
        paid,
        ожидаемая_ревизия=1,
        принимать_оплаченные_заказы=True,
    ) is False
    assert store.получить_снимок_заказа("Playerok", "deal-race").заказ.состояние is СостояниеЗаказа.ВОЗВРАТ
    assert store.получить_заказ("Playerok", "deal-race") is None


def test_playerok_problem_event_cannot_release_reservation_from_rollback_projection(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["unit-1"])
    paid = Заказ("Playerok", "deal-problem", "steam-set", 1,
                 СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-problem")
    reserve = store.зарезервировать(paid, "reserve-problem", 1)
    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=None)
    event = нормализовать_playerok_событие({
        "deal_id": "deal-problem", "event_type": "DEAL_HAS_PROBLEM", "status": "problem",
    })
    assert event is not None
    store.принять_событие(event)
    (claim,) = store.забрать_события(1, источник="Playerok")
    rollback_projection = Заказ(
        "Playerok", "deal-problem", "steam-set", 1,
        СостояниеЗаказа.ВОЗВРАТ, "Playerok:deal-problem",
    )

    with pytest.raises(КонфликтРезервирования, match="Тип события Playerok"):
        store.сохранить_снимок_и_применить_playerok_событие(
            claim, rollback_projection, ожидаемая_ревизия=1,
            принимать_оплаченные_заказы=True,
        )

    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.СОЗДАН
    assert store.свободные_единицы("steam-set") == ()
    assert store.получить_снимок_заказа("Playerok", "deal-problem").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН


def test_playerok_operational_apply_rejects_stale_revision_when_state_already_matches(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    paid_event = нормализовать_playerok_событие({
        "deal_id": "deal-same-state", "event_type": "ITEM_PAID", "status": "paid",
    })
    sync_event = нормализовать_playerok_событие({
        "deal_id": "deal-same-state", "event_type": "INITIAL_SYNC", "status": "paid",
    })
    assert paid_event is not None and sync_event is not None
    store.принять_событие(paid_event)
    store.принять_событие(sync_event)
    stale_paid_claim = store.забрать_события(1, источник="Playerok")[0]
    sync_claim = store.забрать_события(1, источник="Playerok")[0]
    awaiting = Заказ(
        "Playerok", "deal-same-state", "steam-set", 1,
        СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ, "Playerok:deal-same-state",
    )
    paid = Заказ(
        "Playerok", "deal-same-state", "steam-set", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-same-state",
    )
    assert store.сохранить_снимок_заказа(awaiting, ожидаемая_ревизия=None)

    assert store.сохранить_снимок_и_применить_playerok_событие(
        sync_claim,
        paid,
        ожидаемая_ревизия=1,
        принимать_оплаченные_заказы=False,
    ) is True
    assert store.сохранить_снимок_и_применить_playerok_событие(
        stale_paid_claim,
        paid,
        ожидаемая_ревизия=1,
        принимать_оплаченные_заказы=True,
    ) is False

    assert store.получить_снимок_заказа("Playerok", "deal-same-state").ревизия == 2
    assert store.получить_заказ("Playerok", "deal-same-state") is None


def test_playerok_operational_apply_rejects_expired_inbox_claim(tmp_path):
    now = [1000.0]
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3", clock=lambda: now[0])
    event = нормализовать_playerok_событие({
        "deal_id": "deal-expired", "event_type": "ITEM_PAID", "status": "paid",
    })
    assert event is not None
    store.принять_событие(event)
    claim = store.забрать_события(1, источник="Playerok")[0]
    now[0] += 61
    paid = Заказ("Playerok", "deal-expired", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-expired")

    assert store.сохранить_снимок_и_применить_playerok_событие(
        claim,
        paid,
        ожидаемая_ревизия=None,
        принимать_оплаченные_заказы=True,
    ) is False

    assert store.получить_снимок_заказа("Playerok", "deal-expired") is None
    assert store.получить_заказ("Playerok", "deal-expired") is None


def test_terminal_marketplace_status_updates_only_unreserved_order(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    paid = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    refunded = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ВОЗВРАТ, "Playerok:deal-1")
    assert store.принять_оплаченный_заказ(paid) is True

    assert store.синхронизировать_терминальный_статус_без_резерва(refunded) is True
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.ВОЗВРАТ
    assert store.синхронизировать_терминальный_статус_без_резерва(refunded) is True


def test_terminal_marketplace_status_refuses_order_with_any_reservation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["asset-1"])
    paid = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    refunded = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ВОЗВРАТ, "Playerok:deal-1")
    store.зарезервировать(paid, "reserve-1", 1)

    with pytest.raises(КонфликтРезервирования):
        store.синхронизировать_терминальный_статус_без_резерва(refunded)
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert store.получить_резерв("reserve-1").состояние is СостояниеРезерва.СОЗДАН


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


def test_marketplace_order_snapshot_uses_cas_revision_and_never_reserves_inventory(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    paid = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    processing = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.В_ОБРАБОТКЕ, "Playerok:deal-1")
    delivering = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ВЫДАЁТСЯ, "Playerok:deal-1")
    delivered = Заказ("Playerok", "deal-1", "steam-set", 1, СостояниеЗаказа.ВЫДАН, "Playerok:deal-1")

    assert store.получить_снимок_заказа("Playerok", "deal-1") is None
    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=None) is True
    first = store.получить_снимок_заказа("Playerok", "deal-1")
    assert first.заказ == paid and first.ревизия == 1
    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=None) is True
    assert store.сохранить_снимок_заказа(processing, ожидаемая_ревизия=1) is True
    assert store.сохранить_снимок_заказа(delivering, ожидаемая_ревизия=2) is True
    assert store.сохранить_снимок_заказа(delivered, ожидаемая_ревизия=3) is True
    assert store.получить_снимок_заказа("Playerok", "deal-1").ревизия == 4
    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=4) is False
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ == delivered
    with pytest.raises(КонфликтРезервирования, match="Конфликт"):
        store.сохранить_снимок_заказа(
            Заказ("Playerok", "deal-1", "other-product", 1, СостояниеЗаказа.ЗАВЕРШЁН, "Playerok:deal-1"),
            ожидаемая_ревизия=1,
        )
    assert store.получить_заказ("Playerok", "deal-1") is None
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None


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

    assert first.версия_схемы() == second.версия_схемы() == 10


def test_v7_stock_receipt_schema_migrates_to_import_and_vault_tables(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["existing-unit"])
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN material_released")
        connection.execute("DROP TABLE supplier_inventory_import_units")
        connection.execute("DROP TABLE supplier_inventory_imports")
        connection.execute("PRAGMA user_version = 7")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 10
    assert migrated.свободные_единицы("steam-set") == ("existing-unit",)
    assert migrated.проверить_целостность().здорово is True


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
    assert "обособленная единица резерва или выдачи" in report.ошибки


def test_v1_schema_migrates_to_current_without_losing_inventory_or_reservations(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-1", "asset-2"])
    reserve = store.создать(заказ("legacy-order"), 1)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN material_released")
        connection.execute("DROP TABLE supplier_inventory_import_units")
        connection.execute("DROP TABLE supplier_inventory_imports")
        connection.execute("DROP TABLE marketplace_order_snapshots")
        connection.execute("DROP TABLE marketplace_events")
        connection.execute("DROP TABLE delivery_attempts")
        connection.execute("PRAGMA user_version = 1")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 10
    assert migrated.получить_резерв(reserve.идентификатор) == reserve
    assert migrated.свободные_единицы("steam-set") == ("asset-2",)
    assert migrated.проверить_целостность().здорово is True


def test_v2_schema_migrates_to_v8_without_losing_reservation(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-1"])
    reserve = store.создать(заказ("v2-order"), 1)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN material_released")
        connection.execute("DROP TABLE supplier_inventory_import_units")
        connection.execute("DROP TABLE supplier_inventory_imports")
        connection.execute("DROP TABLE marketplace_order_snapshots")
        connection.execute("DROP TABLE marketplace_events")
        connection.execute("PRAGMA user_version = 2")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 10
    assert migrated.получить_резерв(reserve.идентификатор) == reserve
    assert migrated.проверить_целостность().здорово is True


def test_v4_schema_migration_adds_claim_lease_columns_without_losing_state(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-1"])
    reserve = store.создать(заказ("migration-order"), 1)
    legacy_claim = _event(source="Playerok", event_id="legacy-processing", key="legacy-key")
    store.принять_событие(legacy_claim)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN material_released")
        connection.execute("DROP TABLE supplier_inventory_import_units")
        connection.execute("DROP TABLE supplier_inventory_imports")
        connection.execute("DROP INDEX marketplace_events_scheduled_pending")
        connection.execute("DROP INDEX marketplace_events_claim_token_unique")
        connection.execute(
            "UPDATE marketplace_events SET state = 'processing' WHERE event_id = 'legacy-processing'"
        )
        connection.execute("ALTER TABLE marketplace_events DROP COLUMN lease_until")
        connection.execute("ALTER TABLE marketplace_events DROP COLUMN claim_token")
        connection.execute("ALTER TABLE marketplace_events DROP COLUMN available_at")
        connection.execute("PRAGMA user_version = 4")

    migrated = SQLiteТорговоеХранилище(path)

    with sqlite3.connect(path) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(marketplace_events)")}
    assert migrated.версия_схемы() == 10
    assert {"claim_token", "lease_until", "available_at"}.issubset(columns)
    assert migrated.получить_резерв(reserve.идентификатор) == reserve
    assert migrated.свободные_единицы("steam-set") == ()
    (recovered_claim,) = migrated.забрать_события(1, источник="Playerok")
    assert recovered_claim == legacy_claim
    assert recovered_claim.claim_token


def test_v5_migration_adds_immediately_available_retry_schedule(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    event = _event(source="Playerok", event_id="v5-event", key="v5-key")
    store.принять_событие(event)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN material_released")
        connection.execute("DROP TABLE supplier_inventory_import_units")
        connection.execute("DROP TABLE supplier_inventory_imports")
        connection.execute("DROP INDEX marketplace_events_scheduled_pending")
        connection.execute("ALTER TABLE marketplace_events DROP COLUMN available_at")
        connection.execute("PRAGMA user_version = 5")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 10
    with sqlite3.connect(path) as connection:
        available_at = connection.execute(
            "SELECT available_at FROM marketplace_events WHERE event_id = ?",
            (event.идентификатор,),
        ).fetchone()[0]
    assert available_at == 0
    (claim,) = migrated.забрать_события(1, источник="Playerok")
    assert claim.идентификатор == event.идентификатор


def test_inbox_lease_expires_and_reclaim_fences_previous_claim(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3", clock=lambda: now[0])
    event = _event(source="Playerok", event_id="lease-event", key="lease-key")
    assert store.принять_событие(event)

    (first_claim,) = store.забрать_события(1, источник="Playerok", lease_seconds=10)
    assert first_claim == event
    assert first_claim.claim_token
    assert store.восстановить_прерванные_события() == 0
    assert store.забрать_события(1, источник="Playerok") == ()

    now[0] = 105.0
    assert store.продлить_аренду("Playerok", "lease-event", "wrong-token", lease_seconds=10) is False
    assert store.продлить_аренду("Playerok", "lease-event", first_claim.claim_token, lease_seconds=10)
    now[0] = 114.0
    assert store.восстановить_прерванные_события() == 0
    now[0] = 115.0
    assert store.восстановить_прерванные_события() == 1

    (second_claim,) = store.забрать_события(1, источник="Playerok")
    assert second_claim.claim_token != first_claim.claim_token


def test_snapshot_manual_review_state_is_a_safety_lock(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    review = Заказ("Playerok", "deal-1", "cards", 1,
                   СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА, "Playerok:deal-1")
    assert store.сохранить_снимок_заказа(review, ожидаемая_ревизия=None) is True
    with pytest.raises(КонфликтРезервирования, match="ручной проверки"):
        store.сохранить_снимок_заказа(
            Заказ("Playerok", "deal-1", "cards", 1,
                  СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1"),
            ожидаемая_ревизия=1,
        )


def test_snapshot_cancellation_can_only_advance_to_refund_or_remain_terminal(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    cancelled = Заказ("Playerok", "deal-1", "cards", 1,
                      СостояниеЗаказа.ОТМЕНЁН, "Playerok:deal-1")
    assert store.сохранить_снимок_заказа(cancelled, ожидаемая_ревизия=None) is True
    refunded = Заказ("Playerok", "deal-1", "cards", 1,
                     СостояниеЗаказа.ВОЗВРАТ, "Playerok:deal-1")
    assert store.сохранить_снимок_заказа(refunded, ожидаемая_ревизия=1) is True
    with pytest.raises(КонфликтРезервирования, match="Терминальный"):
        store.сохранить_снимок_заказа(cancelled, ожидаемая_ревизия=2)


def test_snapshot_rejects_skipped_nonmonotone_transition_without_revision_change(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    paid = Заказ("Playerok", "deal-1", "cards", 1,
                 СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    completed = Заказ("Playerok", "deal-1", "cards", 1,
                      СостояниеЗаказа.ЗАВЕРШЁН, "Playerok:deal-1")
    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=None)
    assert store.сохранить_снимок_заказа(completed, ожидаемая_ревизия=1) is False
    snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    assert snapshot is not None
    assert snapshot.заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert snapshot.ревизия == 1


def test_snapshot_accepts_marketplace_confirmation_after_paid_or_payment_pending(tmp_path):
    for order_id, initial_state in (
        ("paid-confirmed", СостояниеЗаказа.ОПЛАЧЕН),
        ("pending-confirmed", СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ),
    ):
        store = SQLiteТорговоеХранилище(tmp_path / f"{order_id}.sqlite3")
        initial = Заказ("Playerok", order_id, "cards", 1, initial_state, f"Playerok:{order_id}")
        completed = Заказ(
            "Playerok", order_id, "cards", 1, СостояниеЗаказа.ЗАВЕРШЁН, f"Playerok:{order_id}",
        )
        event = нормализовать_playerok_событие({
            "deal_id": order_id, "event_type": "DEAL_CONFIRMED", "status": "confirmed",
        })
        assert event is not None
        assert store.сохранить_снимок_заказа(initial, ожидаемая_ревизия=None)
        store.принять_событие(event)
        (claim,) = store.забрать_события(1, источник="Playerok")
        assert store.сохранить_снимок_и_применить_playerok_событие(
            claim, completed, ожидаемая_ревизия=1, принимать_оплаченные_заказы=True,
        ) is True
        snapshot = store.получить_снимок_заказа("Playerok", order_id)
        assert snapshot.заказ.состояние is СостояниеЗаказа.ЗАВЕРШЁН
        assert snapshot.ревизия == 2


def _event(source="FunPay", event_id="event-1", kind="paid", key="key-1", order_id="order-1"):
    return ТорговоеСобытие(source, event_id, kind, key, order_id)


def test_event_inbox_deduplicates_exact_replay(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    event = _event()

    assert store.принять_событие(event) is True
    assert store.принять_событие(event) is False
    assert store.забрать_события() == (event,)


def test_conflicting_duplicate_event_is_rejected(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.принять_событие(_event())

    with pytest.raises(КонфликтРезервирования, match="события"):
        store.принять_событие(_event(kind="refunded"))


def test_event_identity_is_scoped_by_source(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    funpay = _event(source="FunPay", event_id="same-id", key="fp-key")
    playerok = _event(source="Playerok", event_id="same-id", key="po-key")

    assert store.принять_событие(funpay) is True
    assert store.принять_событие(playerok) is True
    assert store.забрать_события(2) == (funpay, playerok)


def test_event_inbox_claims_fifo_and_acknowledges_only_claimed_events(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    first, second = _event(event_id="e1", key="k1"), _event(event_id="e2", key="k2")
    store.принять_событие(first)
    store.принять_событие(second)

    (first_claim,) = store.забрать_события(1)
    assert first_claim == first
    assert store.завершить_событие("FunPay", "e1", claim_token=first_claim.claim_token) is True
    assert store.завершить_событие("FunPay", "e1", claim_token=first_claim.claim_token) is False
    assert store.завершить_событие("FunPay", "e2", claim_token="no-claim") is False
    (second_claim,) = store.забрать_события(10)
    assert second_claim == second
    assert store.завершить_событие("FunPay", "e2", claim_token=second_claim.claim_token) is True


def test_stale_claim_token_cannot_ack_after_expiry_and_reclaim(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3", clock=lambda: now[0])
    event = _event(event_id="fenced", key="fenced-key")
    store.принять_событие(event)
    with pytest.raises(TypeError):
        store.завершить_событие("FunPay", "fenced")

    (first,) = store.забрать_события(1, lease_seconds=5)
    assert store.завершить_событие("FunPay", "fenced", claim_token="wrong-token") is False
    now[0] = 105.0
    assert store.завершить_событие("FunPay", "fenced", claim_token=first.claim_token) is False
    assert store.восстановить_прерванные_события() == 1
    (second,) = store.забрать_события()
    assert second.claim_token != first.claim_token
    assert store.завершить_событие("FunPay", "fenced", claim_token=first.claim_token) is False
    assert store.завершить_событие("FunPay", "fenced", claim_token=second.claim_token) is True


def test_ack_checks_lease_after_waiting_for_sqlite_write_lock(tmp_path):
    path = tmp_path / "trading.sqlite3"
    now = [100.0]
    clock_called = threading.Event()

    def clock():
        clock_called.set()
        return now[0]

    store = SQLiteТорговоеХранилище(path, clock=clock)
    event = _event(event_id="lock-expiry", key="lock-expiry-key")
    store.принять_событие(event)
    (claim,) = store.забрать_события(1, lease_seconds=5)
    clock_called.clear()
    blocker = sqlite3.connect(path, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    result = []
    worker = threading.Thread(target=lambda: result.append(
        store.завершить_событие("FunPay", event.идентификатор, claim_token=claim.claim_token)
    ))
    worker.start()
    try:
        assert not clock_called.wait(0.2)
        now[0] = 106.0
    finally:
        blocker.commit()
        blocker.close()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert result == [False]
    with sqlite3.connect(path) as connection:
        state = connection.execute(
            "SELECT state FROM marketplace_events WHERE source = ? AND event_id = ?",
            ("FunPay", event.идентификатор),
        ).fetchone()[0]
    assert state == "processing"


def test_defer_and_manual_review_require_current_claim_token(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    event = _event(event_id="transition", key="transition-key")
    store.принять_событие(event)
    (first,) = store.забрать_события()
    assert store.отложить_событие("FunPay", "transition", claim_token="wrong-token") is False
    assert store.отложить_событие("FunPay", "transition", claim_token=first.claim_token) is True
    (second,) = store.забрать_события()
    assert store.отправить_событие_на_проверку(
        "FunPay", "transition", claim_token=first.claim_token,
    ) is False
    assert store.отправить_событие_на_проверку(
        "FunPay", "transition", claim_token=second.claim_token,
    ) is True


def test_event_can_be_sent_to_manual_review_only_while_processing(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    event = _event()
    store.принять_событие(event)
    with pytest.raises(TypeError):
        store.отправить_событие_на_проверку("FunPay", "event-1")
    (claim,) = store.забрать_события()
    assert claim == event
    assert store.отправить_событие_на_проверку(
        "FunPay", "event-1", claim_token=claim.claim_token,
    ) is True
    assert store.забрать_события() == ()


def test_event_can_be_deferred_after_temporary_insufficient_inventory(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    event = _event()
    store.принять_событие(event)
    (first_claim,) = store.забрать_события()
    assert first_claim == event
    assert store.отложить_событие("FunPay", "event-1", claim_token=first_claim.claim_token) is True
    assert store.отложить_событие("FunPay", "event-1", claim_token=first_claim.claim_token) is False
    (second_claim,) = store.забрать_события()
    assert second_claim == event
    with sqlite3.connect(path) as connection:
        attempts = connection.execute(
            "SELECT attempt_count FROM marketplace_events WHERE source = 'FunPay' AND event_id = 'event-1'"
        ).fetchone()[0]
    assert attempts == 2


def test_interrupted_events_return_to_pending_after_restart(tmp_path):
    path = tmp_path / "trading.sqlite3"
    now = [0.0]
    store = SQLiteТорговоеХранилище(path, clock=lambda: now[0])
    first, second = _event(event_id="e1", key="k1"), _event(event_id="e2", key="k2")
    store.принять_событие(first)
    store.принять_событие(second)
    claims = store.забрать_события(2)
    first_claim = next(claim for claim in claims if claim.идентификатор == "e1")
    store.завершить_событие("FunPay", "e1", claim_token=first_claim.claim_token)

    restarted = SQLiteТорговоеХранилище(path, clock=lambda: now[0])
    now[0] = 61.0
    assert restarted.восстановить_прерванные_события() == 1
    assert restarted.восстановить_прерванные_события() == 0
    (recovered_claim,) = restarted.забрать_события()
    assert recovered_claim == second


def test_concurrent_claims_do_not_return_same_event(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    events = (_event(event_id="e1", key="k1"), _event(event_id="e2", key="k2"))
    for event in events:
        store.принять_событие(event)

    with ThreadPoolExecutor(max_workers=2) as executor:
        claimed = list(executor.map(lambda _: store.забрать_события(1), range(2)))

    assert {batch[0] for batch in claimed} == set(events)
    assert all(len(batch) == 1 for batch in claimed)


def _claim_in_process(database_path, barrier, result_queue):
    store = SQLiteТорговоеХранилище(database_path)
    barrier.wait(timeout=10)
    events = store.забрать_события(1)
    result_queue.put((events[0].идентификатор, events[0].claim_token))


def test_separate_processes_claim_distinct_events_from_same_sqlite_file(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    events = (_event(event_id="process-1", key="process-key-1"),
              _event(event_id="process-2", key="process-key-2"))
    for event in events:
        store.принять_событие(event)

    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    result_queue = context.Queue()
    workers = [context.Process(target=_claim_in_process, args=(str(path), barrier, result_queue))
               for _ in range(2)]
    for worker in workers:
        worker.start()
    results = [result_queue.get(timeout=20) for _ in workers]
    for worker in workers:
        worker.join(timeout=10)

    assert all(worker.exitcode == 0 for worker in workers)
    assert {event_id for event_id, _ in results} == {"process-1", "process-2"}
    assert len({token for _, token in results}) == 2


def _оплаченный_резерв(store, order_id="delivery-order"):
    store.добавить_единицы("steam-set", ["delivery-unit"])
    order = заказ(order_id)
    reserve = store.создать(order, 1)
    return order, reserve


def test_delivery_attempt_is_created_once_and_requires_same_idempotency_key(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    order, reserve = _оплаченный_резерв(store)

    attempt, should_send = store.начать_выдачу(order, reserve.идентификатор, "delivery:delivery-order")
    repeated, should_send_again = store.начать_выдачу(order, reserve.идентификатор, "delivery:delivery-order")

    assert attempt.состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
    assert repeated == attempt
    assert should_send is True
    assert should_send_again is False
    with pytest.raises(КонфликтРезервирования):
        store.начать_выдачу(order, reserve.идентификатор, "different-key")


def test_confirmed_delivery_consumes_stock_and_is_idempotent(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    order, reserve = _оплаченный_резерв(store)
    attempt, _ = store.начать_выдачу(order, reserve.идентификатор, "delivery:delivery-order")
    delivered = Выдача(
        attempt.идентификатор,
        attempt.заказ_id,
        attempt.резерв_id,
        attempt.ключ_идемпотентности,
        СостояниеВыдачи.ВЫПОЛНЕНА,
    )

    assert store.зафиксировать_результат_выдачи(delivered) is True
    assert store.зафиксировать_результат_выдачи(delivered) is False
    assert store.получить_заказ("Тест", "delivery-order").состояние is СостояниеЗаказа.ВЫДАН
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.ИСПОЛЬЗОВАН
    assert store.свободные_единицы("steam-set") == ()
    assert store.проверить_целостность().здорово is True


def test_delivery_result_rolls_back_all_state_changes_on_inventory_mismatch(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order, reserve = _оплаченный_резерв(store)
    attempt, _ = store.начать_выдачу(order, reserve.идентификатор, "delivery:delivery-order")
    result = Выдача(
        attempt.идентификатор,
        attempt.заказ_id,
        attempt.резерв_id,
        attempt.ключ_идемпотентности,
        СостояниеВыдачи.ВЫПОЛНЕНА,
    )
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE inventory_units SET state = 'available' WHERE unit_id = 'delivery-unit'")

    with pytest.raises(ОшибкаТорговогоХранилища, match="расходится"):
        store.зафиксировать_результат_выдачи(result)

    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
    assert store.получить_заказ("Тест", "delivery-order").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН


@pytest.mark.parametrize(
    ("delivery_state", "order_state"),
    (
        (СостояниеВыдачи.НЕИЗВЕСТНО, СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА),
        (СостояниеВыдачи.ОШИБКА, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА),
        (СостояниеВыдачи.РУЧНАЯ_ПРОВЕРКА, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА),
    ),
)
def test_non_success_delivery_keeps_stock_locked_and_blocks_retry(tmp_path, delivery_state, order_state):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    order, reserve = _оплаченный_резерв(store)
    attempt, should_send = store.начать_выдачу(order, reserve.идентификатор, "delivery:delivery-order")
    result = Выдача(
        attempt.идентификатор,
        attempt.заказ_id,
        attempt.резерв_id,
        attempt.ключ_идемпотентности,
        delivery_state,
    )

    assert should_send is True
    assert store.зафиксировать_результат_выдачи(result) is True
    retry, should_send_again = store.начать_выдачу(order, reserve.идентификатор, "delivery:delivery-order")

    assert retry.состояние is delivery_state
    assert should_send_again is False
    assert store.получить_заказ("Тест", "delivery-order").состояние is order_state
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА
    assert store.свободные_единицы("steam-set") == ()
    assert store.проверить_целостность().здорово is True


def test_interrupted_delivery_is_recovered_as_unknown_and_never_retried(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order, reserve = _оплаченный_резерв(store)
    attempt, should_send = store.начать_выдачу(order, reserve.идентификатор, "delivery:delivery-order")
    assert should_send is True

    restarted = SQLiteТорговоеХранилище(path)
    assert restarted.восстановить_прерванные_выдачи() == 1
    assert restarted.восстановить_прерванные_выдачи() == 0
    recovered, should_send_after_restart = restarted.начать_выдачу(
        order, reserve.идентификатор, "delivery:delivery-order"
    )

    assert recovered.идентификатор == attempt.идентификатор
    assert recovered.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert should_send_after_restart is False
    assert restarted.получить_заказ("Тест", "delivery-order").состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert restarted.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА


def test_recovery_rolls_back_when_reserved_inventory_is_inconsistent(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order, reserve = _оплаченный_резерв(store)
    attempt, _ = store.начать_выдачу(order, reserve.идентификатор, "delivery:delivery-order")
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE inventory_units SET state = 'available' WHERE unit_id = 'delivery-unit'")

    with pytest.raises(ОшибкаТорговогоХранилища, match="расходится"):
        store.восстановить_прерванные_выдачи()

    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
    assert store.получить_заказ("Тест", "delivery-order").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН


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


def test_supplier_stock_receipt_is_idempotent_after_reopen(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)

    assert store.зачислить_поступление(
        "supplier-purchase-0001", "steam-set", ["supplier-unit-1", "supplier-unit-2"],
    ) is True
    assert store.свободные_единицы("steam-set") == (
        "supplier-unit-1", "supplier-unit-2",
    )

    reopened = SQLiteТорговоеХранилище(path)
    assert reopened.зачислить_поступление(
        "supplier-purchase-0001", "steam-set", ["supplier-unit-2", "supplier-unit-1"],
    ) is False
    assert reopened.свободные_единицы("steam-set") == (
        "supplier-unit-1", "supplier-unit-2",
    )
    assert reopened.аудит_заказа("supplier", "supplier-purchase-0001") == (
        "supplier_stock_received",
    )
    assert reopened.проверить_целостность().здорово is True




def test_supplier_stock_receipt_rejects_changed_identity_without_mutation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.зачислить_поступление("supplier-purchase-0001", "steam-set", ["supplier-unit-1"])

    with pytest.raises(КонфликтРезервирования):
        store.зачислить_поступление(
            "supplier-purchase-0001", "other-product", ["supplier-unit-1"],
        )
    with pytest.raises(КонфликтРезервирования):
        store.зачислить_поступление(
            "supplier-purchase-0001", "steam-set", ["different-unit"],
        )

    assert store.свободные_единицы("steam-set") == ("supplier-unit-1",)
    assert store.свободные_единицы("other-product") == ()




def test_supplier_stock_receipt_rolls_back_receipt_when_unit_already_exists(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["already-present"])

    with pytest.raises(КонфликтРезервирования):
        store.зачислить_поступление(
            "supplier-purchase-0001", "steam-set", ["new-unit", "already-present"],
        )

    assert store.свободные_единицы("steam-set") == ("already-present",)
    assert store.зачислить_поступление(
        "supplier-purchase-0001", "steam-set", ["new-unit"],
    ) is True
    assert store.свободные_единицы("steam-set") == ("already-present", "new-unit")


def test_integrity_check_detects_missing_supplier_stock_receipt_table(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_stock_receipts")

    report = store.проверить_целостность()

    assert report.здорово is False
    assert "отсутствует таблица квитанций поступлений" in report.ошибки
