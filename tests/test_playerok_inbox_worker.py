import threading
from types import SimpleNamespace

from services.playerok_inbox_worker import PlayerokInboxWorker
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_inbox_consumer import PlayerokInboxConsumer
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import СостояниеЗаказа
from product_model import Product


def test_worker_rechecks_durable_inbox_after_processing_a_batch():
    calls = []
    processed = threading.Event()

    def process_batch(limit):
        calls.append(limit)
        if len(calls) == 1:
            return SimpleNamespace(проверено=1, отложено=0)
        processed.set()
        return SimpleNamespace(проверено=0, отложено=0)

    worker = PlayerokInboxWorker(
        process_batch,
        batch_size=25,
        idle_interval_seconds=30,
    )

    worker.start()
    assert processed.wait(timeout=2)
    assert worker.stop(timeout=2)

    assert calls == [25, 25]


def test_worker_recovers_after_a_processing_exception_without_logging_details(caplog):
    calls = []
    recovered = threading.Event()

    def process_batch(limit):
        calls.append(limit)
        if len(calls) == 1:
            raise OSError("private file path")
        recovered.set()
        return SimpleNamespace(проверено=0, отложено=0)

    worker = PlayerokInboxWorker(
        process_batch,
        idle_interval_seconds=0.01,
    )

    assert worker.start() is True
    assert worker.start() is False
    assert recovered.wait(timeout=2)
    assert worker.stop(timeout=2)

    assert calls[:2] == [25, 25]
    assert "OSError" in caplog.text
    assert "private file path" not in caplog.text


def test_worker_retries_a_durable_receipt_after_legacy_ledger_recovers(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    event = нормализовать_playerok_событие({
        "deal_id": "deal-1", "event_type": "ITEM_PAID", "status": "paid",
    })
    assert event is not None
    store.принять_событие(event)
    attempts = []
    reconciled = threading.Event()
    product = Product(
        "cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
        "manual", "low", playerok_item_id="listing-1", playerok_sets_per_item=1,
    )

    def load_ledger():
        attempts.append("read")
        if len(attempts) == 1:
            raise OSError("temporary ledger lock")
        return {"orders": {"deal-1": {
            "deal_id": "deal-1", "item_id": "listing-1", "sets": 1,
            "platform_status": "paid", "fulfillment_status": "awaiting_trade_url",
        }}}

    def load_catalog():
        reconciled.set()
        return (product,)

    consumer = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=load_ledger,
        загрузить_каталог=load_catalog,
    )
    worker = PlayerokInboxWorker(
        consumer.обработать,
        idle_interval_seconds=0.01,
    )

    worker.start()
    try:
        assert reconciled.wait(timeout=2)
    finally:
        assert worker.stop(timeout=2)

    snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    assert len(attempts) >= 2
    assert snapshot is not None
    assert snapshot.заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.забрать_события(1, источник="Playerok") == ()
    assert store.получить_заказ("Playerok", "deal-1") is None
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
