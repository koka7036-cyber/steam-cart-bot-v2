"""Изолированные проверки долговечной доставки уведомлений Playerok."""

import threading

import playerok_notifications
from playerok_notifications import drain_pending_notifications
from playerok_orders import (
    enqueue_pending_notification,
    load_orders,
    list_pending_notifications,
    playerok_notification_id,
    save_orders,
    set_pending_notification_state,
)


def _create_notification(path):
    ledger = {"orders": {}}
    enqueue_pending_notification(
        ledger,
        notification_id="a" * 64,
        chat_id="42",
        text="Playerok: token=private https://example.test/secret",
    )
    save_orders(ledger, path)


def test_notification_identity_is_stable_on_replay_and_distinguishes_later_chat_events():
    event = {
        "event_type": "NEW_MESSAGE", "deal_id": None, "status": "unknown",
        "chat_id": "chat-1", "has_trade_url": True, "seen_at": 100,
    }
    replay = dict(event)
    later_message = {**event, "seen_at": 101}

    assert playerok_notification_id(event, "trade_url_unmatched") == playerok_notification_id(
        replay, "trade_url_unmatched",
    )
    assert playerok_notification_id(event, "trade_url_unmatched") != playerok_notification_id(
        later_message, "trade_url_unmatched",
    )
    assert playerok_notification_id(event, "deal_created") == playerok_notification_id(
        later_message, "deal_created",
    )


def test_unmatched_trade_url_notification_deduplicates_by_message_identity():
    first_delivery = {
        "event_type": "NEW_MESSAGE", "deal_id": None, "status": "unknown",
        "chat_id": "chat-1", "has_trade_url": True, "seen_at": 100,
        "message_id_digest": "a" * 64,
    }
    replayed_delivery = {**first_delivery, "seen_at": 200}
    later_message = {**first_delivery, "message_id_digest": "b" * 64, "seen_at": 201}

    assert playerok_notification_id(first_delivery, "trade_url_unmatched") == playerok_notification_id(
        replayed_delivery, "trade_url_unmatched",
    )
    assert playerok_notification_id(first_delivery, "trade_url_unmatched") != playerok_notification_id(
        later_message, "trade_url_unmatched",
    )
    ledger = {"orders": {}}
    for event in (first_delivery, replayed_delivery):
        assert enqueue_pending_notification(
            ledger,
            notification_id=playerok_notification_id(event, "trade_url_unmatched"),
            chat_id="42",
            text="Трейд-ссылка требует ручной проверки",
        ) == (event is first_delivery)
    assert len(list_pending_notifications(ledger)) == 1


def test_acknowledged_unmatched_trade_url_replay_does_not_send_twice(tmp_path):
    path = tmp_path / "playerok.json"
    first_event = {
        "event_type": "NEW_MESSAGE", "deal_id": None, "status": "unknown",
        "chat_id": "chat-1", "has_trade_url": True, "seen_at": 100,
        "message_id_digest": "a" * 64,
    }
    replayed_event = {**first_event, "seen_at": 200}
    later_event = {**first_event, "message_id_digest": "b" * 64, "seen_at": 201}
    first_id = playerok_notification_id(first_event, "trade_url_unmatched")
    replayed_id = playerok_notification_id(replayed_event, "trade_url_unmatched")
    later_id = playerok_notification_id(later_event, "trade_url_unmatched")
    ledger = {"orders": {}}
    text = "Трейд-ссылка требует ручной проверки"
    assert enqueue_pending_notification(ledger, notification_id=first_id, chat_id="42", text=text)
    save_orders(ledger, path)
    attempts = []
    args = {
        "order_lock": threading.RLock(),
        "current_chat_id": "42",
        "send": lambda chat_id, message: attempts.append((chat_id, message)) or True,
    }

    assert drain_pending_notifications(path, **args) == {"отправлено": 1, "ручная_проверка": 0}
    assert attempts == [("42", text)]

    ledger = load_orders(path)
    assert replayed_id == first_id
    assert enqueue_pending_notification(ledger, notification_id=replayed_id, chat_id="42", text=text) is False
    save_orders(ledger, path)
    assert drain_pending_notifications(path, **args) == {"отправлено": 0, "ручная_проверка": 0}
    assert attempts == [("42", text)]

    assert later_id != first_id
    ledger = load_orders(path)
    assert enqueue_pending_notification(ledger, notification_id=later_id, chat_id="42", text=text)
    save_orders(ledger, path)
    assert drain_pending_notifications(path, **args) == {"отправлено": 1, "ручная_проверка": 0}
    assert attempts == [("42", text), ("42", text)]


def test_notification_outbox_persists_redacted_text_and_idempotent_id(tmp_path):
    path = tmp_path / "playerok.json"
    _create_notification(path)

    restored = load_orders(path)
    assert restored["pending_notifications"] == [{
        "notification_id": "a" * 64,
        "chat_id": "42",
        "text": "Playerok: [секрет скрыт] [URL скрыта]",
        "delivery_state": "pending",
    }]
    assert enqueue_pending_notification(
        restored,
        notification_id="a" * 64,
        chat_id="42",
        text="duplicate",
    ) is False
    assert "private" not in path.read_text(encoding="utf-8")
    assert "example.test" not in path.read_text(encoding="utf-8")


def test_notification_success_is_acknowledged_only_after_send(tmp_path):
    path = tmp_path / "playerok.json"
    _create_notification(path)
    attempts = []

    def send(chat_id, text):
        persisted = load_orders(path)["pending_notifications"][0]
        assert persisted["delivery_state"] == "sending"
        attempts.append((chat_id, text))
        return True

    result = drain_pending_notifications(
        path,
        order_lock=threading.RLock(),
        current_chat_id="42",
        send=send,
    )

    assert result == {"отправлено": 1, "ручная_проверка": 0}
    assert attempts[0][0] == "42"
    assert load_orders(path).get("pending_notifications") is None


def test_ambiguous_notification_failure_is_not_resent_automatically(tmp_path):
    path = tmp_path / "playerok.json"
    _create_notification(path)
    attempts = []

    def uncertain_send(chat_id, text):
        attempts.append((chat_id, text))
        raise TimeoutError("synthetic response timeout after acceptance")

    for _ in range(2):
        result = drain_pending_notifications(
            path,
            order_lock=threading.RLock(),
            current_chat_id="42",
            send=uncertain_send,
        )

    assert len(attempts) == 1
    assert result == {"отправлено": 0, "ручная_проверка": 0}
    assert load_orders(path)["pending_notifications"][0]["delivery_state"] == "manual_review"


def test_interrupted_send_boundary_is_not_resent(tmp_path):
    path = tmp_path / "playerok.json"
    _create_notification(path)
    ledger = load_orders(path)
    assert set_pending_notification_state(ledger, "a" * 64, "sending")
    save_orders(ledger, path)
    attempts = []

    result = drain_pending_notifications(
        path,
        order_lock=threading.RLock(),
        current_chat_id="42",
        send=lambda chat_id, text: attempts.append((chat_id, text)) or True,
    )

    assert attempts == []
    assert result == {"отправлено": 0, "ручная_проверка": 0}
    assert load_orders(path)["pending_notifications"][0]["delivery_state"] == "sending"


def test_notification_for_old_admin_is_quarantined(tmp_path):
    path = tmp_path / "playerok.json"
    _create_notification(path)
    attempts = []

    result = drain_pending_notifications(
        path,
        order_lock=threading.RLock(),
        current_chat_id="new-admin",
        send=lambda chat_id, text: attempts.append((chat_id, text)) or True,
    )

    assert attempts == []
    assert result == {"отправлено": 0, "ручная_проверка": 1}
    assert load_orders(path)["pending_notifications"][0]["delivery_state"] == "manual_review"


def test_failed_send_marker_write_does_not_send_and_can_retry(tmp_path, monkeypatch):
    path = tmp_path / "playerok.json"
    _create_notification(path)
    real_save = playerok_notifications.save_orders
    fail_once = {"value": True}

    def fail_first_save(ledger, target):
        if fail_once["value"]:
            fail_once["value"] = False
            raise OSError("synthetic marker write failure")
        real_save(ledger, target)

    monkeypatch.setattr(playerok_notifications, "save_orders", fail_first_save)
    attempts = []
    args = {
        "order_lock": threading.RLock(),
        "current_chat_id": "42",
        "send": lambda chat_id, text: attempts.append((chat_id, text)) or True,
    }

    assert drain_pending_notifications(path, **args) == {"отправлено": 0, "ручная_проверка": 0}
    assert attempts == []
    assert load_orders(path)["pending_notifications"][0]["delivery_state"] == "pending"

    assert drain_pending_notifications(path, **args) == {"отправлено": 1, "ручная_проверка": 0}
    assert len(attempts) == 1
    assert load_orders(path).get("pending_notifications") is None


def test_ack_write_failure_keeps_sending_state_and_prevents_duplicate(tmp_path, monkeypatch):
    path = tmp_path / "playerok.json"
    _create_notification(path)
    real_save = playerok_notifications.save_orders
    save_count = 0

    def fail_ack_save(ledger, target):
        nonlocal save_count
        save_count += 1
        if save_count == 2:
            raise OSError("synthetic acknowledgement write failure")
        real_save(ledger, target)

    monkeypatch.setattr(playerok_notifications, "save_orders", fail_ack_save)
    attempts = []
    args = {
        "order_lock": threading.RLock(),
        "current_chat_id": "42",
        "send": lambda chat_id, text: attempts.append((chat_id, text)) or True,
    }

    assert drain_pending_notifications(path, **args) == {"отправлено": 0, "ручная_проверка": 0}
    assert len(attempts) == 1
    assert load_orders(path)["pending_notifications"][0]["delivery_state"] == "sending"
    assert drain_pending_notifications(path, **args) == {"отправлено": 0, "ручная_проверка": 0}
    assert len(attempts) == 1
