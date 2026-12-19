"""Контракт нормализации Playerok callbacks для durable inbox."""
import pytest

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


def test_playerok_listing_or_quantity_change_has_distinct_event_id():
    original = {
        "deal_id": "deal-17", "event_type": "DEAL_STATUS_CHANGED", "status": "paid",
        "item_id": "listing-1", "sets": 1,
    }
    changed_listing = {**original, "item_id": "listing-2"}
    changed_quantity = {**original, "sets": 5}

    event = нормализовать_playerok_событие(original)
    listing_event = нормализовать_playerok_событие(changed_listing)
    quantity_event = нормализовать_playerok_событие(changed_quantity)

    assert event.идентификатор != listing_event.идентификатор
    assert event.идентификатор != quantity_event.идентификатор
    assert listing_event.тип == event.тип == quantity_event.тип
    assert "listing-1" not in repr(event)
    assert "listing-2" not in repr(listing_event)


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


def test_unrecognized_order_status_is_redacted_and_routed_as_unknown():
    cancelled = нормализовать_playerok_событие({
        "deal_id": "deal-17", "event_type": "DEAL_STATUS_CHANGED",
        "status": "cancelled", "private_detail": "seller-token",
    })
    archived = нормализовать_playerok_событие({
        "deal_id": "deal-17", "event_type": "DEAL_STATUS_CHANGED", "status": "archived",
    })

    assert cancelled is not None
    assert cancelled.тип == "deal_status_changed:unknown"
    assert cancelled.идентификатор != archived.идентификатор
    assert "cancelled" not in repr(cancelled)
    assert "seller-token" not in repr(cancelled)


@pytest.mark.parametrize("status", ["", " cancelled ", "x" * 65, "cancelled\npaid", "id" + chr(0xD800)])
def test_unrecognized_status_rejects_empty_oversized_or_malformed_values(status):
    assert нормализовать_playerok_событие({
        "deal_id": "deal-17", "event_type": "DEAL_STATUS_CHANGED", "status": status,
    }) is None


@pytest.mark.parametrize("field", ["deal_id", "item_id"])
@pytest.mark.parametrize("separator", ["\u0085", "\u2028", "\u2029"])
def test_playerok_callback_rejects_unicode_control_separators_in_ids(field, separator):
    callback = {"deal_id": "deal-17", "event_type": "ITEM_PAID", "status": "paid"}
    callback[field] = f"id{separator}spoof"

    assert нормализовать_playerok_событие(callback) is None


@pytest.mark.parametrize("field", ["deal_id", "item_id"])
def test_playerok_callback_rejects_unpaired_surrogates_in_ids(field):
    callback = {"deal_id": "deal-17", "event_type": "ITEM_PAID", "status": "paid"}
    callback[field] = f"id{chr(0xD800)}spoof"

    assert нормализовать_playerok_событие(callback) is None
def test_review_type_accepts_only_canonical_adapter_values():
    from services.playerok_event_adapter import (
        _СТАТУСЫ, _ТИПЫ_СОБЫТИЙ, безопасный_тип_playerok, нормализовать_playerok_событие,
    )
    for kind in _ТИПЫ_СОБЫТИЙ:
        for status in _СТАТУСЫ:
            event = нормализовать_playerok_событие({"deal_id": "test", "event_type": kind, "status": status})
            assert безопасный_тип_playerok(event.тип) == event.тип
    for value in (None, "ITEM_PAID:paid", "item_paid:token", "item_paid:paid:extra",
                  "initial_ſync:paid", "item_paid:paid "):
        assert безопасный_тип_playerok(value) is None
