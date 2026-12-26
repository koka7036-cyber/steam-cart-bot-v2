"""Durable Playerok inbox tests using only synthetic event data."""
import json
import multiprocessing
import threading
import time

import pytest

from playerok_orders import (
    acknowledge_pending_event,
    enqueue_pending_event,
    load_orders,
    peek_pending_event,
    save_orders,
    upsert_deal,
)
from playerok_inbox import drain_pending, enqueue_and_drain


def _drain_worker(path, inbox_lock_path, order_lock_path, calls, results):
    from shared_storage_lock import InterProcessFileLock, SharedThreadLock

    def handle_event(_event):
        with calls.get_lock():
            calls.value += 1
        time.sleep(0.15)
        return True

    result = drain_pending(
        path,
        order_lock=SharedThreadLock(InterProcessFileLock(order_lock_path)),
        inbox_lock=InterProcessFileLock(inbox_lock_path),
        handler=handle_event,
    )
    results.put(result)


def _event(**overrides):
    event = {
        "event_type": "NEW_MESSAGE",
        "deal_id": "deal-1",
        "status": "paid",
        "chat_id": "chat-1",
        "message_id": "message-1",
        "item_id": "item-1",
        "item_name": "Synthetic listing",
        "sets": 1,
        "has_trade_url": True,
        "is_initial_sync": False,
        "seen_at": 100,
    }
    event.update(overrides)
    return event


def test_pending_event_round_trips_redacted_and_deduplicates_by_identity(tmp_path):
    target = tmp_path / "playerok_orders.json"
    event = _event(item_name="Lot token=secret-value https://example.test/secret")
    ledger = {"orders": {}}

    event_id, added = enqueue_pending_event(ledger, event)
    save_orders(ledger, target)
    recovered = load_orders(target)
    duplicate_id, duplicate_added = enqueue_pending_event(
        recovered, {**event, "seen_at": 200}
    )

    assert added is True
    assert duplicate_added is False
    assert duplicate_id == event_id
    assert len(recovered["pending_events"]) == 1
    queued = peek_pending_event(recovered)
    assert queued["event_id"] == event_id
    assert queued["event"]["item_name"] == "Lot [секрет скрыт] [URL скрыта]"
    persisted = target.read_text(encoding="utf-8")
    assert "secret-value" not in persisted
    assert "https://example.test/secret" not in persisted

    assert acknowledge_pending_event(recovered, event_id) is True
    assert "pending_events" not in recovered


def test_pending_queue_overflow_fails_without_discarding_existing_event():
    ledger = {"orders": {}}
    enqueue_pending_event(ledger, _event(), max_pending=1)

    with pytest.raises(ValueError, match="queue is full"):
        enqueue_pending_event(
            ledger,
            _event(event_type="ITEM_PAID", message_id=None, has_trade_url=False),
            max_pending=1,
        )

    assert len(ledger["pending_events"]) == 1


def test_history_capacity_failure_keeps_message_event_durable(tmp_path, monkeypatch):
    import playerok_orders

    target = tmp_path / "playerok_orders.json"
    order_lock = threading.RLock()
    inbox_lock = threading.RLock()
    monkeypatch.setattr(playerok_orders, "MAX_UNMATCHED_TRADE_MESSAGES", 0)

    def handle_message(event):
        ledger = load_orders(target)
        try:
            playerok_orders.remember_unmatched_trade_message(
                ledger, chat_id=event["chat_id"], message_id=event["message_id"],
            )
        except ValueError:
            return False
        save_orders(ledger, target)
        return True

    event = _event(deal_id=None)
    assert enqueue_and_drain(
        event,
        target,
        order_lock=order_lock,
        inbox_lock=inbox_lock,
        handler=handle_message,
    ) is False

    restored = load_orders(target)
    assert len(restored["pending_events"]) == 1
    assert restored.get("unmatched_trade_messages", []) == []


def test_corrupt_pending_event_is_not_normalized_or_overwritten(tmp_path):
    target = tmp_path / "playerok_orders.json"
    original = json.dumps({
        "orders": {},
        "pending_events": [{
            "event_id": "invalid",
            "event": {"event_type": "NEW_MESSAGE", "text": "private message"},
        }],
    })
    target.write_text(original, encoding="utf-8")

    with pytest.raises(ValueError):
        load_orders(target)

    assert target.read_text(encoding="utf-8") == original


def test_pending_event_is_replayed_after_handler_failure_and_acknowledged(tmp_path):
    target = tmp_path / "playerok_orders.json"
    order_lock = threading.RLock()
    inbox_lock = threading.RLock()
    attempts = []

    def apply_event(event):
        attempts.append(event["deal_id"])
        with order_lock:
            ledger = load_orders(target)
            upsert_deal(
                ledger["orders"], deal_id=event["deal_id"],
                status=event["status"], item_id=event["item_id"],
                item_name=event["item_name"], chat_id=event["chat_id"],
                sets=event["sets"], event_type=event["event_type"],
            )
            save_orders(ledger, target)
        return len(attempts) > 1

    assert enqueue_and_drain(
        _event(event_type="ITEM_PAID", message_id=None, has_trade_url=False),
        target,
        order_lock=order_lock,
        inbox_lock=inbox_lock,
        handler=apply_event,
    ) is False
    assert len(load_orders(target)["pending_events"]) == 1

    assert drain_pending(
        target,
        order_lock=order_lock,
        inbox_lock=inbox_lock,
        handler=apply_event,
    ) is True

    restored = load_orders(target)
    assert attempts == ["deal-1", "deal-1"]
    assert restored["orders"]["deal-1"]["platform_status"] == "paid"
    assert restored.get("pending_events", []) == []


@pytest.mark.parametrize("handler_result", [0, "unexpected", [], {}])
def test_unexpected_event_handler_result_keeps_event_pending(tmp_path, handler_result):
    target = tmp_path / "playerok_orders.json"
    event = _event(event_type="ITEM_PAID", message_id=None, has_trade_url=False)
    attempts = []

    result = enqueue_and_drain(
        event,
        target,
        order_lock=threading.RLock(),
        inbox_lock=threading.RLock(),
        handler=lambda queued: attempts.append(queued["deal_id"]) or handler_result,
    )

    assert result is False
    assert attempts == ["deal-1"]
    assert len(load_orders(target)["pending_events"]) == 1


def test_two_processes_drain_one_event_only_once(tmp_path):
    from shared_storage_lock import InterProcessFileLock, SharedThreadLock

    target = tmp_path / "playerok_orders.json"
    inbox_lock_path = tmp_path / "playerok_inbox.lock"
    order_lock_path = tmp_path / "shared_data.lock"
    save_orders({"orders": {}}, target)
    with SharedThreadLock(InterProcessFileLock(order_lock_path)):
        ledger = load_orders(target)
        enqueue_pending_event(ledger, _event(event_type="ITEM_PAID", has_trade_url=False))
        save_orders(ledger, target)

    context = multiprocessing.get_context("spawn")
    calls = context.Value("i", 0)
    results = context.Queue()
    workers = [
        context.Process(
            target=_drain_worker,
            args=(str(target), str(inbox_lock_path), str(order_lock_path), calls, results),
        )
        for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=10)
    for worker in workers:
        if worker.is_alive():
            worker.terminate()
            worker.join(timeout=2)

    assert [worker.exitcode for worker in workers] == [0, 0]
    assert [results.get(timeout=1) for _ in workers] == [True, True]
    assert calls.value == 1
    assert load_orders(target).get("pending_events", []) == []
