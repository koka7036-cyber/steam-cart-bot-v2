"""Read-only reconciliation Playerok inbox against its existing ledger."""
import threading
import pytest
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_inbox_consumer import PlayerokInboxConsumer
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.sqlite_task_queue import SQLiteОчередьЗадач
from product_model import Product
from services.trading_core import Заказ, СостояниеЗаказа, ТорговоеСобытие

def _product(item_id="listing-1", sets=1):
    return Product("cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
                   "manual", "low", playerok_item_id=item_id,
                   playerok_sets_per_item=sets)

def _record(deal_id="deal-1", item_id="listing-1", sets=1, fulfillment="awaiting_trade_url"):
    return {
        "deal_id": deal_id, "item_id": item_id, "sets": sets,
        "platform_status": "paid", "fulfillment_status": fulfillment,
    }

def _queue(store, deal_id="deal-1", event_type="ITEM_PAID", status="paid"):
    event = нормализовать_playerok_событие({
        "deal_id": deal_id, "event_type": event_type, "status": status,
    })
    assert event is not None
    store.принять_событие(event)
    return event

def _consumer(store, records, products):
    return PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": records},
        загрузить_каталог=lambda: products,
    )

def test_consumer_reconciles_exact_listing_without_touching_orders_or_inventory(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    event = _queue(store)
    consumer = _consumer(store, {"deal-1": _record()}, (_product(),))

    result = consumer.обработать(1)

    assert (result.проверено, result.завершено, result.ручная_проверка, result.отложено) == (1, 1, 0, 0)
    assert result.заказы[0].товар_id == "cards-1"
    saved_snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    assert saved_snapshot.заказ == result.заказы[0]
    assert saved_snapshot.ревизия == 1
    assert store.получить_заказ("Playerok", "deal-1") is None
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert store.забрать_события() == ()
    assert store.завершить_событие(
        event.источник, event.идентификатор, claim_token="already-processed",
    ) is False

def test_consumer_can_explicitly_ingest_paid_order_without_reserving_or_delivering(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": _record()}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert result.завершено == 1
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert store.получить_выдачу_заказа("Playerok", "deal-1") is None
    assert store.свободные_единицы("cards-1") == ()

def test_consumer_does_not_ingest_core_order_when_snapshot_cas_loses_race(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)
    store.сохранить_снимок_и_применить_playerok_событие = lambda *_args, **_kwargs: False
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": _record()}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert (result.завершено, result.отложено) == (0, 1)
    assert store.получить_заказ("Playerok", "deal-1") is None

def test_stale_paid_consumer_cannot_write_after_refund_consumer_wins(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    paid = Заказ("Playerok", "deal-race", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-race")
    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=None)
    _queue(store, "deal-race", "ITEM_PAID", "paid")
    _queue(store, "deal-race", "DEAL_ROLLED_BACK", "rolled_back")

    read_snapshot = store.получить_снимок_заказа
    stale_read_finished = threading.Event()
    continue_stale_worker = threading.Event()

    def pause_after_paid_snapshot_read(platform, order_id):
        snapshot = read_snapshot(platform, order_id)
        if threading.current_thread().name == "paid-stale-worker":
            stale_read_finished.set()
            assert continue_stale_worker.wait(timeout=5)
        return snapshot

    store.получить_снимок_заказа = pause_after_paid_snapshot_read
    paid_consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-race": _record("deal-race")}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )
    refund_record = _record("deal-race", fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    refund_consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-race": refund_record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )
    result_holder = []

    def process_stale_paid():
        result_holder.append(paid_consumer.обработать(1))

    worker = threading.Thread(target=process_stale_paid, name="paid-stale-worker")
    worker.start()
    assert stale_read_finished.wait(timeout=5)
    refund_result = refund_consumer.обработать(1)
    continue_stale_worker.set()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert refund_result.завершено == 1
    assert (result_holder[0].завершено, result_holder[0].отложено) == (0, 1)
    assert store.получить_снимок_заказа("Playerok", "deal-race").заказ.состояние is СостояниеЗаказа.ВОЗВРАТ
    assert store.получить_заказ("Playerok", "deal-race") is None

def test_consumer_retries_idempotently_if_paid_order_write_fails_after_snapshot_cas(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)
    accept_order = store._принять_оплаченный_заказ_в_транзакции
    attempts = []

    def fail_once(connection, order):
        attempts.append(order)
        if len(attempts) == 1:
            raise OSError("synthetic operational order write failure")
        return accept_order(connection, order)

    store._принять_оплаченный_заказ_в_транзакции = fail_once
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": _record()}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    first = consumer.обработать(1)

    assert (first.завершено, first.отложено) == (0, 1)
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None
    assert store.получить_заказ("Playerok", "deal-1") is None

    second = consumer.обработать(1)

    assert second.завершено == 1
    assert store.получить_снимок_заказа("Playerok", "deal-1").ревизия == 1
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert len(attempts) == 2

def test_consumer_does_not_release_inventory_when_snapshot_cas_loses_race(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ["unit-1"])
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    reserve = store.зарезервировать(paid, "reserve-1", 1)
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    record = _record("deal-1", fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    store.сохранить_снимок_и_применить_playerok_событие = lambda *_args, **_kwargs: False
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert (result.завершено, result.отложено) == (0, 1)
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "reserved"
    assert store.свободные_единицы("cards-1") == ()

def test_problem_receipt_cannot_release_reservation_from_newer_rollback_ledger(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ["unit-1"])
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    reserve = store.зарезервировать(paid, "reserve-1", 1)
    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=None)
    _queue(store, event_type="DEAL_HAS_PROBLEM", status="problem")
    record = _record("deal-1", fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "reserved"
    assert store.свободные_единицы("cards-1") == ()
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН

def test_rollback_does_not_release_reservation_for_different_catalog_product(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("different-card", ["unit-other"])
    other_order = Заказ(
        "Playerok", "deal-1", "different-card", 1,
        СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1",
    )
    reserve = store.зарезервировать(other_order, "reserve-other", 1)
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    record = _record("deal-1", fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "reserved"
    assert store.свободные_единицы("different-card") == ()
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None

def test_consumer_retries_rollback_release_after_snapshot_was_saved(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ["unit-1"])
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    reserve = store.зарезервировать(paid, "reserve-1", 1)
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    record = _record("deal-1", fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    release_reservation = store._освободить_резерв_в_транзакции
    attempts = []

    def fail_once(connection, reservation_id, *args):
        attempts.append(reservation_id)
        if len(attempts) == 1:
            raise OSError("synthetic reservation release failure")
        return release_reservation(connection, reservation_id, *args)

    store._освободить_резерв_в_транзакции = fail_once
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    first = consumer.обработать(1)

    assert (first.завершено, first.отложено) == (0, 1)
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "reserved"

    second = consumer.обработать(1)

    assert second.завершено == 1
    assert store.получить_снимок_заказа("Playerok", "deal-1").ревизия == 1
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "released"
    assert store.свободные_единицы("cards-1") == ("unit-1",)
    assert attempts == [reserve.идентификатор, reserve.идентификатор]

def test_consumer_syncs_rollback_to_unreserved_operational_order(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    store.принять_оплаченный_заказ(paid)
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    record = _record("deal-1", fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert result.завершено == 1
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.ВОЗВРАТ
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None

def test_consumer_applies_confirmed_recovery_snapshot_after_restart(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    assert store.сохранить_снимок_заказа(paid, ожидаемая_ревизия=None)
    _queue(store, event_type="DEAL_CONFIRMED", status="confirmed")
    record = _record("deal-1", fulfillment="confirmed") | {"platform_status": "confirmed"}
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
    )

    result = consumer.обработать(1)

    assert result.завершено == 1
    snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    assert snapshot.заказ.состояние is СостояниеЗаказа.ЗАВЕРШЁН
    assert snapshot.ревизия == 2

def test_consumer_marks_core_order_for_manual_review_on_playerok_problem(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    store.принять_оплаченный_заказ(paid)
    _queue(store, event_type="DEAL_HAS_PROBLEM", status="problem")
    record = _record("deal-1", fulfillment="problem") | {"platform_status": "problem"}
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert store.получить_выдачу_заказа("Playerok", "deal-1") is None

def test_consumer_preserves_reservation_when_playerok_problem_requires_manual_review(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ["unit-1"])
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    reserve = store.зарезервировать(paid, "reserve-1", 1)
    _queue(store, event_type="DEAL_HAS_PROBLEM", status="problem")
    record = _record("deal-1", fulfillment="problem") | {"platform_status": "problem"}
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert store.получить_резерв(reserve.идентификатор).состояние.value == "reserved"
    assert store.свободные_единицы("cards-1") == ()

def test_consumer_releases_reserved_units_after_confirmed_rollback_without_delivery_attempt(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ["unit-1"])
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    store.зарезервировать(paid, "reserve-1", 1)
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    record = _record("deal-1", fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert (result.завершено, result.ручная_проверка) == (1, 0)
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.ВОЗВРАТ
    assert store.получить_резерв("reserve-1").состояние.value == "released"
    assert store.свободные_единицы("cards-1") == ("unit-1",)

def test_consumer_sends_rollback_with_delivery_intent_to_manual_review(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ["unit-1"])
    paid = Заказ("Playerok", "deal-1", "cards-1", 1, СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    reserve = store.зарезервировать(paid, "reserve-1", 1)
    operational_order = store.получить_заказ("Playerok", "deal-1")
    store.начать_выдачу(operational_order, reserve.идентификатор, "Playerok:deal-1:delivery")
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    record = _record("deal-1", fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),),
        принимать_оплаченные_заказы=True,
    )

    result = consumer.обработать(1)

    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert store.получить_резерв("reserve-1").состояние.value == "reserved"
    assert store.свободные_единицы("cards-1") == ()

def test_consumer_processes_playerok_receipts_through_injected_task_queue(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)

    class НаблюдаемаяОчередь(SQLiteОчередьЗадач):
        def __init__(self, storage):
            super().__init__(storage, namespace="Playerok")
            self.calls = []

        def восстановить_истёкшие(self):
            self.calls.append("recovery")
            return super().восстановить_истёкшие()

        def забрать(self, limit=10, *, lease_seconds=60):
            self.calls.append("claim")
            return super().забрать(limit, lease_seconds=lease_seconds)

        def завершить(self, task):
            self.calls.append("ack")
            return super().завершить(task)

    queue = НаблюдаемаяОчередь(store)
    consumer = PlayerokInboxConsumer(
        store,
        очередь=queue,
        загрузить_ledger=lambda: {"orders": {"deal-1": _record()}},
        загрузить_каталог=lambda: (_product(),),
    )

    result = consumer.обработать(1)

    assert result.завершено == 1
    assert store.забрать_события(1, источник="Playerok") == ()
    assert store.получить_заказ("Playerok", "deal-1") is None
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.товар_id == "cards-1"
    assert queue.calls == ["recovery", "claim", "ack"]

def test_consumer_rejects_queue_for_another_marketplace(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    queue = SQLiteОчередьЗадач(store, namespace="FunPay")

    with pytest.raises(ValueError, match="Playerok"):
        PlayerokInboxConsumer(
            store,
            очередь=queue,
            загрузить_ledger=lambda: {"orders": {}},
            загрузить_каталог=lambda: (),
        )

def test_consumer_sends_unknown_or_conflicting_mapping_to_manual_review(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)
    result = _consumer(store, {"deal-1": _record(item_id="unmapped")}, (_product(),)).обработать(1)

    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert result.заказы == ()
    assert store.забрать_события() == ()

def test_consumer_sends_review_state_and_missing_ledger_record_to_manual_review(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store, "deal-review")
    _queue(store, "deal-missing", event_type="ITEM_SENT", status="sent")
    result = _consumer(store, {
        "deal-review": _record("deal-review", fulfillment="manual_review"),
    }, (_product(),)).обработать(2)

    assert (result.завершено, result.ручная_проверка) == (0, 2)
    assert store.забрать_события() == ()

def test_consumer_sends_mapping_conflict_and_unknown_status_to_manual_review(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store, "deal-conflict")
    _queue(store, "deal-unknown", event_type="DEAL_STATUS_CHANGED", status="unknown")
    conflict = _record("deal-conflict") | {"mapping_conflict": True}
    result = _consumer(store, {
        "deal-conflict": conflict,
        "deal-unknown": _record("deal-unknown"),
    }, (_product(),)).обработать(2)

    assert (result.завершено, result.ручная_проверка) == (0, 2)

def test_consumer_defers_events_when_ledger_or_catalog_cannot_be_read(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: (_ for _ in ()).throw(OSError("offline")),
        загрузить_каталог=lambda: (_product(),),
    )

    result = consumer.обработать(1)

    assert (result.проверено, result.отложено) == (1, 1)
    assert store.забрать_события(1)[0].заказ_id == "deal-1"

def test_consumer_defers_inbox_event_on_snapshot_identity_conflict(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)
    conflicting = Заказ("Playerok", "deal-1", "different-product", 1,
                        СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1")
    assert store.сохранить_снимок_заказа(conflicting, ожидаемая_ревизия=None)

    result = _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.забрать_события(1, источник="Playerok") == ()

def test_playerok_consumer_leaves_other_marketplace_events_untouched(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    other = ТорговоеСобытие("FunPay", "fp-event", "paid", "fp-key", "fp-order")
    store.принять_событие(other)
    _queue(store)

    result = _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(10)

    assert result.проверено == 1
    assert result.завершено == 1
    claimed = store.забрать_события(1, источник="FunPay")
    assert claimed == (other,)

def test_consumer_recovers_expired_playerok_claims_before_reconciliation(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3", clock=lambda: now[0])
    _queue(store)
    (claim,) = store.забрать_события(1, источник="Playerok", lease_seconds=5)
    assert claim.claim_token
    now[0] = 106.0

    result = _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)

    assert (result.проверено, result.завершено, result.отложено) == (1, 1, 0)
    assert store.забрать_события(1, источник="Playerok") == ()

def test_playerok_sent_then_confirmed_advances_snapshot_through_real_lifecycle(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    consumer = _consumer(store, {"deal-1": _record()}, (_product(),))
    _queue(store, event_type="ITEM_PAID", status="paid")
    assert consumer.обработать(1).завершено == 1
    sent_record = _record(fulfillment="sent") | {"platform_status": "sent"}
    consumer = _consumer(store, {"deal-1": sent_record}, (_product(),))
    _queue(store, event_type="ITEM_SENT", status="sent")
    assert consumer.обработать(1).завершено == 1
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ВЫДАН

    record = _record(fulfillment="confirmed") | {"platform_status": "confirmed"}
    consumer = _consumer(store, {"deal-1": record}, (_product(),))
    _queue(store, event_type="DEAL_CONFIRMED", status="confirmed")

    result = consumer.обработать(1)

    assert result.завершено == 1
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ЗАВЕРШЁН

def test_playerok_stale_paid_event_cannot_regress_confirmed_snapshot(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    confirmed = Заказ(
        "Playerok", "deal-1", "cards-1", 1,
        СостояниеЗаказа.ЗАВЕРШЁН, "Playerok:deal-1",
    )
    assert store.сохранить_снимок_заказа(confirmed, ожидаемая_ревизия=None)
    consumer = _consumer(store, {"deal-1": _record()}, (_product(),))
    _queue(store, event_type="ITEM_PAID", status="paid")

    result = consumer.обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ЗАВЕРШЁН
    assert store.забрать_события(1, источник="Playerok") == ()

def test_consumer_reconciles_initial_sync_as_snapshot_without_operational_order(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ["asset-synthetic"])
    _queue(store, "existing-open-deal", event_type="INITIAL_SYNC")
    consumer = _consumer(
        store,
        {"existing-open-deal": _record("existing-open-deal")},
        (_product(),),
    )

    result = consumer.обработать(1)

    assert (result.проверено, result.завершено, result.ручная_проверка, result.отложено) == (1, 1, 0, 0)
    snapshot = store.получить_снимок_заказа("Playerok", "existing-open-deal")
    assert snapshot.заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert snapshot.заказ.товар_id == "cards-1"
    assert store.получить_заказ("Playerok", "existing-open-deal") is None
    assert store.получить_резерв_заказа("Playerok", "existing-open-deal") is None
    assert store.свободные_единицы("cards-1") == ("asset-synthetic",)
