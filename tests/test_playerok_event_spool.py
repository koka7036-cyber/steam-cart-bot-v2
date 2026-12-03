from playerok_orders import (
    acknowledge_pending_event,
    event_spool_path_for_ledger,
    list_pending_events,
    load_orders,
    queue_pending_event,
    save_orders,
)


def test_event_spool_sidecar_survives_legacy_ledger_updates(tmp_path):
    ledger_path = tmp_path / "playerok_orders.json"
    spool_path = event_spool_path_for_ledger(ledger_path)
    event = {
        "event_type": "ITEM_PAID",
        "deal_id": "deal-1",
        "status": "paid",
        "item_id": "item-1",
        "item_name": "Один набор",
        "chat_id": "chat-1",
        "sets": 1,
        "has_trade_url": False,
        "seen_at": 123,
    }
    event_id = queue_pending_event(event, spool_path)
    ledger = load_orders(ledger_path, migrate=False)
    ledger["orders"]["deal-1"] = {
        "deal_id": "deal-1",
        "platform_status": "paid",
        "fulfillment_status": "awaiting_trade_url",
        "item_id": "item-1",
        "item_name": "Один набор",
        "chat_id": "chat-1",
        "sets": 1,
        "trade_url_received": False,
        "created_at": 123,
        "updated_at": 123,
    }

    save_orders(ledger, ledger_path)

    stored_spool = load_orders(spool_path, migrate=False)
    stored_ledger = load_orders(ledger_path, migrate=False)
    assert stored_spool["pending_events"][event_id]["event"] == event
    assert stored_ledger["orders"]["deal-1"]["platform_status"] == "paid"
    assert "pending_events" not in stored_ledger


def test_pending_playerok_event_is_idempotent_redacted_and_acknowledgeable(tmp_path):
    path = tmp_path / "playerok_orders.pending-events.json"
    event = {
        "event_type": "NEW_MESSAGE",
        "deal_id": "deal-1",
        "status": "paid",
        "item_id": "item-1",
        "item_name": "Карточка https://example.invalid/?token=listing-secret",
        "chat_id": "chat-1",
        "sets": 1,
        "has_trade_url": True,
        "seen_at": 456,
        "message_text": "https://steamcommunity.com/tradeoffer/new/?token=buyer-secret",
    }

    first_id = queue_pending_event(event, path)
    duplicate_id = queue_pending_event(event | {"seen_at": 789}, path)

    assert duplicate_id == first_id
    pending = list_pending_events(path)
    expected_event = {key: value for key, value in event.items() if key != "message_text"}
    expected_event["item_name"] = "Карточка [URL скрыта]"
    assert pending == [(first_id, expected_event)]
    saved = path.read_text(encoding="utf-8")
    assert "listing-secret" not in saved
    assert "buyer-secret" not in saved
    assert "message_text" not in saved
    assert acknowledge_pending_event(first_id, path) is True
    assert list_pending_events(path) == []
