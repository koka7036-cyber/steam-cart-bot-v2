"""Read-only reconciliation Playerok inbox against its existing ledger."""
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


def test_consumer_accepts_identity_digest_with_redacted_listing_and_quantity(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    event = нормализовать_playerok_событие({
        "deal_id": "deal-1", "event_type": "ITEM_PAID", "status": "paid",
        "item_id": "listing-1", "sets": 1,
    })
    assert event is not None
    assert "listing-1" not in repr(event)
    store.принять_событие(event)
    consumer = _consumer(store, {"deal-1": _record()}, (_product(),))

    result = consumer.обработать(1)

    assert (result.проверено, result.завершено, result.ручная_проверка) == (1, 1, 0)


def test_consumer_rejects_digest_not_bound_to_ledger_identity(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    event = нормализовать_playerok_событие({
        "deal_id": "deal-1", "event_type": "ITEM_PAID", "status": "paid",
        "item_id": "listing-1", "sets": 1,
    })
    assert event is not None
    forged = ТорговоеСобытие(
        event.источник, "a" * 64, event.тип, "Playerok:" + "a" * 64, event.заказ_id,
    )
    store.принять_событие(forged)
    consumer = _consumer(store, {"deal-1": _record()}, (_product(),))

    result = consumer.обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None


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


def test_consumer_defers_entire_claimed_batch_after_unexpected_loader_error(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store, "deal-1")
    _queue(store, "deal-2")
    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: (_ for _ in ()).throw(RuntimeError("temporary reader error")),
        загрузить_каталог=lambda: (_product(),),
    )

    result = consumer.обработать(2)

    assert (result.проверено, result.завершено, result.отложено) == (2, 0, 2)
    assert {event.заказ_id for event in store.забрать_события(2)} == {"deal-1", "deal-2"}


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


def test_stale_claim_cannot_write_playerok_snapshot_after_lease_expires(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3", clock=lambda: now[0])
    _queue(store)

    def load_ledger():
        now[0] = 161.0
        return {"orders": {"deal-1": _record()}}

    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=load_ledger,
        загрузить_каталог=lambda: (_product(),),
    )

    result = consumer.обработать(1)

    assert (result.проверено, result.завершено, result.отложено) == (1, 0, 1)
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None
    now[0] = 162.0
    retry = _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)
    assert (retry.проверено, retry.завершено) == (1, 1)
    assert store.получить_снимок_заказа("Playerok", "deal-1") is not None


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


def test_consumer_logs_only_exception_type_and_retries_deferred_event(tmp_path, caplog):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)
    calls = 0

    def load_ledger():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("synthetic private supplier URL and order id")
        return {"orders": {"deal-1": _record()}}

    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=load_ledger,
        загрузить_каталог=lambda: (_product(),),
    )

    with caplog.at_level("WARNING", logger="services.playerok_inbox_consumer"):
        result = consumer.обработать(1)

    assert (result.проверено, result.завершено, result.отложено) == (1, 0, 1)
    assert "RuntimeError" in caplog.text
    assert "synthetic private" not in caplog.text
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None

    retry = consumer.обработать(1)

    assert (retry.проверено, retry.завершено, retry.отложено) == (1, 1, 0)
    assert store.получить_снимок_заказа("Playerok", "deal-1") is not None
