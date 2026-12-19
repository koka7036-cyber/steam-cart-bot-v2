"""Behavior tests for Playerok order tracking.

These tests intentionally use only synthetic deal data and never contact Playerok.
"""
import ast
import html
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from playerok_orders import (
    active_orders_for_chat,
    map_item_to_sets,
    load_orders,
    save_orders,
    enqueue_pending_notification,
    list_pending_events,
    list_pending_notifications,
    mark_trade_url_received,
    normalize_platform_status,
    playerok_notification_id,
    queue_pending_event,
    summarize_orders,
    upsert_deal,
)
from playerok_notifications import drain_pending_notifications


def _install_playerok_notification_support(namespace):
    namespace.setdefault("enqueue_pending_notification", enqueue_pending_notification)
    namespace.setdefault("playerok_notification_id", playerok_notification_id)

    def drain():
        ledger = namespace["load_playerok_orders"](namespace["PLAYEROK_ORDERS_FILE"])
        pending = ledger.get("pending_notifications", [])
        bot_client = namespace.get("bot")
        changed = False
        for item in list(pending):
            if item.get("delivery_state") != "pending":
                continue
            item["delivery_state"] = "sending"
            changed = True
            try:
                if bot_client is None:
                    raise RuntimeError("synthetic Telegram client unavailable")
                bot_client.send_message(item["chat_id"], item["text"], parse_mode="HTML")
            except Exception:
                item["delivery_state"] = "manual_review"
            else:
                pending.remove(item)
        if changed:
            namespace["save_playerok_orders"](ledger, namespace["PLAYEROK_ORDERS_FILE"])

    namespace.setdefault("drain_playerok_admin_notifications", drain)


def test_item_mapping_requires_explicit_unique_listing_ids():
    assert map_item_to_sets("item-one", "item-one", "item-five") == 1
    assert map_item_to_sets("item-five", "item-one", "item-five") == 5
    assert map_item_to_sets("unknown", "item-one", "item-five") is None
    assert map_item_to_sets("same", "same", "same") is None


def test_duplicate_paid_event_does_not_duplicate_order_or_change_it():
    orders = {}
    first, created, changed = upsert_deal(
        orders,
        deal_id="deal-123",
        status="PAID",
        item_id="item-one",
        item_name="Steam card set x1",
        chat_id="chat-4",
        sets=1,
        event_type="ITEM_PAID",
    )
    assert created is True
    assert changed is True
    same, created_again, changed_again = upsert_deal(
        orders,
        deal_id="deal-123",
        status="PAID",
        item_id="item-one",
        item_name="Steam card set x1",
        chat_id="chat-4",
        sets=1,
        event_type="NEW_DEAL",
    )
    assert same["deal_id"] == first["deal_id"]
    assert created_again is False
    assert changed_again is False
    assert len(orders) == 1


def test_older_paid_event_cannot_regress_sent_or_confirmed_deal():
    orders = {}
    upsert_deal(
        orders, deal_id="d1", status="PAID", item_id="i1",
        chat_id="c1", sets=1, event_type="ITEM_PAID",
    )
    upsert_deal(
        orders, deal_id="d1", status="SENT", item_id="i1",
        chat_id="c1", sets=1, event_type="ITEM_SENT",
    )
    record, _, changed = upsert_deal(
        orders, deal_id="d1", status="PAID", item_id="i1",
        chat_id="c1", sets=1, event_type="ITEM_PAID",
    )
    assert record["platform_status"] == "sent"
    assert changed is False


def test_unknown_listing_is_held_for_manual_review():
    orders = {}
    record, created, _ = upsert_deal(
        orders,
        deal_id="deal-unknown",
        status="PAID",
        item_id="item-missing-mapping",
        item_name="Unknown lot",
        chat_id="chat-10",
        sets=None,
        event_type="ITEM_PAID",
    )
    assert created is True
    assert record["fulfillment_status"] == "needs_review"
    assert record["sets"] is None


def test_trade_link_event_matches_only_one_open_order_and_never_stores_url():
    orders = {}
    upsert_deal(
        orders, deal_id="d1", status="PAID", item_id="i1",
        chat_id="chat-one", sets=1, event_type="ITEM_PAID",
    )
    record, result = mark_trade_url_received(orders, chat_id="chat-one")
    assert result == "recorded"
    assert record["trade_url_received"] is True
    assert record["fulfillment_status"] == "manual_review"
    assert "trade_url" not in record
    assert "token" not in record
    assert active_orders_for_chat(orders, "chat-one") == [record]


def test_trade_link_is_not_assigned_when_chat_has_multiple_open_deals():
    orders = {}
    for deal_id in ("d1", "d2"):
        upsert_deal(
            orders, deal_id=deal_id, status="PAID", item_id="i1",
            chat_id="same-chat", sets=1, event_type="ITEM_PAID",
        )
    record, result = mark_trade_url_received(orders, chat_id="same-chat")
    assert record is None
    assert result == "ambiguous"
    assert all(not row["trade_url_received"] for row in orders.values())


def test_trade_link_without_open_deal_requires_manual_matching():
    record, result = mark_trade_url_received({}, chat_id="no-order")
    assert record is None
    assert result == "unmatched"


def test_status_normalization_handles_enums_and_unknown_values():
    class Status:
        name = "CONFIRMED_AUTOMATICALLY"

    assert normalize_platform_status(Status()) == "confirmed"
    assert normalize_platform_status("DEAL_HAS_PROBLEM") == "problem"
    assert normalize_platform_status("ROLLED_BACK") == "rolled_back"
    assert normalize_platform_status("random-new-status") == "unknown"


def test_summary_counts_orders_without_revenue_estimates():
    orders = {}
    upsert_deal(
        orders, deal_id="d1", status="PAID", item_id="i1",
        chat_id="c1", sets=1, event_type="ITEM_PAID",
    )
    upsert_deal(
        orders, deal_id="d2", status="PAID", item_id="unknown",
        chat_id="c2", sets=None, event_type="ITEM_PAID",
    )
    upsert_deal(
        orders, deal_id="d3", status="CONFIRMED", item_id="i5",
        chat_id="c3", sets=5, event_type="DEAL_CONFIRMED",
    )
    upsert_deal(
        orders, deal_id="d4", status="PROBLEM_RESOLVED", item_id="i4",
        chat_id="c4", sets=1, event_type="DEAL_PROBLEM_RESOLVED",
    )
    summary = summarize_orders(orders)
    assert summary["total"] == 4
    assert summary["paid"] == 1
    assert summary["confirmed"] == 1
    assert summary["needs_review"] == 2
    assert "revenue" not in summary


def test_restart_recovery_preserves_order_state_and_blocks_regression(tmp_path):
    target = tmp_path / "playerok_orders.json"
    orders = {}
    record, _, _ = upsert_deal(
        orders, deal_id="restart-deal", status="PAID", item_id="item-one",
        chat_id="chat-restart", sets=1, event_type="ITEM_PAID",
    )
    save_orders({"orders": orders}, target)

    recovered = load_orders(target)["orders"]
    assert recovered["restart-deal"]["platform_status"] == "paid"
    assert recovered["restart-deal"]["fulfillment_status"] == "awaiting_trade_url"

    record, _, changed = upsert_deal(
        recovered, deal_id="restart-deal", status="SENT", item_id="item-one",
        chat_id="chat-restart", sets=1, event_type="ITEM_SENT",
    )
    assert changed is True
    assert record["platform_status"] == "sent"
    save_orders({"orders": recovered}, target)

    restarted_again = load_orders(target)["orders"]
    record, _, changed = upsert_deal(
        restarted_again, deal_id="restart-deal", status="PAID", item_id="item-one",
        chat_id="chat-restart", sets=1, event_type="ITEM_PAID",
    )
    assert record["platform_status"] == "sent"
    assert changed is False
    assert restarted_again["restart-deal"]["fulfillment_status"] == "sent"


def test_new_message_event_spool_preserves_digest_and_deduplicates_replay(tmp_path):
    target = tmp_path / "playerok_orders.json"
    event = {
        "event_type": "NEW_MESSAGE", "deal_id": None, "status": "unknown",
        "item_id": None, "item_name": None, "chat_id": "chat-1", "sets": None,
        "has_trade_url": True, "seen_at": 100, "message_id_digest": "a" * 64,
    }

    first_event_id = queue_pending_event(event, target)
    replay_event_id = queue_pending_event({**event, "seen_at": 101}, target)
    later_event_id = queue_pending_event(
        {**event, "seen_at": 102, "message_id_digest": "b" * 64}, target,
    )
    events = [event for _, event in list_pending_events(target)]

    assert replay_event_id == first_event_id
    assert later_event_id != first_event_id
    assert len(events) == 2
    assert {event["message_id_digest"] for event in events} == {"a" * 64, "b" * 64}
    assert "message-1" not in repr(events)


def test_atomic_ledger_save_strips_unapproved_fields_and_trade_urls(tmp_path):
    from playerok_orders import load_orders, save_orders

    target = tmp_path / "playerok_orders.json"
    link = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=private-token"
    save_orders(
        {
            "orders": {
                "d1": {
                    "deal_id": "d1",
                    "platform_status": "paid",
                    "fulfillment_status": "manual_review",
                    "sets": 1,
                    "trade_url_received": True,
                    "trade_url": link,
                    "message_text": link,
                    "session_token": "secret-session-token",
                }
            }
        },
        target,
    )
    raw = target.read_text(encoding="utf-8")
    saved = load_orders(target)["orders"]["d1"]
    assert link not in raw
    assert "private-token" not in raw
    assert "secret-session-token" not in raw
    assert "trade_url" not in saved
    assert "message_text" not in saved
    assert "session_token" not in saved


def test_listing_name_redacts_urls_before_persistence():
    orders = {}
    record, _, _ = upsert_deal(
        orders,
        deal_id="d-url",
        status="PAID",
        item_id="item-one",
        item_name="Steam cards https://steamcommunity.com/tradeoffer/new/?token=never-store",
        chat_id="c-url",
        sets=1,
    )
    assert "tradeoffer/new" not in record["item_name"]
    assert "never-store" not in record["item_name"]


def test_monitor_without_token_stays_disabled_without_network():
    from playerok_monitor import PlayerokMonitor

    monitor = PlayerokMonitor(token="", one_set_item_id="i1", five_set_item_id="i5")
    assert monitor.start() is False
    status = monitor.status()
    assert status["state"] == "not_configured"
    assert status["auto_delivery"] is False


def test_problem_deal_is_not_used_for_automatic_chat_matching():
    orders = {}
    upsert_deal(
        orders, deal_id="problem-deal", status="PAID", item_id="one",
        chat_id="problem-chat", sets=1, event_type="ITEM_PAID",
    )
    upsert_deal(
        orders, deal_id="problem-deal", status="DEAL_HAS_PROBLEM", item_id="one",
        chat_id="problem-chat", sets=1, event_type="DEAL_HAS_PROBLEM",
    )
    assert active_orders_for_chat(orders, "problem-chat") == []
    assert summarize_orders(orders)["problem"] == 1


def test_corrupted_untrusted_quantity_does_not_crash_ledger_sanitizer(tmp_path):
    from playerok_orders import save_orders, load_orders

    target = tmp_path / "playerok_test_corrupt_tmp.json"
    save_orders(
        {
            "orders": {
                "d-corrupt": {
                    "deal_id": "d-corrupt",
                    "platform_status": "PAID",
                    "fulfillment_status": "needs_review",
                    "sets": ["not", "a", "number"],
                    "trade_url": "https://steamcommunity.com/tradeoffer/new/?token=secret",
                }
            }
        },
        target,
    )
    saved = load_orders(target)["orders"]["d-corrupt"]
    assert saved["sets"] is None
    assert "trade_url" not in saved


def test_listing_id_conflict_stays_in_manual_review_after_late_events():
    orders = {}
    record, _, _ = upsert_deal(
        orders, deal_id="conflict-1", status="PAID", item_id="item-one",
        chat_id="chat-conflict", sets=1, event_type="ITEM_PAID",
    )
    upsert_deal(
        orders, deal_id="conflict-1", status="PAID", item_id="item-five",
        chat_id="chat-conflict", sets=5, event_type="ITEM_PAID",
    )
    assert record["mapping_conflict"] is True
    assert record["fulfillment_status"] == "needs_review"

    upsert_deal(
        orders, deal_id="conflict-1", status="SENT", item_id="item-one",
        chat_id="chat-conflict", sets=1, event_type="ITEM_SENT",
    )
    assert record["fulfillment_status"] == "needs_review"
    assert active_orders_for_chat(orders, "chat-conflict") == []

    matched, result = mark_trade_url_received(orders, chat_id="chat-conflict")
    assert matched is None
    assert result == "unmatched"
    assert record["fulfillment_status"] == "needs_review"
    assert record["trade_url_received"] is False


def test_quantity_conflict_stays_in_manual_review_after_confirmed_event():
    orders = {}
    record, _, _ = upsert_deal(
        orders, deal_id="conflict-2", status="PAID", item_id="item-one",
        chat_id="chat-conflict-2", sets=1, event_type="ITEM_PAID",
    )
    upsert_deal(
        orders, deal_id="conflict-2", status="PAID", item_id="item-one",
        chat_id="chat-conflict-2", sets=5, event_type="ITEM_PAID",
    )
    upsert_deal(
        orders, deal_id="conflict-2", status="CONFIRMED", item_id="item-one",
        chat_id="chat-conflict-2", sets=1, event_type="DEAL_CONFIRMED",
    )
    assert record["mapping_conflict"] is True
    assert record["fulfillment_status"] == "needs_review"
    assert active_orders_for_chat(orders, "chat-conflict-2") == []


def test_unknown_deal_becomes_payable_when_paid_event_arrives():
    orders = {}
    record, _, _ = upsert_deal(orders, deal_id="d", status="unknown", item_id="i", chat_id="c", sets=1)
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", chat_id="c", sets=1)
    assert record["platform_status"] == "paid"
    assert record["fulfillment_status"] == "awaiting_trade_url"


def test_first_problem_resolved_event_is_manual_review():
    record, _, _ = upsert_deal({}, deal_id="d", status="PROBLEM_RESOLVED", sets=1)
    assert record["fulfillment_status"] == "manual_review"


def test_conflicting_open_deal_prevents_matching_another_deal_in_same_chat():
    orders = {}
    upsert_deal(orders, deal_id="d1", status="PAID", item_id="one", chat_id="c", sets=1)
    upsert_deal(orders, deal_id="d1", status="PAID", item_id="five", chat_id="c", sets=5)
    upsert_deal(orders, deal_id="d2", status="PAID", item_id="one", chat_id="c", sets=1)
    record, result = mark_trade_url_received(orders, chat_id="c")
    assert record is None
    assert result == "ambiguous"
    assert orders["d2"]["trade_url_received"] is False


@pytest.mark.parametrize("orders", [
    {"d1": {"deal_id": "d1"}, "d2": "corrupt"},
    {"d1": {"deal_id": "same"}, "d2": {"deal_id": "same"}},
    {"d1": {"deal_id": "d2"}},
])
def test_invalid_ledger_records_are_not_silently_removed_or_overwritten(tmp_path, orders):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": orders})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


def test_long_deal_ids_cannot_collide_by_truncation():
    orders = {}
    with pytest.raises(ValueError):
        upsert_deal(orders, deal_id="x" * 128 + "1", status="PAID", sets=1)
    assert orders == {}


@pytest.mark.parametrize("quantity", [True, 1.0, False])
def test_non_integer_quantity_requires_review(quantity):
    record, _, _ = upsert_deal({}, deal_id="d", status="PAID", sets=quantity)
    assert record["sets"] is None
    assert record["fulfillment_status"] == "needs_review"


def test_sent_unmapped_deal_cannot_receive_trade_link():
    orders = {}
    record, _, _ = upsert_deal(orders, deal_id="d", status="PAID", chat_id="c")
    upsert_deal(orders, deal_id="d", status="SENT", chat_id="c")
    assert mark_trade_url_received(orders, chat_id="c") == (None, "unmatched")
    assert record["trade_url_received"] is False


def test_unknown_deal_blocks_matching_to_paid_deal_in_same_chat():
    orders = {}
    upsert_deal(orders, deal_id="unknown", status="unknown", chat_id="c")
    upsert_deal(orders, deal_id="paid", status="PAID", chat_id="c", sets=1)
    assert mark_trade_url_received(orders, chat_id="c") == (None, "ambiguous")
    assert orders["paid"]["trade_url_received"] is False


def test_unknown_deal_alone_cannot_receive_trade_link():
    orders = {}
    record, _, _ = upsert_deal(orders, deal_id="d", status="unknown", chat_id="c")
    assert mark_trade_url_received(orders, chat_id="c") == (None, "unmatched")
    assert record["trade_url_received"] is False


def test_playerok_callback_signals_ledger_write_failure():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    namespace = {
        "load_json": lambda *_: {"admin_id": 42},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused",
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: {"orders": {}},
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": lambda _event: True,
        "нормализовать_playerok_событие": lambda _event: object(),
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": Mock(side_effect=OSError("test failure")),
        "logging": Mock(),
        "bot": SimpleNamespace(send_message=Mock()),
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    result = namespace["handle_playerok_event"]({"deal_id": "d", "status": "PAID", "sets": 1})
    assert result is False
    namespace["bot"].send_message.assert_called_once()


def test_playerok_telegram_notification_failure_does_not_abort_durable_event(tmp_path):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger_path = tmp_path / "playerok_orders.json"
    save_orders({"orders": {}}, ledger_path)
    enqueued = []
    bot = SimpleNamespace(send_message=Mock(side_effect=RuntimeError("telegram unavailable")))

    def drain_notifications():
        return drain_pending_notifications(
            ledger_path,
            order_lock=threading.RLock(),
            current_chat_id="42",
            send=lambda chat_id, text: bot.send_message(chat_id, text) or True,
            logger=Mock(),
        )

    namespace = {
        "load_json": lambda *_: {"admin_id": 42},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": ledger_path,
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders,
        "upsert_deal": upsert_deal,
        "enqueue_pending_notification": enqueue_pending_notification,
        "playerok_notification_id": playerok_notification_id,
        "drain_playerok_admin_notifications": drain_notifications,
        "_enqueue_playerok_core_event": lambda event: enqueued.append(event) or True,
        "нормализовать_playerok_событие": lambda _event: object(),
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": save_orders,
        "logging": Mock(),
        "html": html,
        "bot": bot,
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    event = {
        "event_type": "ITEM_PAID", "deal_id": "d", "status": "paid",
        "item_id": "one", "sets": 1,
    }
    namespace["handle_playerok_event"](event)
    namespace["handle_playerok_event"](event)

    ledger = load_orders(ledger_path)
    assert ledger["orders"]["d"]["platform_status"] == "paid"
    assert len(enqueued) == 2
    assert bot.send_message.call_count == 1
    pending = ledger.get("pending_notifications", [])
    assert len(pending) == 1
    assert pending[0]["delivery_state"] == "manual_review"
    assert pending[0]["chat_id"] == "42"
    assert "telegram unavailable" not in str(namespace["logging"].warning.call_args).lower()


def test_playerok_payment_after_initial_sync_notifies_admin(tmp_path):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger_path = tmp_path / "playerok_orders.json"
    save_orders({"orders": {}}, ledger_path)
    notifications = []
    lock = threading.RLock()

    def drain_notifications():
        return drain_pending_notifications(
            ledger_path,
            order_lock=lock,
            current_chat_id="42",
            send=lambda chat_id, text: notifications.append((chat_id, text)) or True,
            logger=Mock(),
        )

    namespace = {
        "load_json": lambda *_: {"admin_id": 42},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": ledger_path,
        "playerok_orders_lock": lock,
        "load_playerok_orders": load_orders,
        "upsert_deal": upsert_deal,
        "enqueue_pending_notification": enqueue_pending_notification,
        "playerok_notification_id": playerok_notification_id,
        "drain_playerok_admin_notifications": drain_notifications,
        "_enqueue_playerok_core_event": lambda _event: True,
        "нормализовать_playerok_событие": lambda _event: object(),
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": save_orders,
        "logging": Mock(),
        "html": html,
        "bot": SimpleNamespace(send_message=Mock()),
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    initial_sync = {
        "event_type": "INITIAL_SYNC", "deal_id": "d", "status": "pending",
        "item_id": "one", "sets": 1, "is_initial_sync": True,
    }
    payment = {
        "event_type": "ITEM_PAID", "deal_id": "d", "status": "paid",
        "item_id": "one", "sets": 1,
    }
    assert namespace["handle_playerok_event"](initial_sync) is None
    assert namespace["handle_playerok_event"](payment) is None
    assert namespace["handle_playerok_event"](payment) is None

    assert len(notifications) == 1
    assert notifications[0][0] == "42"
    assert "Статус: <code>paid</code>" in notifications[0][1]
    assert "Автовыдача остаётся выключенной" in notifications[0][1]


def test_playerok_core_outbox_marker_brackets_durable_enqueue():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    saves = []
    enqueued = []

    def save(snapshot, _path):
        saves.append(snapshot["orders"]["d"].get("core_snapshot_sync_pending"))

    def enqueue(_event):
        enqueued.append(ledger["orders"]["d"].get("core_snapshot_sync_pending"))
        return True

    namespace = {
        "load_json": lambda *_: {"admin_id": None},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused",
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": enqueue,
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": save,
        "нормализовать_playerok_событие": lambda _event: object(),
        "logging": Mock(),
        "bot": SimpleNamespace(send_message=Mock()),
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    result = namespace["handle_playerok_event"]({
        "event_type": "ITEM_PAID", "deal_id": "d", "status": "paid",
        "item_id": "one", "sets": 1,
    })

    assert result is None
    assert saves == [True, False]
    assert enqueued == [True]
    assert ledger["orders"]["d"]["core_snapshot_sync_pending"] is False


def test_playerok_core_outbox_marker_survives_enqueue_failure_and_clears_on_retry():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    saves = []
    outcomes = iter((False, True))

    def save(snapshot, _path):
        saves.append(snapshot["orders"]["d"].get("core_snapshot_sync_pending"))

    namespace = {
        "load_json": lambda *_: {"admin_id": None},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused",
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": lambda _event: next(outcomes),
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": save,
        "нормализовать_playerok_событие": lambda _event: object(),
        "logging": Mock(),
        "bot": SimpleNamespace(send_message=Mock()),
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {
        "event_type": "ITEM_PAID", "deal_id": "d", "status": "paid",
        "item_id": "one", "sets": 1,
    }

    assert namespace["handle_playerok_event"](event) is False
    assert ledger["orders"]["d"]["core_snapshot_sync_pending"] is True
    assert namespace["handle_playerok_event"](event) is None
    assert saves == [True, False]
    assert ledger["orders"]["d"]["core_snapshot_sync_pending"] is False


def test_playerok_core_outbox_marker_survives_failure_to_persist_clear():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    saves = []

    def save(snapshot, _path):
        marker = snapshot["orders"]["d"].get("core_snapshot_sync_pending")
        saves.append(marker)
        if len(saves) == 2:
            raise OSError("synthetic clear failure")

    namespace = {
        "load_json": lambda *_: {"admin_id": None},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused",
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": lambda _event: True,
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": save,
        "нормализовать_playerok_событие": lambda _event: object(),
        "logging": Mock(),
        "bot": SimpleNamespace(send_message=Mock()),
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    result = namespace["handle_playerok_event"]({
        "event_type": "ITEM_PAID", "deal_id": "d", "status": "paid",
        "item_id": "one", "sets": 1,
    })

    assert result is False
    assert saves == [True, False]
    assert ledger["orders"]["d"]["core_snapshot_sync_pending"] is True


def test_playerok_older_callback_does_not_clear_newer_outbox_marker():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    newer_snapshot = {}

    def enqueue(_event):
        record = ledger["orders"]["d"]
        record["platform_status"] = "sent"
        record["fulfillment_status"] = "sent"
        record["updated_at"] += 1
        newer_snapshot.update(record)
        return True

    namespace = {
        "load_json": lambda *_: {"admin_id": None},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused",
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": enqueue,
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": Mock(),
        "нормализовать_playerok_событие": lambda _event: object(),
        "logging": Mock(),
        "bot": SimpleNamespace(send_message=Mock()),
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["handle_playerok_event"]({
        "event_type": "ITEM_PAID", "deal_id": "d", "status": "paid",
        "item_id": "one", "sets": 1,
    })

    assert newer_snapshot["core_snapshot_sync_pending"] is True
    assert ledger["orders"]["d"]["core_snapshot_sync_pending"] is True


def test_playerok_dashboard_reads_orders_from_a_valid_ledger():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_text"
    )
    ledger = {"orders": {
        "deal-1": {
            "deal_id": "deal-1", "platform_status": "paid",
            "fulfillment_status": "awaiting_trade_url", "sets": 1,
            "updated_at": 10, "item_name": "Тестовый лот",
        },
    }}
    enqueue_pending_notification(
        ledger, notification_id="b" * 64, chat_id="42", text="Требуется проверка уведомления",
    )
    ledger["pending_notifications"][0]["delivery_state"] = "manual_review"
    log = Mock()
    namespace = {
        "_get_playerok_monitor_status": lambda: {"state": "listening"},
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda _path: ledger,
        "PLAYEROK_ORDERS_FILE": "unused",
        "summarize_orders": summarize_orders,
        "list_pending_notifications": list_pending_notifications,
        "html": html,
        "time": time,
        "logging": log,
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    result = namespace["build_playerok_dashboard_text"](show_orders=True)

    assert "Всего: <b>1</b>" in result
    assert "deal-1" in result
    assert "Тестовый лот" in result
    assert "уведомления: в очереди <b>0</b> | требуют проверки <b>1</b>" in result.lower()
    assert "не удалось прочитать журнал" not in result.lower()
    log.error.assert_not_called()


def test_replayed_quantity_conflict_is_idempotent():
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", sets=1)
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", sets=5)
    _, _, changed = upsert_deal(orders, deal_id="d", status="PAID", item_id="i", sets=5)
    assert changed is False


def test_mapping_conflict_notifies_admin_once():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    upsert_deal(ledger["orders"], deal_id="d", status="PAID", item_id="one", sets=1)
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused",
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": lambda _event: True,
        "нормализовать_playerok_событие": lambda _event: object(),
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": Mock(),
        "logging": Mock(),
        "html": html,
        "bot": bot,
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"deal_id": "d", "status": "PAID", "item_id": "five", "sets": 5}
    namespace["handle_playerok_event"](event)
    namespace["handle_playerok_event"](event)
    bot.send_message.assert_called_once()
    assert "ручн" in bot.send_message.call_args.args[1].lower()


@pytest.mark.parametrize("existing_deal", [False, True])
def test_problem_resolved_notifies_admin_that_manual_review_is_required(existing_deal):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    if existing_deal:
        upsert_deal(ledger["orders"], deal_id="problem-1", status="PAID", item_id="one", sets=1)
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42},
        "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused",
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "upsert_deal": upsert_deal,
        "_enqueue_playerok_core_event": lambda _event: True,
        "нормализовать_playerok_событие": lambda _event: object(),
        "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
        "save_playerok_orders": Mock(),
        "logging": Mock(),
        "html": html,
        "bot": bot,
    }
    _install_playerok_notification_support(namespace)
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["handle_playerok_event"]({
        "event_type": "DEAL_PROBLEM_RESOLVED", "deal_id": "problem-1",
        "status": "problem_resolved", "item_id": "one", "sets": 1,
    })

    assert ledger["orders"]["problem-1"]["fulfillment_status"] == "manual_review"
    bot.send_message.assert_called_once()
    notification = bot.send_message.call_args.args[1]
    assert "problem_resolved" in notification
    assert "ручн" in notification.lower()


@pytest.mark.parametrize(("platform_status", "fulfillment_status"), [
    ("paid", "awaiting_trade_url"),
    ("paid", "manual_review"),
    ("paid", "needs_review"),
    ("sent", "sent"),
    ("confirmed", "confirmed"),
    ("rolled_back", "rolled_back"),
])
def test_playerok_restart_preserves_state_and_ignores_replay(tmp_path, platform_status, fulfillment_status):
    from playerok_orders import load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    callback = compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec")
    target = tmp_path / "playerok_orders.json"

    def new_handler():
        save = Mock(wraps=save_orders)
        notify = Mock()
        namespace = {
            "load_json": lambda *_: {"admin_id": 42},
            "DB_FILE": "unused",
            "PLAYEROK_ORDERS_FILE": target,
            "playerok_orders_lock": threading.RLock(),
            "load_playerok_orders": load_orders,
            "upsert_deal": upsert_deal,
            "_enqueue_playerok_core_event": lambda _event: True,
            "нормализовать_playerok_событие": lambda _event: object(),
            "_process_playerok_core_inbox": lambda _limit: SimpleNamespace(ручная_проверка=0, отложено=0),
            "mark_trade_url_received": mark_trade_url_received,
            "save_playerok_orders": save,
            "logging": Mock(),
            "html": html,
            "bot": SimpleNamespace(send_message=notify),
        }
        _install_playerok_notification_support(namespace)
        exec(callback, namespace)
        return namespace["handle_playerok_event"], save, notify

    sets = None if fulfillment_status == "needs_review" else 1
    paid = {
        "event_type": "ITEM_PAID", "deal_id": "d", "status": "paid",
        "item_id": "one" if sets else "unmapped", "chat_id": "c", "sets": sets,
    }
    message = {"event_type": "NEW_MESSAGE", "chat_id": "c", "has_trade_url": True}
    handle, _, _ = new_handler()
    assert handle(paid) is None
    if fulfillment_status == "manual_review":
        assert handle(message) is None
    if platform_status in {"confirmed", "rolled_back"}:
        # A replayed problem would change a non-terminal deal, unlike a late payment.
        old_problem = {**paid, "event_type": "DEAL_HAS_PROBLEM", "status": "problem"}
        assert handle(old_problem) is None
    if platform_status != "paid":
        assert handle({**paid, "event_type": "DEAL_STATUS_CHANGED", "status": platform_status}) is None
    before_restart = target.read_bytes()

    restarted, save, notify = new_handler()
    restored = load_orders(target)
    record = restored["orders"]["d"]
    assert set(restored["orders"]) == {"d"}
    assert record["platform_status"] == platform_status
    assert record["fulfillment_status"] == fulfillment_status
    assert record["trade_url_received"] is (fulfillment_status == "manual_review")
    assert record["sets"] == sets

    initial_sync = {**paid, "event_type": "INITIAL_SYNC", "is_initial_sync": True}
    assert restarted(initial_sync) is None
    assert restarted(paid) is None
    if fulfillment_status == "manual_review":
        assert restarted(message) is None
    if platform_status in {"confirmed", "rolled_back"}:
        assert restarted(old_problem) is None

    assert load_orders(target) == restored
    assert target.read_bytes() == before_restart
    save.assert_not_called()
    notify.assert_not_called()
