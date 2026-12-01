"""Durable Playerok inbox tests using only synthetic event data."""
import json
import threading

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
