"""Контракт нормализации Playerok callbacks для durable inbox."""
from services.playerok_event_adapter import нормализовать_playerok_событие


def test_playerok_callback_becomes_stable_minimal_inbox_event():
    callback = {
        "deal_id": "deal-17", "event_type": "ITEM_PAID", "status": "paid",
        "item_id": "listing-1", "item_name": "private title", "chat_id": "chat-1",
        "has_trade_url": True, "message": "https://private.example/token=secret",
    }

    first = нормализовать_playerok_событие(callback)
    replay = нормализовать_playerok_событие(callback.copy())

    assert first == replay
    assert first.источник == "Playerok"
    assert first.тип == "item_paid:paid"
    assert first.заказ_id == "deal-17"
    assert "private" not in repr(first)
    assert "secret" not in repr(first)


def test_playerok_status_transition_has_distinct_event_id():
    paid = нормализовать_playerok_событие({
        "deal_id": "deal-17", "event_type": "DEAL_STATUS_CHANGED", "status": "paid",
    })
    sent = нормализовать_playerok_событие({
        "deal_id": "deal-17", "event_type": "DEAL_STATUS_CHANGED", "status": "sent",
    })

    assert paid.идентификатор != sent.идентификатор
    assert paid.заказ_id == sent.заказ_id


def test_playerok_initial_sync_becomes_minimal_read_only_reconciliation_event():
    event = нормализовать_playerok_событие({
        "deal_id": "deal-existing",
        "event_type": "INITIAL_SYNC",
        "status": "paid",
        "item_id": "private-listing",
        "trade_url": "https://steamcommunity.com/token=synthetic-secret",
    })

    assert event is not None
    assert event.тип == "initial_sync:paid"
    assert event.заказ_id == "deal-existing"
    assert "private-listing" not in repr(event)
    assert "synthetic-secret" not in repr(event)


def test_playerok_chat_only_and_unknown_callbacks_are_not_order_events():
    assert нормализовать_playerok_событие({
        "event_type": "NEW_MESSAGE", "status": "unknown",
    }) is None
    assert нормализовать_playerok_событие({
        "deal_id": "deal-17", "event_type": "FUTURE_EVENT", "status": "paid",
    }) is None


def test_playerok_initial_sync_becomes_a_minimal_stable_inbox_event():
    callback = {
        "deal_id": "deal-18", "event_type": "INITIAL_SYNC", "status": "paid",
        "item_id": "listing-1", "item_name": "private title", "is_initial_sync": True,
    }

    event = нормализовать_playerok_событие(callback)

    assert event is not None
    assert event == нормализовать_playerok_событие(callback.copy())
    assert event.тип == "initial_sync:paid"
    assert event.заказ_id == "deal-18"
    assert "private" not in repr(event)
