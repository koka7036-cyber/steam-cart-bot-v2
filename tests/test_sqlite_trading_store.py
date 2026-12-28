"""Проверки изолированного SQLite-репозитория торгового ядра."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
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


def test_release_rolls_back_if_reserved_units_do_not_match_reservation(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-1", "asset-2"])
    reserve = store.зарезервировать(заказ("order-1", quantity=2), "reserve-1", 2)
    with sqlite3.connect(path) as connection:
        connection.execute(
            """UPDATE inventory_units SET state = 'available', reservation_id = NULL,
                   order_platform = NULL, order_id = NULL WHERE unit_id = 'asset-2'"""
        )

    with pytest.raises(ОшибкаТорговогоХранилища, match="не совпадает с резервом"):
        store.освободить_резерв(
            reserve.идентификатор,
            подтверждённое_состояние=СостояниеЗаказа.ОТМЕНЁН,
        )

    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.СОЗДАН
    assert store.получить_заказ("Тест", "order-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert store.свободные_единицы("steam-set") == ("asset-2",)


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

    assert first.версия_схемы() == second.версия_схемы() == 12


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

    assert migrated.версия_схемы() == 12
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


def test_stale_store_instance_refuses_transactions_after_schema_version_changes(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-before-change"])
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 9")

    with pytest.raises(ОшибкаТорговогоХранилища, match="Версия схемы изменилась"):
        store.добавить_единицы("steam-set", ["asset-after-change"])

    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT unit_id FROM inventory_units ORDER BY unit_id").fetchall() == [
            ("asset-before-change",)
        ]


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

    assert migrated.версия_схемы() == 12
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

    assert migrated.версия_схемы() == 12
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
    assert migrated.версия_схемы() == 12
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

    assert migrated.версия_схемы() == 12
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


@pytest.mark.parametrize(
    ("previous_state", "new_state", "expected"),
    (
        (СостояниеЗаказа.ОПЛАЧЕН, СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА, True),
        (СостояниеЗаказа.ВЫДАЁТСЯ, СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА, True),
        (СостояниеЗаказа.ОПЛАЧЕН, СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА, False),
    ),
)
def test_snapshot_allows_only_valid_safety_state_transitions(
    tmp_path, previous_state, new_state, expected,
):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    current = Заказ("FunPay", "order-safety", "cards", 1, previous_state, "FunPay:order-safety")
    updated = Заказ("FunPay", "order-safety", "cards", 1, new_state, "FunPay:order-safety")

    assert store.сохранить_снимок_заказа(current, ожидаемая_ревизия=None)
    assert store.сохранить_снимок_заказа(updated, ожидаемая_ревизия=1) is expected
    snapshot = store.получить_снимок_заказа("FunPay", "order-safety")
    assert snapshot is not None
    assert snapshot.заказ.состояние is (new_state if expected else previous_state)
    assert snapshot.ревизия == (2 if expected else 1)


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


def _reserve_in_process(database_path, barrier, result_queue, order_id):
    store = SQLiteТорговоеХранилище(database_path)
    barrier.wait(timeout=20)
    try:
        reservation = store.зарезервировать(заказ(order_id), f"reserve-{order_id}", 1)
    except НедостаточноЕдиниц:
        result_queue.put((order_id, "insufficient", ()))
    else:
        result_queue.put((order_id, "reserved", reservation.единицы))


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


def test_separate_processes_cannot_reserve_the_same_last_unit(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-last"])

    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2)
    result_queue = context.Queue()
    workers = [
        context.Process(
            target=_reserve_in_process,
            args=(str(path), barrier, result_queue, f"process-order-{index}"),
        )
        for index in range(2)
    ]
    for worker in workers:
        worker.start()
    try:
        results = [result_queue.get(timeout=30) for _ in workers]
    finally:
        for worker in workers:
            worker.join(timeout=20)
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)

    assert all(worker.exitcode == 0 for worker in workers)
    assert sorted(result for _, result, _ in results) == ["insufficient", "reserved"]
    assert [units for _, result, units in results if result == "reserved"] == [("asset-last",)]

    reopened = SQLiteТорговоеХранилище(path)
    assert reopened.свободные_единицы("steam-set") == ()
    assert reopened.проверить_целостность().здорово


def _оплаченный_резерв(store, order_id="delivery-order"):
    store.добавить_единицы("steam-set", ["delivery-unit"])
    order = заказ(order_id)
    reserve = store.создать(order, 1)
    return order, reserve


def test_steam_dispatch_claim_is_atomic_and_survives_restart(tmp_path):
    path = tmp_path / "dispatch.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order, reserve = _оплаченный_резерв(store)
    attempt, _ = store.начать_выдачу(order, reserve.идентификатор, "steam-dispatch")
    assert not store.заявить_отправку_steam(replace(attempt, ключ_идемпотентности="other"))
    assert not store.заявить_отправку_steam(replace(attempt, состояние=СостояниеВыдачи.НЕИЗВЕСТНО))
    barrier = threading.Barrier(8)

    def claim(_):
        barrier.wait(timeout=10)
        return store.заявить_отправку_steam(attempt)

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(claim, range(8)))
    assert results.count(True) == 1
    assert not SQLiteТорговоеХранилище(path).заявить_отправку_steam(attempt)
    assert store.аудит_заказа(order.площадка, order.идентификатор).count("steam_dispatch_claimed") == 1


def test_v11_migration_blocks_dispatch_for_existing_attempts(tmp_path):
    path = tmp_path / "legacy-dispatch.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order, reserve = _оплаченный_резерв(store)
    attempt, _ = store.начать_выдачу(order, reserve.идентификатор, "legacy-dispatch")
    with sqlite3.connect(path) as connection:
        connection.execute("ALTER TABLE delivery_attempts DROP COLUMN steam_dispatch_claimed")
        connection.execute("PRAGMA user_version = 11")
    migrated = SQLiteТорговоеХранилище(path)
    assert migrated.версия_схемы() == 12
    assert migrated.получить_выдачу(attempt.идентификатор) == attempt
    assert not migrated.заявить_отправку_steam(attempt)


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


def test_external_delivery_reference_is_durable_and_exact_retry_is_idempotent(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order, reserve = _оплаченный_резерв(store, "external-reference-order")
    attempt, should_send = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:external-reference-order",
    )

    attached = store.привязать_внешнюю_ссылку(
        attempt.идентификатор, "steam_trade_offer", "1234567890",
    )
    repeated = store.привязать_внешнюю_ссылку(
        attempt.идентификатор, "steam_trade_offer", "1234567890",
    )

    persisted = store.получить_выдачу(attempt.идентификатор)
    looked_up = store.получить_выдачу_по_внешней_ссылке(
        "steam_trade_offer", "1234567890",
    )
    assert should_send is True
    assert attached is True
    assert repeated is False
    assert persisted.внешний_провайдер == "steam_trade_offer"
    assert persisted.внешняя_ссылка == "1234567890"
    assert looked_up == persisted
    with sqlite3.connect(path) as connection:
        audit_details = connection.execute(
            "SELECT details_json FROM audit_log WHERE action = 'delivery_external_reference_attached'"
        ).fetchone()[0]
    assert "steam_trade_offer" not in audit_details
    assert "1234567890" not in audit_details


def test_external_delivery_reference_cannot_be_replaced_or_shared(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    store.добавить_единицы("steam-set", ["external-unit-first", "external-unit-second"])
    first_order = заказ("external-first")
    second_order = заказ("external-second")
    first_reserve = store.создать(first_order, 1)
    second_reserve = store.создать(second_order, 1)
    first_attempt, _ = store.начать_выдачу(
        first_order, first_reserve.идентификатор, "delivery:external-first",
    )
    second_attempt, _ = store.начать_выдачу(
        second_order, second_reserve.идентификатор, "delivery:external-second",
    )
    store.привязать_внешнюю_ссылку(
        first_attempt.идентификатор, "steam_trade_offer", "9876543210",
    )

    with pytest.raises(КонфликтРезервирования):
        store.привязать_внешнюю_ссылку(
            first_attempt.идентификатор, "steam_trade_offer", "9876543211",
        )
    with pytest.raises(КонфликтРезервирования):
        store.привязать_внешнюю_ссылку(
            second_attempt.идентификатор, "steam_trade_offer", "9876543210",
        )

    assert store.получить_выдачу(first_attempt.идентификатор).внешняя_ссылка == "9876543210"
    assert store.получить_выдачу(second_attempt.идентификатор).внешняя_ссылка == ""
    assert store.получить_выдачу_по_внешней_ссылке(
        "steam_trade_offer", "9876543211",
    ) is None


def test_external_delivery_reference_survives_recovery_and_store_restart(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order, reserve = _оплаченный_резерв(store, "external-recovery")
    attempt, _ = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:external-recovery",
    )
    store.привязать_внешнюю_ссылку(
        attempt.идентификатор, "steam_trade_offer", "1234509876",
    )

    restarted = SQLiteТорговоеХранилище(path)
    assert restarted.восстановить_прерванные_выдачи() == 1
    recovered = restarted.получить_выдачу(attempt.идентификатор)
    found = restarted.получить_выдачу_по_внешней_ссылке(
        "steam_trade_offer", "1234509876",
    )

    assert recovered.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert recovered.внешняя_ссылка == "1234509876"
    assert found == recovered


def test_external_delivery_reference_requires_unresolved_attempt(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    order, reserve = _оплаченный_резерв(store, "external-failed")
    attempt, _ = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:external-failed",
    )
    failed = Выдача(
        attempt.идентификатор,
        attempt.заказ_id,
        attempt.резерв_id,
        attempt.ключ_идемпотентности,
        СостояниеВыдачи.ОШИБКА,
    )
    store.зафиксировать_результат_выдачи(failed)

    with pytest.raises(КонфликтРезервирования):
        store.привязать_внешнюю_ссылку(
            attempt.идентификатор, "steam_trade_offer", "1234509876",
        )

    assert store.получить_выдачу(attempt.идентификатор).внешняя_ссылка == ""


def test_manual_external_reconciliation_confirms_delivery_and_is_idempotent(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    unit_ids = tuple(f"manual-reconcile-card-{index}" for index in range(5))
    store.добавить_единицы("steam-set", unit_ids)
    order = заказ("manual-reconcile-delivered")
    reserve = store.зарезервировать_точные_единицы(
        order, "manual-reconcile-reserve", unit_ids,
    )
    attempt, _ = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:manual-reconcile-delivered",
    )
    store.привязать_внешнюю_ссылку(
        attempt.идентификатор, "steam_trade_offer", "1234567001",
    )
    assert store.восстановить_прерванные_выдачи() == 1

    reconciled = store.сверить_внешнюю_выдачу(
        attempt.идентификатор, "steam_trade_offer", "1234567001", СостояниеВыдачи.ВЫПОЛНЕНА,
        operator_id=42, evidence_source="steam_history",
    )
    repeated = store.сверить_внешнюю_выдачу(
        attempt.идентификатор, "steam_trade_offer", "1234567001", СостояниеВыдачи.ВЫПОЛНЕНА,
        operator_id=42, evidence_source="steam_history",
    )

    assert reconciled is True
    assert repeated is False
    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.ВЫПОЛНЕНА
    assert store.получить_выдачу(attempt.идентификатор).внешняя_ссылка == "1234567001"
    assert store.получить_заказ(order.площадка, order.идентификатор).состояние is СостояниеЗаказа.ВЫДАН
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.ИСПОЛЬЗОВАН
    assert store.свободные_единицы(order.товар_id) == ()
    assert store.проверить_целостность().здорово is True
    with sqlite3.connect(tmp_path / "trading.sqlite3") as connection:
        details = connection.execute(
            "SELECT details_json FROM audit_log WHERE action = 'delivery_reconciled_confirmed'"
        ).fetchone()[0]
    assert "steam_trade_offer" not in details
    assert "1234567001" not in details


def test_manual_external_reconciliation_failure_keeps_stock_locked(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    order, reserve = _оплаченный_резерв(store, "manual-reconcile-failed")
    attempt, _ = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:manual-reconcile-failed",
    )
    store.привязать_внешнюю_ссылку(
        attempt.идентификатор, "steam_trade_offer", "1234567002",
    )
    store.восстановить_прерванные_выдачи()

    assert store.сверить_внешнюю_выдачу(
        attempt.идентификатор, "steam_trade_offer", "1234567002", СостояниеВыдачи.ОШИБКА,
        operator_id=42, evidence_source="steam_history",
    ) is True
    retry, should_send = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:manual-reconcile-failed",
    )

    assert retry.состояние is СостояниеВыдачи.ОШИБКА
    assert should_send is False
    assert store.получить_заказ(order.площадка, order.идентификатор).состояние is СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА
    assert store.свободные_единицы(order.товар_id) == ()
    assert store.проверить_целостность().здорово is True


@pytest.mark.parametrize(
    ("provider", "reference", "state"),
    (
        ("other_provider", "1234567003", СостояниеВыдачи.ВЫПОЛНЕНА),
        ("steam_trade_offer", "wrong-reference", СостояниеВыдачи.ВЫПОЛНЕНА),
        ("steam_trade_offer", "1234567003", СостояниеВыдачи.НЕИЗВЕСТНО),
        ("steam_trade_offer", "1234567003", СостояниеВыдачи.РУЧНАЯ_ПРОВЕРКА),
    ),
)
def test_manual_external_reconciliation_rejects_mismatch_and_unresolved_states(
    tmp_path, provider, reference, state,
):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    order, reserve = _оплаченный_резерв(store, "manual-reconcile-invalid")
    attempt, _ = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:manual-reconcile-invalid",
    )
    store.привязать_внешнюю_ссылку(
        attempt.идентификатор, "steam_trade_offer", "1234567003",
    )
    store.восстановить_прерванные_выдачи()

    with pytest.raises((КонфликтРезервирования, ValueError)):
        store.сверить_внешнюю_выдачу(
            attempt.идентификатор, provider, reference, state,
            operator_id=42, evidence_source="steam_history",
        )

    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert store.получить_заказ(order.площадка, order.идентификатор).состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА


def test_manual_external_reconciliation_only_accepts_unknown_attempt(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    order, reserve = _оплаченный_резерв(store, "manual-reconcile-sending")
    attempt, _ = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:manual-reconcile-sending",
    )
    store.привязать_внешнюю_ссылку(
        attempt.идентификатор, "steam_trade_offer", "1234567004",
    )

    with pytest.raises(КонфликтРезервирования):
        store.сверить_внешнюю_выдачу(
            attempt.идентификатор, "steam_trade_offer", "1234567004", СостояниеВыдачи.ВЫПОЛНЕНА,
            operator_id=42, evidence_source="steam_history",
        )

    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
    assert store.получить_заказ(order.площадка, order.идентификатор).состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН


def test_manual_external_reconciliation_rolls_back_on_partial_unit_mismatch(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    unit_ids = tuple(f"manual-reconcile-rollback-{index}" for index in range(5))
    store.добавить_единицы("steam-set", unit_ids)
    order = заказ("manual-reconcile-rollback")
    reserve = store.зарезервировать_точные_единицы(order, "manual-reconcile-rollback-reserve", unit_ids)
    attempt, _ = store.начать_выдачу(order, reserve.идентификатор, "delivery:manual-reconcile-rollback")
    store.привязать_внешнюю_ссылку(attempt.идентификатор, "steam_trade_offer", "1234567005")
    store.восстановить_прерванные_выдачи()
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE inventory_units SET state = 'available' WHERE unit_id = ?", (unit_ids[0],)
        )

    with pytest.raises(ОшибкаТорговогоХранилища, match="физического резерва"):
        store.сверить_внешнюю_выдачу(
            attempt.идентификатор, "steam_trade_offer", "1234567005", СостояниеВыдачи.ВЫПОЛНЕНА,
            operator_id=42, evidence_source="steam_history",
        )

    assert store.получить_выдачу(attempt.идентификатор).состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert store.получить_заказ(order.площадка, order.идентификатор).состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert store.получить_резерв(reserve.идентификатор).состояние is СостояниеРезерва.РУЧНАЯ_ПРОВЕРКА
    with sqlite3.connect(path) as connection:
        unit_states = dict(connection.execute(
            "SELECT unit_id, state FROM inventory_units WHERE reservation_id = ?",
            (reserve.идентификатор,),
        ))
    assert unit_states[unit_ids[0]] == "available"
    assert all(unit_states[unit_id] == "manual_review" for unit_id in unit_ids[1:])


def test_v10_delivery_attempt_migrates_without_losing_state_or_identity(tmp_path):
    path = tmp_path / "schema-v10.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    order, reserve = _оплаченный_резерв(store, "external-v10")
    attempt, _ = store.начать_выдачу(
        order, reserve.идентификатор, "delivery:external-v10",
    )
    with sqlite3.connect(path) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(delivery_attempts)")
        }
        if "external_provider" in columns:
            connection.execute("DROP INDEX delivery_external_reference_unique")
            connection.execute("ALTER TABLE delivery_attempts DROP COLUMN external_reference")
            connection.execute("ALTER TABLE delivery_attempts DROP COLUMN external_provider")
        connection.execute("PRAGMA user_version = 10")

    migrated = SQLiteТорговоеХранилище(path)
    persisted = migrated.получить_выдачу(attempt.идентификатор)

    assert migrated.версия_схемы() == 12
    assert persisted.идентификатор == attempt.идентификатор
    assert persisted.состояние is СостояниеВыдачи.ВЫПОЛНЯЕТСЯ
    assert persisted.внешний_провайдер == ""
    assert persisted.внешняя_ссылка == ""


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

def test_read_only_store_never_creates_migrates_or_writes(tmp_path):
    path = tmp_path / "store.sqlite3"
    missing = tmp_path / "missing" / "store.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        SQLiteТорговоеХранилище(missing, только_чтение=True)
    assert not missing.parent.exists()
    with pytest.raises(ValueError):
        SQLiteТорговоеХранилище(":memory:", только_чтение=True)

    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("product", ["unit"])
    with sqlite3.connect(path) as db:
        before = tuple(db.iterdump())
    with SQLiteТорговоеХранилище(path, только_чтение=True) as reader:
        assert len(reader.свободные_единицы("product")) == 1
        with pytest.raises(ОшибкаТорговогоХранилища):
            reader.добавить_единицы("product", ["another"])
        db = reader._подключиться()
        try:
            db.execute("PRAGMA query_only = OFF")
            with pytest.raises(sqlite3.OperationalError):
                db.execute("DELETE FROM inventory_units")
        finally:
            db.close()
    with sqlite3.connect(path) as db:
        assert tuple(db.iterdump()) == before
        db.execute("PRAGMA user_version = 0")
    with pytest.raises(ОшибкаТорговогоХранилища):
        SQLiteТорговоеХранилище(path, только_чтение=True)
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 0
