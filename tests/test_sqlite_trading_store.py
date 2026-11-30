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

    assert first.версия_схемы() == second.версия_схемы() == 3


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
        connection.execute("DROP TABLE marketplace_events")
        connection.execute("DROP TABLE delivery_attempts")
        connection.execute("PRAGMA user_version = 1")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 3
    assert migrated.получить_резерв(reserve.идентификатор) == reserve
    assert migrated.свободные_единицы("steam-set") == ("asset-2",)
    assert migrated.проверить_целостность().здорово is True


def test_v2_schema_migrates_to_v3_without_losing_reservation(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", ["asset-1"])
    reserve = store.создать(заказ("v2-order"), 1)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE marketplace_events")
        connection.execute("PRAGMA user_version = 2")

    migrated = SQLiteТорговоеХранилище(path)

    assert migrated.версия_схемы() == 3
    assert migrated.получить_резерв(reserve.идентификатор) == reserve
    assert migrated.проверить_целостность().здорово is True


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

    assert store.забрать_события(1) == (first,)
    assert store.завершить_событие("FunPay", "e1") is True
    assert store.завершить_событие("FunPay", "e1") is False
    with pytest.raises(КонфликтРезервирования, match="состояния"):
        store.завершить_событие("FunPay", "e2")
    assert store.забрать_события(10) == (second,)
    assert store.завершить_событие("FunPay", "e2") is True


def test_event_can_be_sent_to_manual_review_only_while_processing(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    event = _event()
    store.принять_событие(event)
    with pytest.raises(КонфликтРезервирования, match="состояния"):
        store.отправить_событие_на_проверку("FunPay", "event-1")
    assert store.забрать_события() == (event,)
    assert store.отправить_событие_на_проверку("FunPay", "event-1") is True
    assert store.забрать_события() == ()


def test_event_can_be_deferred_after_temporary_insufficient_inventory(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    event = _event()
    store.принять_событие(event)
    assert store.забрать_события() == (event,)
    assert store.отложить_событие("FunPay", "event-1") is True
    assert store.отложить_событие("FunPay", "event-1") is False
    assert store.забрать_события() == (event,)
    with sqlite3.connect(path) as connection:
        attempts = connection.execute(
            "SELECT attempt_count FROM marketplace_events WHERE source = 'FunPay' AND event_id = 'event-1'"
        ).fetchone()[0]
    assert attempts == 2


def test_interrupted_events_return_to_pending_after_restart(tmp_path):
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    first, second = _event(event_id="e1", key="k1"), _event(event_id="e2", key="k2")
    store.принять_событие(first)
    store.принять_событие(second)
    store.забрать_события(2)
    store.завершить_событие("FunPay", "e1")

    restarted = SQLiteТорговоеХранилище(path)
    assert restarted.восстановить_прерванные_события() == 1
    assert restarted.восстановить_прерванные_события() == 0
    assert restarted.забрать_события() == (second,)


def test_concurrent_claims_do_not_return_same_event(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3")
    events = (_event(event_id="e1", key="k1"), _event(event_id="e2", key="k2"))
    for event in events:
        store.принять_событие(event)

    with ThreadPoolExecutor(max_workers=2) as executor:
        claimed = list(executor.map(lambda _: store.забрать_события(1), range(2)))

    assert {batch[0] for batch in claimed} == set(events)
    assert all(len(batch) == 1 for batch in claimed)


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
