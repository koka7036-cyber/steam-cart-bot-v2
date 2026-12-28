"""Проверки сверки inbox Playerok и резервирования оплаченных заказов."""
from dataclasses import replace
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_inbox_consumer import PlayerokInboxConsumer
from services.playerok_verified_digital import ПодтверждённоеКоличествоPlayerok
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.sqlite_trading_read_model import прочитать_события_на_проверке
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.trading_recovery import МенеджерВосстановленияТорговогоЯдра
from product_model import Product
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеРезерва, ТорговоеСобытие
import threading


def _product(item_id="listing-1", sets=1):
    return Product("cards-1", "cards", "Набор", "local", "src", 1, 2, "RUB", 0,
                   "manual", "low", playerok_item_id=item_id,
                   playerok_units_per_item=sets, catalog_active=True)


def _legacy_product(item_id="listing-1", sets=1):
    return replace(_product(item_id, sets), playerok_units_per_item=None, playerok_sets_per_item=sets)


def _record(deal_id="deal-1", item_id="listing-1", sets=1, fulfillment="awaiting_trade_url"):
    return {
        "deal_id": deal_id, "item_id": item_id, "sets": sets,
        "platform_status": "paid", "fulfillment_status": fulfillment,
    }


def _queue(store, deal_id="deal-1", event_type="ITEM_PAID", status="paid", item_id="listing-1", sets=1):
    event = нормализовать_playerok_событие({
        "deal_id": deal_id, "event_type": event_type, "status": status,
        "item_id": item_id, "sets": sets,
    })
    assert event is not None
    store.принять_событие(event)
    return event


def _quantity(deal_id):
    return ПодтверждённоеКоличествоPlayerok(deal_id, "listing-1", 1)


def _refund(deal_id, record):
    # Синтетический независимый источник для тестов обработки подтверждённого возврата.
    return record["deal_id"] == deal_id and record["platform_status"] == "rolled_back"


def _consumer(store, records, products):
    return PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=lambda: {"orders": records},
        загрузить_каталог=lambda: products,
        загрузить_количество=_quantity,
        проверить_возврат=_refund,
    )


def test_repeated_read_failure_moves_to_manual_review(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-1",))
    _queue(store)
    queue = SQLiteОчередьЗадач(store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0)

    def fail():
        raise TimeoutError()

    worker = PlayerokInboxConsumer(store, очередь=queue, загрузить_ledger=fail,
                                   загрузить_каталог=lambda: (_product(),), загрузить_количество=_quantity)
    for _ in range(7):
        result = worker.обработать(1)
        assert (result.отложено, result.ручная_проверка) == (1, 0)
    result = worker.обработать(1)
    assert (result.отложено, result.ручная_проверка) == (0, 1)
    assert worker.обработать(1).проверено == 0
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert queue.сводка()["ручная_проверка"] == 1
    assert прочитать_события_на_проверке(tmp_path / "core.sqlite3", "Playerok")["события"][0]["причина"] == "retry_exhausted"


def test_missing_deal_identity_records_review_reason(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)
    result = _consumer(store, {}, (_product(),)).обработать(1)
    assert result.ручная_проверка == 1
    row, = прочитать_события_на_проверке(tmp_path / "core.sqlite3", "Playerok")["события"]
    assert row["причина"] == "identity_mismatch"


def test_non_payment_playerok_event_reconciles_exact_listing_without_reserving(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    event = _queue(store, event_type="DEAL_STATUS_CHANGED")
    consumer = _consumer(store, {"deal-1": _record()}, (_legacy_product(),))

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


def test_explicit_paid_event_reserves_shared_inventory_without_creating_delivery(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    consumer = _consumer(store, {"deal-1": _record()}, (_product(),))

    result = consumer.обработать(1)

    assert (result.проверено, result.завершено, result.ручная_проверка, result.отложено) == (1, 1, 0, 0)
    order = store.получить_заказ("Playerok", "deal-1")
    reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    assert order is not None and order.состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert reservation is not None and reservation.единицы == ("asset-synthetic-1",)
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.свободные_единицы("cards-1") == ()
    assert store.получить_выдачу_заказа("Playerok", "deal-1") is None
    assert store.аудит_заказа("Playerok", "deal-1").count("reservation_created") == 1


def test_explicit_paid_event_replay_after_commit_before_ack_is_idempotent(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1", "asset-synthetic-2"))
    _queue(store)

    class AckFailingQueue(SQLiteОчередьЗадач):
        fail = True

        def завершить(self, event):
            if self.fail:
                self.fail = False
                raise OSError("synthetic ack interruption")
            return super().завершить(event)

    queue = AckFailingQueue(store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0)
    consumer = PlayerokInboxConsumer(
        store, очередь=queue,
        загрузить_ledger=lambda: {"orders": {"deal-1": _record()}},
        загрузить_каталог=lambda: (_product(),),
        загрузить_количество=_quantity,
    )

    first = consumer.обработать(1)
    assert (first.завершено, first.отложено) == (0, 1)
    first_reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    assert first_reservation is not None
    assert len(store.свободные_единицы("cards-1")) == 1

    second = consumer.обработать(1)

    assert (second.завершено, second.отложено, second.ручная_проверка) == (1, 0, 0)
    assert store.получить_резерв_заказа("Playerok", "deal-1") == first_reservation
    assert len(store.свободные_единицы("cards-1")) == 1
    assert store.аудит_заказа("Playerok", "deal-1").count("reservation_created") == 1


def test_paid_event_records_snapshot_when_matching_reservation_already_exists(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    store.зарезервировать(
        Заказ("Playerok", "deal-1", "cards-1", 1,
              СостояниеЗаказа.ОПЛАЧЕН, "Playerok:deal-1"),
        "existing-reservation", 1,
    )
    _queue(store)

    result = _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)

    assert result.завершено == 1
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.получить_резерв_заказа("Playerok", "deal-1").идентификатор == "existing-reservation"
    assert store.свободные_единицы("cards-1") == ()
    assert store.аудит_заказа("Playerok", "deal-1").count("reservation_created") == 1


def test_paid_initial_sync_and_status_change_do_not_reserve_inventory(tmp_path):
    for event_type in ("INITIAL_SYNC", "DEAL_STATUS_CHANGED"):
        store = SQLiteТорговоеХранилище(tmp_path / f"{event_type}.sqlite3")
        store.добавить_единицы("cards-1", ("asset-synthetic-1",))
        _queue(store, event_type=event_type)
        result = _consumer(store, {"deal-1": _record()}, (_legacy_product(),)).обработать(1)

        assert result.завершено == 1
        assert store.получить_заказ("Playerok", "deal-1") is None
        assert store.получить_резерв_заказа("Playerok", "deal-1") is None
        assert store.свободные_единицы("cards-1") == ("asset-synthetic-1",)


def test_explicit_rollback_atomically_releases_reservation_and_refunds_snapshot(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    paid = _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)
    assert paid.завершено == 1
    assert store.получить_резерв_заказа("Playerok", "deal-1").состояние is СостояниеРезерва.СОЗДАН

    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    refunded_record = _record(fulfillment="rolled_back")
    refunded_record["platform_status"] = "rolled_back"
    result = _consumer(store, {"deal-1": refunded_record}, (_product(),)).обработать(1)

    reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    order = store.получить_заказ("Playerok", "deal-1")
    assert (result.завершено, result.ручная_проверка, result.отложено) == (1, 0, 0)
    assert reservation is not None and reservation.состояние is СостояниеРезерва.ОСВОБОЖДЁН
    assert order is not None and order.состояние is СостояниеЗаказа.ВОЗВРАТ
    assert snapshot is not None and snapshot.заказ.состояние is СостояниеЗаказа.ВОЗВРАТ
    assert snapshot.ревизия == 2
    assert store.свободные_единицы("cards-1") == ("asset-synthetic-1",)
    assert store.получить_выдачу_заказа("Playerok", "deal-1") is None
    assert store.аудит_заказа("Playerok", "deal-1").count("reservation_released") == 1


@pytest.mark.parametrize("checker", [None, lambda *_: False, lambda *_: 1])
def test_unconfirmed_refund_keeps_reservation_and_snapshot(tmp_path, checker):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)
    reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    record = _record(fulfillment="rolled_back") | {"platform_status": "rolled_back"}
    consumer = PlayerokInboxConsumer(store, загрузить_ledger=lambda: {"orders": {"deal-1": record}},
                                     загрузить_каталог=lambda: (_product(),), проверить_возврат=checker)
    result = consumer.обработать(1)
    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert store.получить_резерв_заказа("Playerok", "deal-1") == reservation
    assert store.получить_снимок_заказа("Playerok", "deal-1") == snapshot
    assert store.свободные_единицы("cards-1") == ()
    row, = прочитать_события_на_проверке(path, "Playerok")["события"]
    assert row["причина"] == "refund_unconfirmed"


def test_refund_reader_failure_retries_without_releasing_stock(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)
    reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    record = _record(fulfillment="rolled_back") | {"platform_status": "rolled_back"}

    def timeout(*_):
        raise TimeoutError()

    consumer = PlayerokInboxConsumer(
        store, очередь=SQLiteОчередьЗадач(store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0),
        загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(),), проверить_возврат=timeout,
    )
    for _ in range(7):
        assert consumer.обработать(1).отложено == 1
    assert consumer.обработать(1).ручная_проверка == 1
    assert store.получить_резерв_заказа("Playerok", "deal-1") == reservation
    assert store.свободные_единицы("cards-1") == ()


def test_refund_replay_after_commit_before_ack_keeps_reservation_release_idempotent(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")

    class AckFailingQueue(SQLiteОчередьЗадач):
        fail = True

        def завершить(self, event):
            if self.fail:
                self.fail = False
                raise OSError("synthetic ack interruption")
            return super().завершить(event)

    queue = AckFailingQueue(store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0)
    refunded_record = _record(fulfillment="rolled_back")
    refunded_record["platform_status"] = "rolled_back"
    consumer = PlayerokInboxConsumer(
        store, очередь=queue,
        загрузить_ledger=lambda: {"orders": {"deal-1": refunded_record}},
        загрузить_каталог=lambda: (_product(),),
        загрузить_количество=_quantity,
        проверить_возврат=_refund,
    )

    first = consumer.обработать(1)
    assert (first.завершено, first.отложено) == (0, 1)
    released = store.получить_резерв_заказа("Playerok", "deal-1")
    assert released.состояние is СостояниеРезерва.ОСВОБОЖДЁН
    assert store.аудит_заказа("Playerok", "deal-1").count("reservation_released") == 1

    second = consumer.обработать(1)

    assert (second.завершено, second.отложено, second.ручная_проверка) == (1, 0, 0)
    assert store.получить_резерв_заказа("Playerok", "deal-1") == released
    assert store.свободные_единицы("cards-1") == ("asset-synthetic-1",)
    assert store.аудит_заказа("Playerok", "deal-1").count("reservation_released") == 1


def test_rollback_after_delivery_intent_routes_to_review_and_keeps_stock_reserved(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)
    order = store.получить_заказ("Playerok", "deal-1")
    reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    store.начать_выдачу(order, reservation.идентификатор, "synthetic-delivery-key")

    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    refunded_record = _record(fulfillment="rolled_back")
    refunded_record["platform_status"] = "rolled_back"
    result = _consumer(store, {"deal-1": refunded_record}, (_product(),)).обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.получить_резерв_заказа("Playerok", "deal-1").состояние is СостояниеРезерва.СОЗДАН
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.свободные_единицы("cards-1") == ()
    assert store.получить_выдачу_заказа("Playerok", "deal-1").состояние.value == "sending"


def test_refund_release_rolls_back_if_reserved_units_do_not_match_reservation(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    unit_ids = tuple(f"asset-synthetic-{index}" for index in range(1, 6))
    store.добавить_единицы("cards-1", unit_ids)
    _queue(store, sets=5)
    paid = _consumer(store, {"deal-1": _record(sets=5)}, (_product(sets=5),)).обработать(1)
    assert paid.завершено == 1
    before_reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    before_snapshot = store.получить_снимок_заказа("Playerok", "deal-1")

    with sqlite3.connect(path) as connection:
        connection.execute(
            """UPDATE inventory_units SET state = 'available', reservation_id = NULL,
                   order_platform = NULL, order_id = NULL WHERE unit_id = 'asset-synthetic-5'"""
        )
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back", sets=5)
    refunded_record = _record(sets=5, fulfillment="rolled_back")
    refunded_record["platform_status"] = "rolled_back"

    result = _consumer(store, {"deal-1": refunded_record}, (_product(sets=5),)).обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 0, 1)
    assert store.получить_резерв_заказа("Playerok", "deal-1") == before_reservation
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert store.получить_снимок_заказа("Playerok", "deal-1") == before_snapshot
    assert store.свободные_единицы("cards-1") == ("asset-synthetic-5",)
    assert store.аудит_заказа("Playerok", "deal-1").count("reservation_released") == 0


def test_refund_of_order_already_in_manual_review_keeps_reservation_for_reconciliation(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)
    reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE orders SET state = ? WHERE platform = ? AND order_id = ?",
            (СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА.value, "Playerok", "deal-1"),
        )

    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")
    refunded_record = _record(fulfillment="rolled_back")
    refunded_record["platform_status"] = "rolled_back"
    result = _consumer(store, {"deal-1": refunded_record}, (_product(),)).обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.получить_резерв_заказа("Playerok", "deal-1") == reservation
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.свободные_единицы("cards-1") == ()


def test_status_change_to_rollback_does_not_release_reservation_without_explicit_event(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)

    _queue(store, event_type="DEAL_STATUS_CHANGED", status="rolled_back")
    refunded_record = _record(fulfillment="rolled_back")
    refunded_record["platform_status"] = "rolled_back"
    result = _consumer(store, {"deal-1": refunded_record}, (_product(),)).обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.получить_резерв_заказа("Playerok", "deal-1").состояние is СостояниеРезерва.СОЗДАН
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.свободные_единицы("cards-1") == ()


def test_initial_sync_of_already_refunded_deal_creates_snapshot_without_reservation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store, event_type="INITIAL_SYNC", status="rolled_back")
    refunded_record = _record(fulfillment="rolled_back")
    refunded_record["platform_status"] = "rolled_back"

    result = _consumer(store, {"deal-1": refunded_record}, (_legacy_product(),)).обработать(1)

    snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    assert (result.завершено, result.ручная_проверка, result.отложено) == (1, 0, 0)
    assert snapshot is not None and snapshot.заказ.состояние is СостояниеЗаказа.ВОЗВРАТ
    assert store.получить_заказ("Playerok", "deal-1") is None
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert store.свободные_единицы("cards-1") == ("asset-synthetic-1",)


def test_refund_rejects_expired_claim_without_releasing_reservation_or_snapshot(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3", clock=lambda: now[0])
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back")

    def load_refunded_ledger():
        now[0] = 161.0
        record = _record(fulfillment="rolled_back")
        record["platform_status"] = "rolled_back"
        return {"orders": {"deal-1": record}}

    result = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=load_refunded_ledger,
        загрузить_каталог=lambda: (_product(),),
        загрузить_количество=_quantity,
        проверить_возврат=_refund,
    ).обработать(1)

    assert (result.завершено, result.отложено) == (0, 1)
    assert store.получить_резерв_заказа("Playerok", "deal-1").состояние is СостояниеРезерва.СОЗДАН
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert store.получить_снимок_заказа("Playerok", "deal-1").заказ.состояние is СостояниеЗаказа.ОПЛАЧЕН
    assert store.свободные_единицы("cards-1") == ()


def test_paid_reservation_rejects_stale_claim_without_mutating_snapshot_or_stock(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3", clock=lambda: now[0])
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)

    def load_ledger():
        now[0] = 161.0
        return {"orders": {"deal-1": _record()}}

    result = PlayerokInboxConsumer(
        store,
        очередь=SQLiteОчередьЗадач(
            store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
        ),
        загрузить_ledger=load_ledger,
        загрузить_каталог=lambda: (_product(),),
        загрузить_количество=_quantity,
    ).обработать(1)

    assert (result.завершено, result.отложено) == (0, 1)
    assert store.получить_заказ("Playerok", "deal-1") is None
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None
    assert store.свободные_единицы("cards-1") == ("asset-synthetic-1",)


def test_insufficient_inventory_routes_paid_event_to_review_without_partial_order(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    _queue(store)

    result = _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)

    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.получить_заказ("Playerok", "deal-1") is None
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None


def test_competing_playerok_paid_orders_cannot_reserve_the_same_last_unit(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store, "deal-1")
    _queue(store, "deal-2")
    results = []
    claims_ready = threading.Barrier(2)
    records = {deal_id: _record(deal_id) for deal_id in ("deal-1", "deal-2")}

    class ClaimBarrierQueue(SQLiteОчередьЗадач):
        def забрать(self, limit=10, *, lease_seconds=60):
            events = super().забрать(limit, lease_seconds=lease_seconds)
            claims_ready.wait(timeout=5)
            return events

    def process(deal_id):
        consumer = PlayerokInboxConsumer(
            store,
            очередь=ClaimBarrierQueue(
                store, namespace="Playerok", retry_base_seconds=0, retry_max_seconds=0,
            ),
            загрузить_ledger=lambda: {"orders": records},
            загрузить_каталог=lambda: (_product(),),
            загрузить_количество=_quantity,
        )
        results.append(consumer.обработать(1))

    threads = [threading.Thread(target=process, args=(deal_id,)) for deal_id in ("deal-1", "deal-2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert all(not thread.is_alive() for thread in threads)
    assert sorted(result.завершено for result in results) == [0, 1], results
    assert sorted(result.ручная_проверка for result in results) == [0, 1]
    assert len(store.свободные_единицы("cards-1")) == 0
    reserved_orders = [
        deal_id for deal_id in ("deal-1", "deal-2")
        if store.получить_резерв_заказа("Playerok", deal_id) is not None
    ]
    assert len(reserved_orders) == 1


def test_consumer_accepts_identity_digest_with_redacted_listing_and_quantity(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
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
        (_legacy_product(),),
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
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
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
        загрузить_количество=_quantity,
    )

    result = consumer.обработать(1)

    assert result.завершено == 1
    assert store.забрать_события(1, источник="Playerok") == ()
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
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


def test_unrecognized_status_cannot_release_an_existing_playerok_reservation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    consumer = _consumer(store, {"deal-1": _record()}, (_product(),))
    paid = consumer.обработать(1)
    assert paid.завершено == 1
    reservation = store.получить_резерв_заказа("Playerok", "deal-1")
    assert reservation is not None and reservation.состояние is СостояниеРезерва.СОЗДАН

    event = _queue(store, event_type="DEAL_STATUS_CHANGED", status="cancelled")
    result = consumer.обработать(1)

    assert event.тип == "deal_status_changed:unknown"
    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    reservation_after = store.получить_резерв_заказа("Playerok", "deal-1")
    assert reservation_after is not None and reservation_after.состояние is СостояниеРезерва.СОЗДАН
    assert store.получить_заказ("Playerok", "deal-1").состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН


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
        загрузить_количество=_quantity,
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
        загрузить_количество=_quantity,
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
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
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
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    (claim,) = store.забрать_события(1, источник="Playerok", lease_seconds=5)
    assert claim.claim_token
    now[0] = 106.0

    result = _consumer(store, {"deal-1": _record()}, (_product(),)).обработать(1)

    assert (result.проверено, result.завершено, result.отложено) == (1, 1, 0)
    assert store.забрать_события(1, источник="Playerok") == ()


def test_paid_playerok_event_survives_store_restart_recovery_and_reserves_once(tmp_path):
    database = tmp_path / "core.sqlite3"
    expected_event = нормализовать_playerok_событие({
        "deal_id": "deal-1", "event_type": "ITEM_PAID", "status": "paid",
        "item_id": "listing-1", "sets": 1,
    })
    assert expected_event is not None
    child_runtime = """
import os
import sys
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.sqlite_task_queue import SQLiteОчередьЗадач
from services.sqlite_trading_store import SQLiteТорговоеХранилище

store = SQLiteТорговоеХранилище(sys.argv[1], clock=lambda: 100.0)
store.добавить_единицы("cards-1", ("asset-synthetic-1",))
event = нормализовать_playerok_событие({
    "deal_id": "deal-1", "event_type": "ITEM_PAID", "status": "paid",
    "item_id": "listing-1", "sets": 1,
})
assert event is not None
assert store.принять_событие(event) is True
queue = SQLiteОчередьЗадач(store, namespace="Playerok")
claimed = queue.забрать(lease_seconds=5)
assert len(claimed) == 1 and claimed[0].идентификатор == event.идентификатор
os._exit(23)
"""
    child = subprocess.run(
        [sys.executable, "-c", child_runtime, str(database)],
        cwd=str(Path(__file__).resolve().parents[1]),
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert child.returncode == 23, child.stderr.decode("utf-8", errors="replace")

    # Новый процесс открывает базу после аварийного завершения старого.
    recovery_store = SQLiteТорговоеХранилище(database, clock=lambda: 200.0)
    report = МенеджерВосстановленияТорговогоЯдра(
        recovery_store, пространства=("Playerok",),
    ).восстановить_перед_запуском(старый_процесс_остановлен=True)
    assert report.истёкших_событий == (("Playerok", 1),)
    recovery_store.закрыть()

    # Consumer нового runtime завершает локальную сверку.
    restarted_store = SQLiteТорговоеХранилище(database, clock=lambda: 200.0)
    result = _consumer(
        restarted_store, {"deal-1": _record()}, (_product(),),
    ).обработать(1)

    assert (
        result.проверено, result.завершено,
        result.ручная_проверка, result.отложено,
    ) == (1, 1, 0, 0)
    order = restarted_store.получить_заказ("Playerok", "deal-1")
    reservation = restarted_store.получить_резерв_заказа("Playerok", "deal-1")
    assert order is not None and order.состояние is СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert reservation is not None and reservation.единицы == ("asset-synthetic-1",)
    assert restarted_store.аудит_заказа("Playerok", "deal-1").count("reservation_created") == 1
    assert restarted_store.получить_выдачу_заказа("Playerok", "deal-1") is None
    assert restarted_store.свободные_единицы("cards-1") == ()

    # Повторный callback после перезапуска не создаёт второй резерв.
    assert _queue(restarted_store) == expected_event
    duplicate = _consumer(
        restarted_store, {"deal-1": _record()}, (_product(),),
    ).обработать(1)
    assert duplicate.проверено == 0
    assert restarted_store.аудит_заказа("Playerok", "deal-1").count("reservation_created") == 1
    restarted_store.закрыть()


def test_stale_claim_cannot_write_playerok_snapshot_after_lease_expires(tmp_path):
    now = [100.0]
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3", clock=lambda: now[0])
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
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
        загрузить_количество=_quantity,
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
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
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
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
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
        загрузить_количество=_quantity,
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


@pytest.mark.parametrize("proof", [
    None,
    {"заказ_id": "deal-1", "лот_id": "listing-1", "продаж": 1},
    ПодтверждённоеКоличествоPlayerok("other", "listing-1", 1),
    ПодтверждённоеКоличествоPlayerok("deal-1", "other", 1),
    ПодтверждённоеКоличествоPlayerok("deal-1", "listing-1", True),
    ПодтверждённоеКоличествоPlayerok("deal-1", "listing-1", 0),
    ПодтверждённоеКоличествоPlayerok("deal-1", "listing-1", 10_001),
])
def test_paid_event_requires_independent_bound_quantity(tmp_path, proof):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    consumer = PlayerokInboxConsumer(
        store, загрузить_ledger=lambda: {"orders": {"deal-1": _record()}},
        загрузить_каталог=lambda: (_product(),),
        загрузить_количество=lambda _: proof,
    )
    result = consumer.обработать(1)
    assert (result.завершено, result.ручная_проверка, result.отложено) == (0, 1, 0)
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None
    assert store.получить_снимок_заказа("Playerok", "deal-1") is None
    assert store.свободные_единицы("cards-1") == ("asset-synthetic-1",)


def test_no_quantity_source_never_reserves_legacy_sets(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", ("asset-synthetic-1",))
    _queue(store)
    consumer = PlayerokInboxConsumer(
        store, загрузить_ledger=lambda: {"orders": {"deal-1": _record()}},
        загрузить_каталог=lambda: (_legacy_product(),),
    )
    result = consumer.обработать(1)
    assert (result.завершено, result.ручная_проверка) == (0, 1)
    assert store.получить_резерв_заказа("Playerok", "deal-1") is None


def test_sales_count_multiplies_explicit_universal_units_and_refund_keeps_quantity(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "core.sqlite3")
    store.добавить_единицы("cards-1", tuple(f"asset-{i}" for i in range(6)))
    _queue(store, sets=5)
    record = _record(sets=5)
    consumer = PlayerokInboxConsumer(
        store, загрузить_ledger=lambda: {"orders": {"deal-1": record}},
        загрузить_каталог=lambda: (_product(sets=3),),
        загрузить_количество=lambda ident: ПодтверждённоеКоличествоPlayerok(ident, "listing-1", 2),
        проверить_возврат=_refund,
    )
    assert consumer.обработать(1).завершено == 1
    assert len(store.получить_резерв_заказа("Playerok", "deal-1").единицы) == 6
    _queue(store, event_type="DEAL_ROLLED_BACK", status="rolled_back", sets=5)
    record.update(platform_status="rolled_back", fulfillment_status="rolled_back")
    assert consumer.обработать(1).завершено == 1
    snapshot = store.получить_снимок_заказа("Playerok", "deal-1")
    assert snapshot.заказ.количество == 6
    assert snapshot.заказ.состояние is СостояниеЗаказа.ВОЗВРАТ
    assert len(store.свободные_единицы("cards-1")) == 6
