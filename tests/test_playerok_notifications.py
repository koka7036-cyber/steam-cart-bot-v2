"""Synthetic tests for durable Playerok administrator notifications."""

import ast
import html
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import playerok_inbox
from playerok_inbox import drain_pending, enqueue_and_drain
from playerok_orders import (
    acknowledge_pending_notification,
    enqueue_pending_notification,
    load_orders,
    peek_pending_notification,
    save_orders,
    upsert_deal,
    mark_trade_url_received,
    remember_unmatched_trade_message,
)


def test_notification_outbox_round_trips_redacts_and_deduplicates(tmp_path):
    path = tmp_path / "playerok.json"
    ledger = {"orders": {}}

    added = enqueue_pending_notification(
        ledger,
        notification_id="a" * 64,
        chat_id="42",
        text="Playerok: токен=private https://example.test/secret",
    )
    save_orders(ledger, path)
    restored = load_orders(path)

    assert added is True
    assert peek_pending_notification(restored) == {
        "notification_id": "a" * 64,
        "chat_id": "42",
        "text": "Playerok: [секрет скрыт] [URL скрыта]",
        "attempts": 0,
        "retry_after": 0,
        "delivery_state": "pending",
    }
    assert enqueue_pending_notification(
        restored,
        notification_id="a" * 64,
        chat_id="42",
        text="duplicate",
    ) is False
    persisted = path.read_text(encoding="utf-8")
    assert "private" not in persisted
    assert "example.test" not in persisted

    assert acknowledge_pending_notification(restored, "a" * 64) is True
    assert "pending_notifications" not in restored


def test_legacy_notification_without_delivery_state_remains_pending(tmp_path):
    import json

    path = tmp_path / "legacy-playerok.json"
    path.write_text(json.dumps({
        "orders": {},
        "pending_notifications": [{
            "notification_id": "b" * 64,
            "chat_id": "42",
            "text": "Старое ожидающее уведомление",
            "attempts": 0,
            "retry_after": 0,
        }],
    }), encoding="utf-8")

    restored = load_orders(path)

    assert peek_pending_notification(restored)["delivery_state"] == "pending"


def test_notification_retry_is_backed_off_and_does_not_block_event_recovery(tmp_path, monkeypatch):
    path = tmp_path / "playerok.json"
    ledger = {"orders": {}}
    enqueue_pending_notification(
        ledger, notification_id="e" * 64, chat_id="42", text="Ожидает отправки",
    )
    save_orders(ledger, path)
    now = [1000]
    monkeypatch.setattr(time, "time", lambda: now[0])
    attempts = []

    def send(notification):
        attempts.append(notification["notification_id"])
        if len(attempts) == 1:
            return False
        return True

    args = {
        "order_lock": threading.RLock(),
        "inbox_lock": threading.RLock(),
        "handler": lambda _event: True,
        "notification_handler": send,
    }
    assert drain_pending(path, **args) is True
    queued = peek_pending_notification(load_orders(path))
    assert queued["attempts"] == 1
    assert queued["retry_after"] == 1005

    assert drain_pending(path, **args) is True
    assert attempts == ["e" * 64]

    now[0] = 1005
    assert drain_pending(path, **args) is True
    assert attempts == ["e" * 64, "e" * 64]
    assert peek_pending_notification(load_orders(path)) is None


def test_notification_ack_write_failure_quarantines_before_automatic_resend(tmp_path, monkeypatch):
    path = tmp_path / "playerok.json"
    ledger = {"orders": {}}
    enqueue_pending_notification(
        ledger, notification_id="f" * 64, chat_id="42", text="Синтетическое уведомление",
    )
    save_orders(ledger, path)
    real_save = playerok_inbox.save_orders
    save_calls = 0
    sent = []

    def fail_ack_save(current, target):
        nonlocal save_calls
        save_calls += 1
        if save_calls == 2:
            raise OSError("synthetic ack write failure")
        real_save(current, target)

    monkeypatch.setattr(playerok_inbox, "save_orders", fail_ack_save)
    args = {
        "order_lock": threading.RLock(),
        "inbox_lock": threading.RLock(),
        "handler": lambda _event: True,
        "notification_handler": lambda item: sent.append(item["notification_id"]) or True,
    }

    assert drain_pending(path, **args) is False
    assert sent == ["f" * 64]
    assert load_orders(path)["pending_notifications"][0]["delivery_state"] == "sending"

    monkeypatch.setattr(playerok_inbox, "save_orders", real_save)
    assert drain_pending(path, **args) is True
    persisted = load_orders(path)["pending_notifications"]
    assert sent == ["f" * 64]
    assert persisted[0]["delivery_state"] == "manual_review"


def test_notification_transport_exception_is_not_retried_automatically(tmp_path):
    path = tmp_path / "playerok.json"
    ledger = {"orders": {}}
    enqueue_pending_notification(
        ledger, notification_id="9" * 64, chat_id="42", text="Синтетическое уведомление",
    )
    save_orders(ledger, path)
    attempts = []

    def ambiguous_send(notification):
        attempts.append(notification["notification_id"])
        raise TimeoutError("synthetic response timeout after acceptance")

    args = {
        "order_lock": threading.RLock(),
        "inbox_lock": threading.RLock(),
        "handler": lambda _event: True,
        "notification_handler": ambiguous_send,
    }

    assert drain_pending(path, **args) is True
    assert drain_pending(path, **args) is True
    persisted = load_orders(path)["pending_notifications"]
    assert attempts == ["9" * 64]
    assert persisted[0]["delivery_state"] == "manual_review"


@pytest.mark.parametrize("handler_result", [0, "unexpected", [], {}])
def test_unexpected_notification_handler_result_requires_manual_review(tmp_path, handler_result):
    path = tmp_path / "playerok.json"
    ledger = {"orders": {}}
    notification_id = "c" * 64
    enqueue_pending_notification(
        ledger, notification_id=notification_id, chat_id="42", text="Синтетическое уведомление",
    )
    save_orders(ledger, path)
    attempts = []

    def send(notification):
        attempts.append(notification["notification_id"])
        return handler_result

    args = {
        "order_lock": threading.RLock(),
        "inbox_lock": threading.RLock(),
        "handler": lambda _event: True,
        "notification_handler": send,
    }

    assert drain_pending(path, **args) is True
    assert drain_pending(path, **args) is True

    persisted = load_orders(path)["pending_notifications"]
    assert attempts == [notification_id]
    assert len(persisted) == 1
    assert persisted[0]["delivery_state"] == "manual_review"


def test_slow_notification_send_does_not_block_durable_event_ingest(tmp_path):
    from shared_storage_lock import InterProcessFileLock, SharedThreadLock

    path = tmp_path / "playerok.json"
    inbox_lock = InterProcessFileLock(tmp_path / "inbox.lock", timeout=2)
    notification_lock = InterProcessFileLock(tmp_path / "notifications.lock", timeout=0.05)
    order_lock = SharedThreadLock(InterProcessFileLock(tmp_path / "orders.lock", timeout=2))
    ledger = {"orders": {}}
    enqueue_pending_notification(
        ledger, notification_id="a" * 64, chat_id="42", text="Synthetic notification",
    )
    save_orders(ledger, path)
    send_started = threading.Event()
    release_send = threading.Event()
    notification_calls = []
    first_result = []
    second_result = []

    def handle_event(event):
        with order_lock:
            current = load_orders(path)
            upsert_deal(
                current["orders"], deal_id=event["deal_id"], status=event["status"],
                item_id=event["item_id"], item_name=event["item_name"],
                chat_id=event["chat_id"], sets=event["sets"], event_type=event["event_type"],
            )
            save_orders(current, path)
        return True

    def slow_send(_notification):
        notification_calls.append("started")
        send_started.set()
        assert release_send.wait(timeout=3)
        return True

    def drain_initial_notification():
        first_result.append(drain_pending(
            path,
            order_lock=order_lock,
            inbox_lock=inbox_lock,
            notification_lock=notification_lock,
            handler=handle_event,
            notification_handler=slow_send,
        ))

    first = threading.Thread(target=drain_initial_notification)
    first.start()
    assert send_started.wait(timeout=2)

    second = threading.Thread(target=lambda: second_result.append(enqueue_and_drain(
        {
            "event_type": "ITEM_PAID", "deal_id": "new-deal", "status": "paid",
            "item_id": "item-1", "item_name": "Synthetic item", "chat_id": "chat-1",
            "sets": 1, "has_trade_url": False,
        },
        path,
        order_lock=order_lock,
        inbox_lock=inbox_lock,
        notification_lock=notification_lock,
        handler=handle_event,
        notification_handler=slow_send,
    )))
    second.start()
    second.join(timeout=3)

    try:
        assert not second.is_alive()
        assert second_result == [True]
        assert load_orders(path)["orders"]["new-deal"]["platform_status"] == "paid"
        assert notification_calls == ["started"]
    finally:
        release_send.set()
        first.join(timeout=3)

    assert not first.is_alive()
    assert first_result == [True]
    assert peek_pending_notification(load_orders(path)) is None


def test_notification_backlog_is_bounded_per_dispatch_pass(tmp_path):
    path = tmp_path / "playerok.json"
    ledger = {"orders": {}}
    for index in range(25):
        enqueue_pending_notification(
            ledger,
            notification_id=f"{index + 1:064x}",
            chat_id="42",
            text=f"Ожидает отправки {index}",
        )
    save_orders(ledger, path)
    attempts = []

    def send(notification):
        attempts.append(notification["notification_id"])

    assert drain_pending(
        path,
        order_lock=threading.RLock(),
        inbox_lock=threading.RLock(),
        handler=lambda _event: True,
        notification_handler=send,
    ) is True
    assert len(attempts) == 10
    assert len(load_orders(path)["pending_notifications"]) == 15


def test_deferred_notification_does_not_block_later_ready_notifications(tmp_path, monkeypatch):
    from playerok_orders import defer_pending_notification

    path = tmp_path / "playerok.json"
    ledger = {"orders": {}}
    enqueue_pending_notification(
        ledger, notification_id="a" * 64, chat_id="42", text="Отложенное уведомление",
    )
    enqueue_pending_notification(
        ledger, notification_id="b" * 64, chat_id="42", text="Готовое уведомление",
    )
    assert defer_pending_notification(ledger, "a" * 64, retry_after=2000) == 1
    save_orders(ledger, path)
    monkeypatch.setattr(time, "time", lambda: 1000)
    sent = []

    assert drain_pending(
        path,
        order_lock=threading.RLock(),
        inbox_lock=threading.RLock(),
        handler=lambda _event: True,
        notification_handler=lambda item: sent.append(item["notification_id"]),
    ) is True

    assert sent == ["b" * 64]
    remaining = load_orders(path)["pending_notifications"]
    assert [item["notification_id"] for item in remaining] == ["a" * 64]


def test_failed_notification_attempts_are_bounded_per_dispatch_pass(tmp_path, monkeypatch):
    path = tmp_path / "playerok.json"
    ledger = {"orders": {}}
    for index in range(25):
        enqueue_pending_notification(
            ledger,
            notification_id=f"{index + 1:064x}",
            chat_id="42",
            text=f"Ожидает отправки {index}",
        )
    save_orders(ledger, path)
    monkeypatch.setattr(time, "time", lambda: 1000)
    attempts = []

    def fail(notification):
        attempts.append(notification["notification_id"])
        return False

    assert drain_pending(
        path,
        order_lock=threading.RLock(),
        inbox_lock=threading.RLock(),
        handler=lambda _event: True,
        notification_handler=fail,
    ) is True

    remaining = load_orders(path)["pending_notifications"]
    assert len(attempts) == 10
    assert len(remaining) == 25
    assert all(item["retry_after"] == 1005 for item in remaining[:10])


def test_notification_retry_delay_grows_and_has_a_fixed_cap():
    from playerok_inbox import _notification_retry_delay

    assert [_notification_retry_delay(attempt) for attempt in range(1, 9)] == [
        5, 10, 20, 40, 80, 160, 300, 300,
    ]


def test_real_playerok_handler_keeps_notification_durable_after_delivery_failure(tmp_path, monkeypatch):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    path = tmp_path / "playerok.json"
    namespace = {
        "load_json": lambda *_: {"admin_id": 42},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": path,
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders,
        "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal,
        "mark_trade_url_received": mark_trade_url_received,
        "remember_unmatched_trade_message": remember_unmatched_trade_message,
        "logging": Mock(),
        "html": html,
        "bot": SimpleNamespace(send_message=Mock()),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    handler = namespace["handle_playerok_event"]
    now = [1000]
    monkeypatch.setattr(time, "time", lambda: now[0])
    attempts = []

    def send(notification):
        attempts.append(notification["notification_id"])
        if len(attempts) == 1:
            return False
        return True

    args = {
        "order_lock": threading.RLock(),
        "inbox_lock": threading.RLock(),
        "handler": handler,
        "notification_handler": send,
    }
    event = {"event_type": "ITEM_PAID", "deal_id": "deal-1", "status": "PAID", "sets": 1}

    assert enqueue_and_drain(event, path, **args) is True
    persisted = load_orders(path)
    assert persisted["orders"]["deal-1"]["platform_status"] == "paid"
    assert peek_pending_notification(persisted) is not None
    assert not persisted.get("pending_events")

    retry_args = {**args, "handler": handler}
    assert drain_pending(path, **retry_args) is True
    assert len(attempts) == 1
    now[0] += 5
    assert drain_pending(path, **retry_args) is True
    assert attempts[0] == attempts[1]
    assert peek_pending_notification(load_orders(path)) is None


def test_notification_sender_refuses_to_message_a_former_admin():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "send_playerok_admin_notification"
    )
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 7},
        "DB_FILE": "unused",
        "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    assert namespace["send_playerok_admin_notification"]({
        "chat_id": "42", "text": "Синтетическое уведомление",
    }) is False
    bot.send_message.assert_not_called()


def test_bot_event_and_startup_paths_both_dispatch_pending_notifications():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    functions = {
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"queue_playerok_event", "drain_playerok_pending_events"}
    }
    queue = next(node for node in functions if node.name == "queue_playerok_event")
    recovery = next(node for node in functions if node.name == "drain_playerok_pending_events")
    event_dispatch = Mock(return_value=True)
    recovery_dispatch = Mock(return_value=True)
    handler = Mock()
    notifier = Mock(return_value=True)
    namespace = {
        "enqueue_and_drain_playerok_event": event_dispatch,
        "drain_playerok_pending": recovery_dispatch,
        "PLAYEROK_ORDERS_FILE": "synthetic-ledger.json",
        "playerok_orders_lock": object(),
        "playerok_inbox_lock": object(),
        "playerok_notification_lock": object(),
        "handle_playerok_event": handler,
        "send_playerok_admin_notification": notifier,
    }
    exec(compile(ast.Module(body=[queue, recovery], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["queue_playerok_event"]({"event_type": "ITEM_PAID"})
    namespace["drain_playerok_pending_events"]()

    assert event_dispatch.call_args.kwargs["notification_handler"] is notifier
    assert recovery_dispatch.call_args.kwargs["notification_handler"] is notifier
    assert event_dispatch.call_args.kwargs["notification_lock"] is namespace["playerok_notification_lock"]
    assert recovery_dispatch.call_args.kwargs["notification_lock"] is namespace["playerok_notification_lock"]


@pytest.mark.parametrize("data", [
    {"orders": {}, "pending_notifications": [{"notification_id": "bad", "chat_id": "42", "text": "x"}]},
    {"orders": {}, "pending_notifications": [{"notification_id": "c" * 64, "chat_id": "https://bad", "text": "x"}]},
    {"orders": {}, "pending_notifications": [{"notification_id": "c" * 64, "chat_id": "42", "text": "x", "token": "secret"}]},
])
def test_corrupt_notification_outbox_is_rejected_without_rewriting(tmp_path, data):
    path = tmp_path / "playerok.json"
    import json

    original = json.dumps(data)
    path.write_text(original, encoding="utf-8")

    with pytest.raises(ValueError):
        load_orders(path)

    assert path.read_text(encoding="utf-8") == original
