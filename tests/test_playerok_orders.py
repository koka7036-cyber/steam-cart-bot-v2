"""Behavior tests for Playerok order tracking.

These tests intentionally use only synthetic deal data and never contact Playerok.
"""
import ast
import html
import json
import logging
import random
import string
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from playerok_orders import (
    active_orders_for_chat,
    map_item_to_sets,
    mark_trade_url_received,
    normalize_platform_status,
    summarize_orders,
    upsert_deal,
)


def test_generated_playerok_code_routes_buyer_to_supported_telegram_flow():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(
        encoding="utf-8-sig"
    )
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "gen_codes_formatted"
    )
    function.decorator_list = []
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "random": random,
        "string": string,
        "time": time,
        "delivery_lock": threading.RLock(),
        "load_voucher_database": lambda: {"admin_id": 42, "vouchers": {}},
        "save_json": Mock(),
        "DB_FILE": "unused-vouchers.json",
        "BOT_USERNAME": "card_bot_test",
        "bot": bot,
    }
    exec(
        compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"),
        namespace,
    )

    namespace["gen_codes_formatted"](
        SimpleNamespace(
            chat=SimpleNamespace(id=42),
            text="🔵 Коды Playerok (1 сет)",
        )
    )

    message = bot.send_message.call_args.args[1]
    assert "@card_bot_test" in message
    assert "код, затем ссылку" in message
    assert "выдача оттуда не выполняется" in message
    assert "либо просто напишите вашу трейд-ссылку сюда в чат заказа" not in message


def test_item_mapping_requires_explicit_unique_listing_ids():
    assert map_item_to_sets("item-one", "item-one", "item-five") == 1
    assert map_item_to_sets("item-five", "item-one", "item-five") == 5
    assert map_item_to_sets("unknown", "item-one", "item-five") is None
    assert map_item_to_sets("same", "same", "same") is None


@pytest.mark.parametrize("control", ["\n", "\r", "\t", "\x00", "\u2028", "\u2029"])
def test_pending_playerok_event_rejects_control_chars_in_deal_id(control):
    from playerok_orders import _normalize_pending_event

    with pytest.raises(ValueError, match="deal ID"):
        _normalize_pending_event({
            "event_type": "ITEM_PAID",
            "deal_id": f"deal{control}forged-status",
            "status": "PAID",
        })


def test_stopped_monitor_reports_only_valid_mapping_ids(monkeypatch):
    from playerok_orders import _safe_id

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "_get_playerok_monitor_status")
    monkeypatch.setenv("PLAYEROK_ITEM_1_SET_ID", " one ")
    monkeypatch.setenv("PLAYEROK_ITEM_5_SET_ID", "five")
    namespace = {"playerok_monitor": None, "os": __import__("os"), "safe_playerok_id": _safe_id}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    state = namespace["_get_playerok_monitor_status"]()
    assert not state["one_set_mapping_ready"]
    assert state["five_set_mapping_ready"]
    assert not state["mappings_distinct"]


def test_corrupt_ledger_blocks_playerok_listener_before_start(tmp_path, monkeypatch):
    from playerok_orders import load_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "start_playerok_monitor")
    target = tmp_path / "ledger.json"
    original = '{"orders":'
    target.write_text(original, encoding="utf-8")
    monkeypatch.setenv("PLAYEROK_TOKEN", "synthetic")

    class Monitor:
        def __init__(self, **kwargs):
            self.start = Mock()
            self._set_status = Mock()

    namespace = {
        "playerok_monitor": None, "PlayerokMonitor": Monitor, "os": __import__("os"),
        "load_json": Mock(return_value={"admin_id": 202}), "DB_FILE": "vouchers.json",
        "handle_playerok_event": Mock(), "handle_playerok_monitor_status": Mock(),
        "queue_playerok_event": Mock(),
        "drain_playerok_pending_events": Mock(return_value=True),
        "playerok_orders_lock": threading.RLock(), "load_playerok_orders": load_orders,
        "PLAYEROK_ORDERS_FILE": target, "logging": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["start_playerok_monitor"]()
    monitor = namespace["playerok_monitor"]
    monitor.start.assert_not_called()
    monitor._set_status.assert_called_once_with("error", error="LedgerUnavailable")
    assert target.read_text(encoding="utf-8") == original


def test_missing_ledger_does_not_block_playerok_listener_start(tmp_path, monkeypatch):
    from playerok_orders import load_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "start_playerok_monitor")
    monkeypatch.setenv("PLAYEROK_TOKEN", "synthetic")

    class Monitor:
        def __init__(self, **kwargs):
            self.start = Mock()
            self._set_status = Mock()

    namespace = {
        "playerok_monitor": None, "PlayerokMonitor": Monitor, "os": __import__("os"),
        "load_json": Mock(return_value={"admin_id": 202}), "DB_FILE": "vouchers.json",
        "handle_playerok_event": Mock(), "handle_playerok_monitor_status": Mock(),
        "queue_playerok_event": Mock(),
        "drain_playerok_pending_events": Mock(return_value=True),
        "playerok_orders_lock": threading.RLock(), "load_playerok_orders": load_orders,
        "PLAYEROK_ORDERS_FILE": tmp_path / "ledger.json", "logging": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["start_playerok_monitor"]()
    namespace["playerok_monitor"].start.assert_called_once()
    namespace["playerok_monitor"]._set_status.assert_not_called()


def test_playerok_listener_waits_until_admin_is_initialized(monkeypatch):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "start_playerok_monitor")
    monkeypatch.setenv("PLAYEROK_TOKEN", "synthetic")

    class Monitor:
        def __init__(self, **kwargs):
            raise AssertionError("Playerok monitor must not be constructed before admin setup")

    namespace = {
        "playerok_monitor": None, "PlayerokMonitor": Monitor, "os": __import__("os"),
        "load_json": Mock(return_value={"admin_id": None}), "DB_FILE": "vouchers.json",
        "queue_playerok_event": Mock(), "drain_playerok_pending_events": Mock(),
        "handle_playerok_monitor_status": Mock(),
        "logging": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["start_playerok_monitor"]()

    namespace["logging"].info.assert_called_once()
    assert namespace["playerok_monitor"] is None


def test_playerok_monitor_runs_durable_queue_drain_after_periodic_sync(tmp_path, monkeypatch):
    from playerok_orders import load_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "start_playerok_monitor")
    monkeypatch.setenv("PLAYEROK_TOKEN", "synthetic")

    class Monitor:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.start = Mock()
            self._set_status = Mock()

    drain = Mock(return_value=True)
    namespace = {
        "playerok_monitor": None, "PlayerokMonitor": Monitor, "os": __import__("os"),
        "load_json": Mock(return_value={"admin_id": 202}), "DB_FILE": "vouchers.json",
        "handle_playerok_event": Mock(), "handle_playerok_monitor_status": Mock(),
        "queue_playerok_event": Mock(), "drain_playerok_pending_events": drain,
        "playerok_orders_lock": threading.RLock(), "load_playerok_orders": load_orders,
        "PLAYEROK_ORDERS_FILE": tmp_path / "ledger.json", "logging": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["start_playerok_monitor"]()

    monitor = namespace["playerok_monitor"]
    assert monitor.kwargs["on_sync"] is drain
    drain.reset_mock()
    monitor.kwargs["on_sync"]()
    drain.assert_called_once_with()


def test_pending_event_recovery_failure_blocks_playerok_listener(tmp_path, monkeypatch):
    from playerok_orders import enqueue_pending_event, load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "start_playerok_monitor")
    target = tmp_path / "ledger.json"
    ledger = {"orders": {}}
    enqueue_pending_event(ledger, {"event_type": "ITEM_PAID", "deal_id": "pending", "status": "PAID"})
    save_orders(ledger, target)
    monkeypatch.setenv("PLAYEROK_TOKEN", "synthetic")

    class Monitor:
        def __init__(self, **kwargs):
            self.start = Mock()
            self._set_status = Mock()

    namespace = {
        "playerok_monitor": None, "PlayerokMonitor": Monitor, "os": __import__("os"),
        "load_json": Mock(return_value={"admin_id": 202}), "DB_FILE": "vouchers.json",
        "handle_playerok_event": Mock(), "handle_playerok_monitor_status": Mock(),
        "queue_playerok_event": Mock(),
        "drain_playerok_pending_events": Mock(return_value=False),
        "playerok_orders_lock": threading.RLock(), "load_playerok_orders": load_orders,
        "PLAYEROK_ORDERS_FILE": target, "logging": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["start_playerok_monitor"]()
    monitor = namespace["playerok_monitor"]
    monitor.start.assert_not_called()
    monitor._set_status.assert_called_once_with("error", error="PendingEventRecoveryFailed")


def test_notification_recovery_failure_does_not_block_playerok_listener(tmp_path, monkeypatch):
    from playerok_orders import enqueue_pending_notification, load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "start_playerok_monitor")
    target = tmp_path / "ledger.json"
    ledger = {"orders": {}}
    enqueue_pending_notification(
        ledger, notification_id="d" * 64, chat_id="42", text="Ожидает отправки",
    )
    save_orders(ledger, target)
    monkeypatch.setenv("PLAYEROK_TOKEN", "synthetic")

    class Monitor:
        def __init__(self, **kwargs):
            self.start = Mock()
            self._set_status = Mock()

    namespace = {
        "playerok_monitor": None, "PlayerokMonitor": Monitor, "os": __import__("os"),
        "load_json": Mock(return_value={"admin_id": 202}), "DB_FILE": "vouchers.json",
        "handle_playerok_event": Mock(), "handle_playerok_monitor_status": Mock(),
        "queue_playerok_event": Mock(),
        "drain_playerok_pending_events": Mock(return_value=False),
        "playerok_orders_lock": threading.RLock(), "load_playerok_orders": load_orders,
        "PLAYEROK_ORDERS_FILE": target, "logging": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["start_playerok_monitor"]()

    monitor = namespace["playerok_monitor"]
    monitor.start.assert_called_once()
    monitor._set_status.assert_not_called()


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
    summary = summarize_orders(orders)
    assert summary["total"] == 3
    assert summary["paid"] == 1
    assert summary["confirmed"] == 1
    assert summary["needs_review"] == 1
    assert "revenue" not in summary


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


@pytest.mark.parametrize("sets", [0, -1, True, 1.0, "1", ["invalid"]])
def test_corrupt_persisted_quantity_is_not_erased(tmp_path, sets):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {"d": {
        "deal_id": "d", "platform_status": "paid",
        "fulfillment_status": "awaiting_trade_url", "sets": sets,
    }}})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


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


@pytest.mark.parametrize("terminal_status,initial_fulfillment", [
    ("CONFIRMED", "confirmed"),
    ("ROLLED_BACK", "rolled_back"),
])
def test_problem_observed_after_terminal_status_requires_manual_review(terminal_status, initial_fulfillment):
    orders = {}
    record, _, _ = upsert_deal(orders, deal_id="d", status=terminal_status, sets=1)
    assert record["platform_status"] == terminal_status.lower()
    assert record["fulfillment_status"] == initial_fulfillment

    record, _, changed = upsert_deal(orders, deal_id="d", status="PROBLEM", sets=1)

    assert changed is True
    assert record["platform_status"] == terminal_status.lower()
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


@pytest.mark.parametrize("deal_id", [True, ["d"], {"id": "d"}])
def test_non_string_deal_ids_do_not_create_orders(deal_id):
    orders = {}
    with pytest.raises(ValueError):
        upsert_deal(orders, deal_id=deal_id, status="PAID", sets=1)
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
        "save_playerok_orders": Mock(side_effect=OSError("test failure")),
        "logging": Mock(),
        "bot": SimpleNamespace(send_message=Mock()),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    result = namespace["handle_playerok_event"]({"deal_id": "d", "status": "PAID", "sets": 1})
    assert result is False
    namespace["bot"].send_message.assert_called_once()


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
        "save_playerok_orders": Mock(),
        "logging": Mock(),
        "html": html,
        "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"deal_id": "d", "status": "PAID", "item_id": "five", "sets": 5}
    namespace["handle_playerok_event"](event)
    namespace["handle_playerok_event"](event)
    assert len(ledger["pending_notifications"]) == 1
    assert "ручн" in ledger["pending_notifications"][0]["text"].lower()


@pytest.mark.parametrize("status", ["SENT", "CONFIRMED", "ROLLED_BACK", "PROBLEM", "PROBLEM_RESOLVED"])
def test_metadata_only_update_does_not_notify_status_change(tmp_path, status):
    from playerok_orders import load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event")
    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status=status, item_id="i", sets=1)
    save_orders({"orders": orders}, target)
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal, "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["handle_playerok_event"]({
        "deal_id": "d", "status": status, "item_id": "i", "item_name": "Cards", "sets": 1,
    })
    assert load_orders(target)["orders"]["d"]["item_name"] == "Cards"
    bot.send_message.assert_not_called()


def test_status_notification_follows_successful_save(tmp_path):
    from playerok_orders import load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event")
    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", sets=1)
    save_orders({"orders": orders}, target)

    def notify(*args, **kwargs):
        assert load_orders(target)["orders"]["d"]["platform_status"] == "sent"

    bot = SimpleNamespace(send_message=Mock(side_effect=notify))
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal, "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"deal_id": "d", "status": "SENT", "item_id": "i", "sets": 1}
    namespace["handle_playerok_event"](event)
    namespace["handle_playerok_event"](event)
    restored = load_orders(target)
    assert restored["orders"]["d"]["platform_status"] == "sent"
    assert len(restored["pending_notifications"]) == 1
    bot.send_message.assert_not_called()


def test_status_change_and_admin_notification_are_saved_together(tmp_path):
    from playerok_orders import (
        enqueue_pending_notification,
        load_orders,
        playerok_notification_id,
        save_orders,
    )

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event")
    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", sets=1)
    save_orders({"orders": orders}, target)
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal, "logging": Mock(), "html": html,
        "enqueue_pending_notification": enqueue_pending_notification,
        "playerok_notification_id": playerok_notification_id,
        "bot": SimpleNamespace(send_message=Mock()),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"deal_id": "d", "status": "SENT", "item_id": "i", "sets": 1}

    namespace["handle_playerok_event"](event)
    persisted = load_orders(target)
    assert persisted["orders"]["d"]["platform_status"] == "sent"
    assert persisted["pending_notifications"][0]["chat_id"] == "42"
    assert "sent" in persisted["pending_notifications"][0]["text"]

    namespace["handle_playerok_event"](event)
    assert len(load_orders(target)["pending_notifications"]) == 1
    namespace["bot"].send_message.assert_not_called()


@pytest.mark.parametrize("message_ids,expected_saves", [(("m", "m"), 1), (("m1", "m2"), 2)])
def test_concurrent_trade_callbacks_are_serialized(tmp_path, message_ids, expected_saves):
    from concurrent.futures import ThreadPoolExecutor
    from playerok_orders import load_orders, save_orders
    from shared_storage_lock import InterProcessFileLock, SharedThreadLock

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event")
    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", chat_id="c", sets=1)
    save_orders({"orders": orders}, target)
    bot = SimpleNamespace(send_message=Mock())
    save = Mock(wraps=save_orders)
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target,
        "playerok_orders_lock": SharedThreadLock(InterProcessFileLock(tmp_path / "lock")),
        "load_playerok_orders": load_orders, "save_playerok_orders": save,
        "upsert_deal": upsert_deal, "mark_trade_url_received": mark_trade_url_received,
        "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    barrier = threading.Barrier(2, timeout=5)

    def invoke(message_id):
        barrier.wait()
        return namespace["handle_playerok_event"]({
            "event_type": "NEW_MESSAGE", "chat_id": "c", "message_id": message_id, "has_trade_url": True,
        })

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(invoke, message_ids))
    assert results == [None, None]
    restored = load_orders(target)["orders"]["d"]
    assert set(restored["trade_message_ids"]) == set(message_ids)
    assert restored["fulfillment_status"] == "manual_review"
    assert save.call_count == expected_saves
    assert len(load_orders(target)["pending_notifications"]) == 1
    bot.send_message.assert_not_called()


def test_duplicate_json_keys_cannot_silently_discard_orders(tmp_path):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = '{"orders":{"d":{"deal_id":"d","sets":1},"d":{"deal_id":"d","sets":5}}}'
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("data", [
    {"orders": {}, "future_metadata": {"revision": 1}},
    {"orders": {"d": {"deal_id": "d", "future_metadata": "retained"}}},
    {"orders": {"d": {"deal_id": "d", "trade_url": "synthetic-sensitive-field"}}},
])
def test_unknown_stored_fields_are_not_silently_discarded(tmp_path, data):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps(data)
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("field,value", [
    ("created_at", "invalid"),
    ("updated_at", -1),
    ("item_name", {"invalid": "metadata"}),
    ("item_name", "https://example.test/synthetic"),
])
def test_corrupt_stored_metadata_is_not_silently_discarded(tmp_path, field, value):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {"d": {"deal_id": "d", field: value}}})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


def test_conflicting_chat_ids_block_both_chats_after_restart(tmp_path):
    from playerok_orders import load_orders, save_orders

    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", chat_id="c1", sets=1)
    record, _, _ = upsert_deal(orders, deal_id="d", status="PAID", item_id="i", chat_id="c2", sets=1)
    assert record["mapping_conflict"] is True
    upsert_deal(orders, deal_id="other", status="PAID", item_id="i", chat_id="c2", sets=1)
    target = tmp_path / "ledger.json"
    save_orders({"orders": orders}, target)
    restored = load_orders(target)["orders"]
    assert mark_trade_url_received(restored, chat_id="c1") == (None, "unmatched")
    assert mark_trade_url_received(restored, chat_id="c2") == (None, "ambiguous")
    assert restored["other"]["trade_url_received"] is False


def test_distinct_ids_do_not_collapse_internal_whitespace():
    orders = {}
    upsert_deal(orders, deal_id="a  b", status="PAID", sets=1)
    upsert_deal(orders, deal_id="a b", status="PAID", sets=1)
    assert len(orders) == 2


def test_malformed_mapping_conflict_does_not_get_cleared_on_load(tmp_path):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {"d": {
        "deal_id": "d", "platform_status": "paid", "fulfillment_status": "needs_review",
        "mapping_conflict": "true", "sets": 1,
    }}})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


def test_trade_link_with_different_deal_id_is_not_assigned_by_chat():
    orders = {}
    upsert_deal(orders, deal_id="active", status="PAID", chat_id="c", sets=1)
    record, result = mark_trade_url_received(orders, chat_id="c", deal_id="other")
    assert (record, result) == (None, "unmatched")
    assert orders["active"]["trade_url_received"] is False


def test_atomic_replace_failure_preserves_previous_ledger(tmp_path, monkeypatch):
    import playerok_orders

    target = tmp_path / "ledger.json"
    original = '{"orders": {}}'
    target.write_text(original, encoding="utf-8")
    def fail_replace(*_):
        raise OSError("test replace failure")
    monkeypatch.setattr(playerok_orders.os, "replace", fail_replace)
    with pytest.raises(OSError):
        playerok_orders.save_orders({"orders": {"d": {"deal_id": "d"}}}, target)
    assert target.read_text(encoding="utf-8") == original
    assert list(tmp_path.iterdir()) == [target]


def test_transient_ledger_replace_permission_error_is_retried(tmp_path, monkeypatch):
    import playerok_orders

    target = tmp_path / "ledger.json"
    original_replace = playerok_orders.os.replace
    attempts = 0

    def fail_once(source, destination):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise PermissionError("temporary Windows sharing violation")
        return original_replace(source, destination)

    monkeypatch.setattr(playerok_orders.os, "replace", fail_once)

    playerok_orders.save_orders({"orders": {"d": {"deal_id": "d"}}}, target)

    assert attempts == 2
    assert list(playerok_orders.load_orders(target)["orders"]) == ["d"]
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize("stage", ["create", "write", "flush", "fsync", "replace", "invalid"])
def test_atomic_write_failures_preserve_previous_ledger(tmp_path, monkeypatch, stage):
    import playerok_orders

    target = tmp_path / "ledger.json"
    playerok_orders.save_orders({"orders": {"old": {"deal_id": "old"}}}, target)
    original = target.read_bytes()
    payload = {"orders": {"new": {"deal_id": "new"}}}
    if stage == "invalid":
        payload["orders"]["new"]["sets"] = -1
    elif stage == "create":
        monkeypatch.setattr(playerok_orders.tempfile, "mkstemp", Mock(side_effect=PermissionError("synthetic")))
    elif stage in {"fsync", "replace"}:
        monkeypatch.setattr(playerok_orders.os, stage, Mock(side_effect=OSError("synthetic")))
    else:
        fdopen = playerok_orders.os.fdopen

        class FailFile:
            def __init__(self, handle):
                self.handle = handle

            def __enter__(self):
                self.handle.__enter__()
                return self

            def __exit__(self, *args):
                return self.handle.__exit__(*args)

            def write(self, text):
                if stage == "write":
                    raise OSError("synthetic")
                return self.handle.write(text)

            def flush(self):
                raise OSError("synthetic")

            def fileno(self):
                return self.handle.fileno()

        monkeypatch.setattr(playerok_orders.os, "fdopen", lambda *args, **kwargs: FailFile(fdopen(*args, **kwargs)))
    with pytest.raises((OSError, ValueError)):
        playerok_orders.save_orders(payload, target)
    assert target.read_bytes() == original
    assert list(tmp_path.iterdir()) == [target]
    assert list(playerok_orders.load_orders(target)["orders"]) == ["old"]


def test_failed_replace_recovers_previous_trade_and_conflict_across_two_reloads(tmp_path, monkeypatch):
    import playerok_orders

    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", chat_id="c", sets=1)
    mark_trade_url_received(orders, chat_id="c", message_id="m")
    upsert_deal(orders, deal_id="d", status="PAID", item_id="other", chat_id="c", sets=1)
    playerok_orders.save_orders({"orders": orders}, target)
    original = target.read_bytes()
    updated = playerok_orders.load_orders(target)
    upsert_deal(updated["orders"], deal_id="d", status="CONFIRMED", item_id="i", chat_id="c", sets=1)
    with monkeypatch.context() as patch:
        patch.setattr(playerok_orders.os, "replace", Mock(side_effect=OSError("synthetic failure")))
        with pytest.raises(OSError):
            playerok_orders.save_orders(updated, target)
    for iteration in range(2):
        recovered = playerok_orders.load_orders(target)
        assert recovered["orders"]["d"] == orders["d"]
        assert recovered["orders"]["d"]["platform_status"] == "paid"
        assert recovered["orders"]["d"]["mapping_conflict"] is True
        assert mark_trade_url_received(recovered["orders"], chat_id="c", message_id="m") == (None, "duplicate")
        _, created, changed = upsert_deal(
            recovered["orders"], deal_id="d", status="PAID", item_id="i", chat_id="c", sets=1
        )
        assert not created and not changed
        assert target.read_bytes() == original
        if iteration == 0:
            playerok_orders.save_orders(recovered, target)
    assert list(tmp_path.iterdir()) == [target]


def test_replayed_pending_event_cannot_regress_paid_deal():
    orders = {}
    record, _, _ = upsert_deal(orders, deal_id="d", status="PENDING", sets=1)
    upsert_deal(orders, deal_id="d", status="PAID", sets=1)
    _, _, changed = upsert_deal(orders, deal_id="d", status="PENDING", sets=1)
    assert record["platform_status"] == "paid"
    assert changed is False


@pytest.mark.parametrize("first,second", [("PENDING", "PAID"), ("PAID", "PENDING")])
def test_paid_survives_pending_order_and_reload(tmp_path, first, second):
    from playerok_orders import load_orders, save_orders

    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status=first, item_id="i", chat_id="c", sets=1)
    save_orders({"orders": orders}, target)
    ledger = load_orders(target)
    record, created, changed = upsert_deal(
        ledger["orders"], deal_id="d", status=second, item_id="i", chat_id="c", sets=1
    )
    assert not created
    assert record["platform_status"] == "paid"
    assert changed is (first == "PENDING")
    if changed:
        save_orders(ledger, target)
    restored = load_orders(target)
    record, created, changed = upsert_deal(
        restored["orders"], deal_id="d", status="PENDING", item_id="i", chat_id="c", sets=1
    )
    assert not created and not changed
    assert record["platform_status"] == "paid"


def test_normal_order_progression_survives_reload(tmp_path):
    from playerok_orders import load_orders, save_orders

    target = tmp_path / "ledger.json"
    ledger = {"orders": {}}
    for status in ("PENDING", "PAID"):
        record, _, _ = upsert_deal(
            ledger["orders"], deal_id="d", status=status, item_id="i", chat_id="c", sets=1
        )
        save_orders(ledger, target)
        ledger = load_orders(target)
    assert (record["platform_status"], record["fulfillment_status"]) == ("paid", "awaiting_trade_url")
    assert mark_trade_url_received(ledger["orders"], chat_id="c", message_id="m")[1] == "recorded"
    assert ledger["orders"]["d"]["fulfillment_status"] == "manual_review"
    save_orders(ledger, target)
    for status in ("SENT", "CONFIRMED"):
        ledger = load_orders(target)
        upsert_deal(ledger["orders"], deal_id="d", status=status, item_id="i", chat_id="c", sets=1)
        save_orders(ledger, target)
    record = load_orders(target)["orders"]["d"]
    assert (record["platform_status"], record["fulfillment_status"]) == ("confirmed", "confirmed")
    assert record["trade_url_received"] is True
    assert record["trade_message_ids"] == ["m"]


@pytest.mark.parametrize("current,late", [
    ("PAID", "PENDING"),
    ("SENT", "PAID"),
    ("CONFIRMED", "PAID"),
    ("CONFIRMED", "PENDING"),
    ("CONFIRMED", "SENT"),
    ("CONFIRMED", "ROLLED_BACK"),
    ("ROLLED_BACK", "CONFIRMED"),
    ("ROLLED_BACK", "PROBLEM_RESOLVED"),
])
def test_late_status_callback_after_reload_does_not_save_or_notify(tmp_path, current, late):
    from playerok_orders import load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status=current, item_id="i", chat_id="c", sets=1)
    save_orders({"orders": orders}, target)
    original = target.read_bytes()
    save = Mock(wraps=save_orders)
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save,
        "upsert_deal": upsert_deal, "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"deal_id": "d", "status": late, "item_id": "i", "chat_id": "c", "sets": 1}
    namespace["handle_playerok_event"](event)
    namespace["handle_playerok_event"](event)
    assert load_orders(target)["orders"]["d"] == orders["d"]
    assert target.read_bytes() == original
    save.assert_not_called()
    bot.send_message.assert_not_called()


@pytest.mark.parametrize("status", ["SENT", "CONFIRMED", "ROLLED_BACK", "PROBLEM_RESOLVED"])
def test_late_trade_link_is_not_bound_to_closed_deal_after_reload(tmp_path, status):
    from playerok_orders import load_orders, save_orders

    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status=status, item_id="i", chat_id="c", sets=1)
    save_orders({"orders": orders}, target)
    ledger = load_orders(target)
    assert mark_trade_url_received(ledger["orders"], chat_id="c", deal_id="d", message_id="m") == (None, "unmatched")
    assert ledger["orders"]["d"] == orders["d"]


@pytest.mark.parametrize("current,incoming,expected_fulfillment", [
    ("SENT", "PROBLEM_RESOLVED", "manual_review"),
    ("PROBLEM_RESOLVED", "PROBLEM", "problem"),
])
def test_unversioned_problem_events_remain_ambiguous_after_reload(tmp_path, current, incoming, expected_fulfillment):
    from playerok_orders import load_orders, save_orders

    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status=current, item_id="i", chat_id="c", sets=1)
    save_orders({"orders": orders}, target)
    ledger = load_orders(target)
    record, created, changed = upsert_deal(
        ledger["orders"], deal_id="d", status=incoming, item_id="i", chat_id="c", sets=1
    )
    assert not created and changed
    assert record["platform_status"] == incoming.lower()
    assert record["fulfillment_status"] == expected_fulfillment
    assert active_orders_for_chat(ledger["orders"], "c") == []


def test_problem_resolved_notifies_admin_once():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    upsert_deal(ledger["orders"], deal_id="d", status="PROBLEM", sets=1)
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused", "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger, "upsert_deal": upsert_deal,
        "save_playerok_orders": Mock(), "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"deal_id": "d", "status": "PROBLEM_RESOLVED", "sets": 1}
    namespace["handle_playerok_event"](event)
    namespace["handle_playerok_event"](event)
    assert len(ledger["pending_notifications"]) == 1
    assert "ручн" in ledger["pending_notifications"][0]["text"].lower()


@pytest.mark.parametrize("initial_status,expected_status,expected_fulfillment", [
    ("CONFIRMED", "confirmed", "manual_review"),
    ("PAID", "problem", "problem"),
])
def test_problem_escalation_notifies_admin_once(initial_status, expected_status, expected_fulfillment):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    upsert_deal(ledger["orders"], deal_id="d", status=initial_status, sets=1)
    bot = SimpleNamespace(send_message=Mock())
    save = Mock()
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused", "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger, "upsert_deal": upsert_deal,
        "save_playerok_orders": save, "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"deal_id": "d", "status": "PROBLEM", "sets": 1}
    namespace["handle_playerok_event"](event)
    namespace["handle_playerok_event"](event)

    assert ledger["orders"]["d"]["platform_status"] == expected_status
    assert ledger["orders"]["d"]["fulfillment_status"] == expected_fulfillment
    assert len(ledger["pending_notifications"]) == 1
    assert ledger["pending_notifications"][0]["notification_id"]
    assert "ручн" in ledger["pending_notifications"][0]["text"].lower()
    assert save.call_count == 1
    bot.send_message.assert_not_called()


@pytest.mark.parametrize("sequence,expected", [
    (["PAID", "PENDING", "SENT", "PAID"], ("sent", "sent")),
    (["PAID", "CONFIRMED", "PENDING"], ("confirmed", "confirmed")),
    (["PAID", "ROLLED_BACK", "SENT"], ("rolled_back", "rolled_back")),
    (["PAID", "PROBLEM", "PROBLEM_RESOLVED", "PAID"], ("problem_resolved", "manual_review")),
])
def test_lifecycle_replay_across_restarts(tmp_path, sequence, expected):
    from playerok_orders import load_orders, save_orders

    target = tmp_path / "ledger.json"
    for status in sequence:
        ledger = load_orders(target)
        upsert_deal(ledger["orders"], deal_id="d", status=status, item_id="i", chat_id="c", sets=1)
        save_orders(ledger, target)
    record = load_orders(target)["orders"]["d"]
    assert (record["platform_status"], record["fulfillment_status"]) == expected
    assert mark_trade_url_received({"d": record}, chat_id="c") == (None, "unmatched")


@pytest.mark.parametrize("current,expected", [
    ("unknown", ("unknown", "pending", "paid", "sent", "confirmed", "rolled_back", "problem", "problem_resolved")),
    ("pending", ("pending", "pending", "paid", "sent", "confirmed", "rolled_back", "problem", "problem_resolved")),
    ("paid", ("paid", "paid", "paid", "sent", "confirmed", "rolled_back", "problem", "problem_resolved")),
    ("sent", ("sent", "sent", "sent", "sent", "confirmed", "rolled_back", "problem", "problem_resolved")),
    ("confirmed", ("confirmed",) * 8),
    ("rolled_back", ("rolled_back",) * 8),
    ("problem", ("problem", "problem", "problem", "problem", "confirmed", "rolled_back", "problem", "problem_resolved")),
    ("problem_resolved", ("problem_resolved", "problem_resolved", "problem_resolved", "problem_resolved",
                          "confirmed", "rolled_back", "problem", "problem_resolved")),
])
def test_platform_transition_matrix_and_duplicate_after_reload(tmp_path, current, expected):
    from playerok_orders import load_orders, save_orders

    events = ("unknown", "pending", "paid", "sent", "confirmed", "rolled_back", "problem", "problem_resolved")
    for event, result in zip(events, expected):
        target = tmp_path / (event + ".json")
        orders = {}
        upsert_deal(orders, deal_id="d", status=current, item_id="i", chat_id="c", sets=1)
        save_orders({"orders": orders}, target)
        ledger = load_orders(target)
        record, created, changed = upsert_deal(
            ledger["orders"], deal_id="d", status=event, item_id="i", chat_id="c", sets=1
        )
        assert not created and record["platform_status"] == result
        assert changed is (
            current != result
            or (current in {"confirmed", "rolled_back"} and event == "problem")
        )
        if current in {"confirmed", "rolled_back"} and event == "problem":
            assert record["fulfillment_status"] == "manual_review"
        save_orders(ledger, target)
        ledger = load_orders(target)
        _, created, changed = upsert_deal(
            ledger["orders"], deal_id="d", status=event, item_id="i", chat_id="c", sets=1
        )
        assert not created and not changed


@pytest.mark.parametrize("status, sets, trade_link, conflict", [
    ("PENDING", 1, False, False),
    ("PAID", 1, False, False),
    ("PAID", 1, True, False),
    ("PROBLEM", 1, True, False),
    ("PROBLEM_RESOLVED", 1, True, False),
    ("SENT", 1, True, False),
    ("CONFIRMED", 1, True, False),
    ("ROLLED_BACK", 1, True, False),
    ("PAID", None, False, False),
    ("PAID", 1, True, True),
])
def test_identical_recovery_is_idempotent_across_two_reloads(
    tmp_path, monkeypatch, status, sets, trade_link, conflict
):
    import playerok_orders

    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", chat_id="c", sets=sets)
    if trade_link:
        assert mark_trade_url_received(orders, chat_id="c", message_id="m")[1] == "recorded"
    if conflict:
        upsert_deal(orders, deal_id="d", status="PAID", item_id="other", chat_id="c", sets=sets)
    upsert_deal(orders, deal_id="d", status=status, item_id="i", chat_id="c", sets=sets)
    playerok_orders.save_orders({"orders": orders}, target)
    original = target.read_bytes()
    replace = Mock(wraps=playerok_orders.os.replace)
    monkeypatch.setattr(playerok_orders.os, "replace", replace)
    for iteration in range(2):
        ledger = playerok_orders.load_orders(target)
        record, created, changed = upsert_deal(
            ledger["orders"], deal_id="d", status=status, item_id="i", chat_id="c", sets=sets
        )
        assert not created and not changed
        assert record == orders["d"]
        if trade_link:
            assert mark_trade_url_received(ledger["orders"], chat_id="c", message_id="m") == (None, "duplicate")
        assert target.read_bytes() == original
        if iteration == 0:
            playerok_orders.save_orders(ledger, target)
            assert target.read_bytes() == original
            replace.reset_mock()
    replace.assert_not_called()


@pytest.mark.parametrize("status", ["NEW_FUTURE_STATUS", "", 42])
def test_unknown_stored_platform_status_is_not_erased_on_recovery(tmp_path, status):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {"d": {
        "deal_id": "d", "platform_status": status, "fulfillment_status": "awaiting_trade_url",
        "chat_id": "c", "sets": 1,
    }}})
    target.write_text(original, encoding="utf-8")
    for _ in range(2):
        with pytest.raises(ValueError):
            load_orders(target)
        assert target.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("status", [None, "unknown"])
def test_missing_or_canonical_unknown_platform_status_remains_compatible(tmp_path, status):
    from playerok_orders import load_orders

    record = {"deal_id": "d", "fulfillment_status": "unknown"}
    if status is not None:
        record["platform_status"] = status
    target = tmp_path / "ledger.json"
    target.write_text(json.dumps({"orders": {"d": record}}), encoding="utf-8")
    assert load_orders(target)["orders"]["d"]["platform_status"] == "unknown"
    assert load_orders(target)["orders"]["d"]["platform_status"] == "unknown"


@pytest.mark.parametrize("status,expected", [("SENT", "sent"), ("PROBLEM_RESOLVED", "manual_review")])
@pytest.mark.parametrize("trade_link", [False, True])
def test_recovered_mapping_respects_closed_status_after_restart(tmp_path, status, expected, trade_link):
    from playerok_orders import load_orders, save_orders

    target = tmp_path / "ledger.json"
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", item_id="i", chat_id="c")
    if trade_link:
        assert mark_trade_url_received(orders, chat_id="c", message_id="m")[1] == "recorded"
    upsert_deal(orders, deal_id="d", status=status, item_id="i", chat_id="c")
    save_orders({"orders": orders}, target)
    restored = load_orders(target)
    record, created, changed = upsert_deal(
        restored["orders"], deal_id="d", status=status, item_id="i", chat_id="c", sets=1
    )
    assert not created and changed
    assert record["platform_status"] == status.lower()
    assert record["fulfillment_status"] == expected
    assert active_orders_for_chat(restored["orders"], "c") == []
    save_orders(restored, target)
    restored = load_orders(target)
    record, created, changed = upsert_deal(
        restored["orders"], deal_id="d", status=status, item_id="i", chat_id="c", sets=1
    )
    assert not created and not changed
    assert record["fulfillment_status"] == expected


@pytest.mark.parametrize("status,sets", [("PROBLEM", 1), ("PAID", None), ("PROBLEM_RESOLVED", 1)])
def test_initial_sync_notifies_admin_about_new_review_deals(status, sets):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    ledger = {"orders": {}}
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": "unused", "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger, "upsert_deal": upsert_deal,
        "save_playerok_orders": Mock(), "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"deal_id": "d", "status": status, "sets": sets, "is_initial_sync": True}
    namespace["handle_playerok_event"](event)
    namespace["handle_playerok_event"](event)
    assert len(ledger["pending_notifications"]) == 1
    assert "ручн" in ledger["pending_notifications"][0]["text"].lower()


@pytest.mark.parametrize("record", [
    {"deal_id": "", "trade_url_received": False},
    {"deal_id": "d", "trade_url_received": "true"},
])
def test_corrupt_delivery_identity_or_flag_does_not_get_overwritten(tmp_path, record):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {"d": record}})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("field", ["chat_id", "item_id"])
def test_corrupt_stored_mapping_id_does_not_get_discarded(tmp_path, field):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {
        "uncertain": {"deal_id": "uncertain", "platform_status": "paid",
                      "fulfillment_status": "awaiting_trade_url", "chat_id": "c",
                      "item_id": "item", "sets": 1, field: " c "},
        "other": {"deal_id": "other", "platform_status": "paid",
                  "fulfillment_status": "awaiting_trade_url", "chat_id": "c", "sets": 1},
    }})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


def test_padded_deal_id_is_rejected_instead_of_colliding():
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", sets=1)
    with pytest.raises(ValueError):
        upsert_deal(orders, deal_id=" d ", status="PAID", sets=1)
    assert list(orders) == ["d"]


def test_unknown_mapped_deal_blocks_link_matching_in_shared_chat():
    orders = {}
    upsert_deal(orders, deal_id="unknown", status="unknown", chat_id="c", sets=1)
    upsert_deal(orders, deal_id="paid", status="PAID", chat_id="c", sets=1)
    assert mark_trade_url_received(orders, chat_id="c") == (None, "ambiguous")
    assert orders["paid"]["trade_url_received"] is False


def test_unrecognized_fulfillment_blocks_link_matching_in_shared_chat(tmp_path):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    target.write_text(json.dumps({"orders": {
        "uncertain": {"deal_id": "uncertain", "platform_status": "paid",
                      "fulfillment_status": "unknown", "chat_id": "c", "sets": 1},
        "paid": {"deal_id": "paid", "platform_status": "paid",
                 "fulfillment_status": "awaiting_trade_url", "chat_id": "c", "sets": 1},
    }}), encoding="utf-8")
    orders = load_orders(target)["orders"]
    assert mark_trade_url_received(orders, chat_id="c") == (None, "ambiguous")


def test_unrecognized_fulfillment_is_not_overwritten_on_load(tmp_path):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {"d": {"deal_id": "d", "fulfillment_status": "unexpected"}}})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("error_field", ["last_sync_error", "last_event_error"])
def test_monitor_notification_is_warning_when_processing_incomplete(error_field):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_monitor_status"
    )
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["handle_playerok_monitor_status"]({"state": "listening", error_field: "TestError"})
    assert bot.send_message.call_args.args[1].startswith("⚠️")


@pytest.mark.parametrize(("state", "expected"), [
    ("reconnecting", "повторное подключение"),
    ("authentication_error", "проверьте токен"),
    ("stopping", "останавливаю слушатель"),
    ("stopped", "слушатель остановлен"),
])
def test_monitor_recovery_states_notify_admin_in_russian(state, expected):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_monitor_status"
    )
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["handle_playerok_monitor_status"]({"state": state, "last_error": "UnauthorizedError"})

    message = bot.send_message.call_args.args[1].lower()
    assert expected in message
    assert "автовыдача выключена" in message or "не выполняет" in message


def test_playerok_dashboard_displays_reconnect_state_and_delay():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_text"
    )
    status = {
        "state": "reconnecting", "last_error": "TimeoutError", "retry_in_seconds": 20,
        "one_set_mapping_ready": True, "five_set_mapping_ready": True,
        "mappings_distinct": True,
    }
    namespace = {
        "_get_playerok_monitor_status": lambda: status,
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: {"orders": {}},
        "PLAYEROK_ORDERS_FILE": "unused", "summarize_orders": summarize_orders,
        "logging": logging, "html": html, "time": time,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    dashboard = namespace["build_playerok_dashboard_text"]()

    assert "Повторное подключение" in dashboard
    assert "Следующая попытка подключения: примерно через <b>20</b> сек." in dashboard


def test_playerok_dashboard_labels_stopping_state_in_russian():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_text"
    )
    namespace = {
        "_get_playerok_monitor_status": lambda: {
            "state": "stopping", "one_set_mapping_ready": True,
            "five_set_mapping_ready": True, "mappings_distinct": True,
        },
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: {"orders": {}},
        "PLAYEROK_ORDERS_FILE": "unused", "summarize_orders": summarize_orders,
        "logging": logging, "html": html, "time": time,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    assert "Остановка слушателя" in namespace["build_playerok_dashboard_text"]()


def test_playerok_dashboard_lists_ambiguous_notifications_as_read_only_manual_review():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_text"
    )
    ledger = {
        "orders": {},
        "pending_notifications": [{
            "notification_id": "a" * 64,
            "chat_id": "42",
            "text": "Сверьте <b>сделку</b> с сообщением в Telegram",
            "attempts": 0,
            "retry_after": 0,
            "delivery_state": "manual_review",
        }],
    }
    namespace = {
        "_get_playerok_monitor_status": lambda: {
            "state": "listening", "one_set_mapping_ready": True,
            "five_set_mapping_ready": True, "mappings_distinct": True,
        },
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "PLAYEROK_ORDERS_FILE": "unused", "summarize_orders": summarize_orders,
        "logging": logging, "html": html, "time": time,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    text = namespace["build_playerok_dashboard_text"](show_notifications=True)

    assert "Уведомления для ручной сверки: <b>1</b>" in text
    assert "aaaaaaaaaaaa" in text
    assert "Сверьте &lt;b&gt;сделку&lt;/b&gt; с сообщением в Telegram" in text
    assert "автоматический повтор запрещён" in text


def test_playerok_dashboard_does_not_cut_html_escape_entity_midway():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_text"
    )
    raw_text = ("a" * 277) + "<unsafe>"
    ledger = {
        "orders": {},
        "pending_notifications": [{
            "notification_id": "a" * 64, "chat_id": "42", "text": raw_text,
            "attempts": 0, "retry_after": 0, "delivery_state": "manual_review",
        }],
    }
    namespace = {
        "_get_playerok_monitor_status": lambda: {
            "state": "listening", "one_set_mapping_ready": True,
            "five_set_mapping_ready": True, "mappings_distinct": True,
        },
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "PLAYEROK_ORDERS_FILE": "unused", "summarize_orders": summarize_orders,
        "logging": logging, "html": html, "time": time,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    text = namespace["build_playerok_dashboard_text"](show_notifications=True)

    assert "&lt;" not in text
    assert "&l" not in text
    assert "&lt;unsafe&gt;" not in text


def test_playerok_dashboard_prioritizes_interrupted_sending_over_older_reviews():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_text"
    )
    ledger = {
        "orders": {},
        "pending_notifications": [
            {
                "notification_id": f"{index + 1:064x}", "chat_id": "42",
                "text": f"Старая сверка {index}", "delivery_state": "manual_review",
            }
            for index in range(6)
        ] + [{
            "notification_id": "f" * 64, "chat_id": "42",
            "text": "Последняя попытка, прерванная во время отправки", "delivery_state": "sending",
        }],
    }
    namespace = {
        "_get_playerok_monitor_status": lambda: {
            "state": "listening", "one_set_mapping_ready": True,
            "five_set_mapping_ready": True, "mappings_distinct": True,
        },
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": lambda *_: ledger,
        "PLAYEROK_ORDERS_FILE": "unused", "summarize_orders": summarize_orders,
        "logging": logging, "html": html, "time": time,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    text = namespace["build_playerok_dashboard_text"](show_notifications=True)
    second_page = namespace["build_playerok_dashboard_text"](
        show_notifications=True, notification_page=1
    )

    assert "Последняя попытка, прерванная во время отправки" in text
    assert "Показаны записи 1–5 из 7." in text
    assert "отправка прервана" in text
    assert "Страница 2 из 2" in second_page
    assert "Показаны записи 6–7 из 7." in second_page
    assert "Старая сверка 4" in second_page
    assert "Старая сверка 5" in second_page
    assert "Последняя попытка, прерванная во время отправки" not in second_page


def test_playerok_dashboard_does_not_report_empty_review_queue_on_read_error():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_text"
    )
    namespace = {
        "_get_playerok_monitor_status": lambda: {"state": "stopped"},
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": Mock(side_effect=OSError("synthetic read failure")),
        "PLAYEROK_ORDERS_FILE": "unused", "summarize_orders": summarize_orders,
        "logging": logging, "html": html, "time": time,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    text = namespace["build_playerok_dashboard_text"](show_notifications=True)

    assert "Уведомления для ручной сверки: <b>неизвестно</b>" in text
    assert "Очередь не прочитана; список недоступен." in text
    assert "Уведомлений для ручной сверки нет." not in text


def test_playerok_notification_review_count_fails_closed_on_ledger_errors():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "_playerok_notification_review_count"
    )
    loader = Mock(return_value={"pending_notifications": "повреждённая очередь"})
    namespace = {
        "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": loader,
        "PLAYEROK_ORDERS_FILE": "unused",
        "logging": logging,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    assert namespace["_playerok_notification_review_count"]() is None
    loader.return_value = {"pending_notifications": [None]}
    assert namespace["_playerok_notification_review_count"]() is None
    loader.side_effect = OSError("synthetic read failure")
    assert namespace["_playerok_notification_review_count"]() is None


def test_playerok_manual_review_dashboard_callback_is_admin_only():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "playerok_dashboard_callback"
    )
    function.decorator_list = []
    dashboard = Mock(return_value="Синтетическая панель")
    bot = SimpleNamespace(
        answer_callback_query=Mock(), edit_message_text=Mock(),
    )
    namespace = {
        "load_json": Mock(return_value={"admin_id": 42}), "DB_FILE": "unused",
        "build_playerok_dashboard_text": dashboard,
        "build_playerok_dashboard_markup": Mock(return_value="markup"),
        "_playerok_notification_review_count": Mock(return_value=10),
        "bot": bot, "logging": logging,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    def call(user_id, data="podash_notifications"):
        return SimpleNamespace(
            id="callback-id", data=data,
                message=SimpleNamespace(chat=SimpleNamespace(id=42), message_id=7),
            from_user=SimpleNamespace(id=user_id),
        )

    namespace["playerok_dashboard_callback"](call(99))
    dashboard.assert_not_called()
    bot.edit_message_text.assert_not_called()

    namespace["playerok_dashboard_callback"](call(42))
    dashboard.assert_called_once_with(
        show_orders=False, show_notifications=True, notification_page=0,
    )
    bot.edit_message_text.assert_called_once()
    assert bot.answer_callback_query.call_args.args[1] == "Список уведомлений обновлён."

    dashboard.reset_mock()
    bot.edit_message_text.reset_mock()
    namespace["playerok_dashboard_callback"](call(42, "podash_notifications_page_1"))
    dashboard.assert_called_once_with(
        show_orders=False, show_notifications=True, notification_page=1,
    )
    assert bot.edit_message_text.call_args.kwargs["reply_markup"] == "markup"
    assert bot.answer_callback_query.call_args.args[1] == "Страница 2 из 2."

    dashboard.reset_mock()
    bot.edit_message_text.reset_mock()
    namespace["_playerok_notification_review_count"].return_value = 0
    namespace["playerok_dashboard_callback"](call(42, "podash_notifications_page_1"))
    dashboard.assert_called_once_with(
        show_orders=False, show_notifications=True, notification_page=0,
    )
    assert bot.answer_callback_query.call_args.args[1] == "Страница 1 из 1."

    dashboard.reset_mock()
    bot.edit_message_text.reset_mock()
    bot.answer_callback_query.reset_mock()
    namespace["_playerok_notification_review_count"].return_value = None
    namespace["playerok_dashboard_callback"](call(42))
    dashboard.assert_not_called()
    bot.edit_message_text.assert_not_called()
    bot.answer_callback_query.assert_called_once_with(
        "callback-id",
        "Не удалось прочитать очередь уведомлений Playerok. Повторите позже.",
        show_alert=True,
    )

    bot.answer_callback_query.reset_mock()
    namespace["playerok_dashboard_callback"](call(42, "podash_notifications_page_200"))
    dashboard.assert_not_called()
    bot.edit_message_text.assert_not_called()
    assert bot.answer_callback_query.call_args.args[1] == "Некорректный номер страницы."


def test_playerok_dashboard_keyboard_exposes_manual_review_button():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_markup"
    )
    buttons = []

    class InlineMarkup:
        def __init__(self, **_kwargs):
            pass

        def add(self, *items):
            buttons.extend(items)

    namespace = {
        "types": SimpleNamespace(
            InlineKeyboardMarkup=InlineMarkup,
            InlineKeyboardButton=lambda text, callback_data: SimpleNamespace(
                text=text, callback_data=callback_data,
            ),
        ),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["build_playerok_dashboard_markup"]()

    assert any(item.callback_data == "podash_notifications" for item in buttons)


def test_playerok_dashboard_keyboard_pages_manual_review_notifications():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "build_playerok_dashboard_markup"
    )
    rows = []

    class InlineMarkup:
        def __init__(self, **_kwargs):
            pass

        def add(self, *_items):
            pass

        def row(self, *items):
            rows.extend(items)

    namespace = {
        "types": SimpleNamespace(
            InlineKeyboardMarkup=InlineMarkup,
            InlineKeyboardButton=lambda text, callback_data: SimpleNamespace(
                text=text, callback_data=callback_data,
            ),
        ),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["build_playerok_dashboard_markup"](notification_page=0, notification_pages=2)
    assert [item.callback_data for item in rows] == ["podash_notifications_page_1"]

    rows.clear()
    namespace["build_playerok_dashboard_markup"](notification_page=1, notification_pages=2)
    assert [item.callback_data for item in rows] == ["podash_notifications_page_0"]


def test_bot_shutdown_calls_playerok_stop_with_bounded_timeout():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    shutdown = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "stop_playerok_monitor"
    )
    monitor = SimpleNamespace(stop=Mock(return_value=False))
    namespace = {"playerok_monitor": monitor, "logging": logging}
    exec(compile(ast.Module(body=[shutdown], type_ignores=[]), "bot.py", "exec"), namespace)

    assert namespace["stop_playerok_monitor"]() is False
    monitor.stop.assert_called_once_with(timeout=15.0)
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "stop_playerok_monitor"
        for try_node in ast.walk(module)
        if isinstance(try_node, ast.Try)
        for node in ast.walk(ast.Module(body=try_node.finalbody, type_ignores=[]))
    )


def test_ledger_commit_and_notification_outbox_are_idempotent_on_replay(tmp_path):
    from playerok_orders import load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    target = tmp_path / "ledger.json"
    send_message = Mock()
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal, "logging": Mock(), "html": html,
        "bot": SimpleNamespace(send_message=send_message),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    event = {"event_type": "ITEM_PAID", "deal_id": "d", "status": "PAID", "sets": 1}
    namespace["handle_playerok_event"](event)
    assert load_orders(target)["orders"]["d"]["platform_status"] == "paid"
    assert len(load_orders(target)["pending_notifications"]) == 1
    namespace["handle_playerok_event"](event)
    assert len(load_orders(target)["pending_notifications"]) == 1
    send_message.assert_not_called()


def test_admin_notifications_are_staged_for_multiple_events(tmp_path):
    import asyncio
    from playerok_monitor import PlayerokMonitor
    from playerok_orders import load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(node for node in ast.parse(source).body
                    if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event")
    target = tmp_path / "ledger.json"
    send = Mock()
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal, "logging": Mock(), "html": html,
        "bot": SimpleNamespace(send_message=send),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    monitor = PlayerokMonitor(token="synthetic", on_event=namespace["handle_playerok_event"])

    async def dispatch():
        for index in (1, 2):
            await monitor._dispatch_event({
                "event_type": "ITEM_PAID", "deal_id": f"d{index}", "status": "PAID",
                "sets": 1, "seen_at": index,
            })

    asyncio.run(dispatch())
    assert set(load_orders(target)["orders"]) == {"d1", "d2"}
    assert len(load_orders(target)["pending_notifications"]) == 2
    send.assert_not_called()
    assert monitor.status()["last_event_error"] is None
    assert monitor.status()["last_event_at"] == 2


def test_truncated_ledger_is_not_overwritten_on_reload(tmp_path):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = '{"orders":{"d":{"deal_id":"d"'
    target.write_text(original, encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


def test_replayed_chat_message_cannot_be_applied_to_later_deal_after_restart(tmp_path):
    from playerok_orders import load_orders, save_orders

    target = tmp_path / "ledger.json"
    ledger = {"orders": {}}
    upsert_deal(ledger["orders"], deal_id="old", status="PAID", chat_id="c", sets=1)
    assert mark_trade_url_received(ledger["orders"], chat_id="c", message_id="msg-1")[1] == "recorded"
    upsert_deal(ledger["orders"], deal_id="old", status="CONFIRMED", chat_id="c", sets=1)
    upsert_deal(ledger["orders"], deal_id="new", status="PAID", chat_id="c", sets=1)
    save_orders(ledger, target)

    restored = load_orders(target)["orders"]
    assert mark_trade_url_received(restored, chat_id="c", message_id="msg-1")[1] == "duplicate"
    assert restored["new"]["trade_url_received"] is False


def test_duplicate_message_ids_in_ledger_are_not_overwritten(tmp_path):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {
        "a": {"deal_id": "a", "chat_id": "c", "trade_url_received": True, "trade_message_ids": ["msg"]},
        "b": {"deal_id": "b", "chat_id": "c", "trade_url_received": True, "trade_message_ids": ["msg"]},
    }})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


def test_distinct_trade_message_is_remembered_even_after_link_was_received(tmp_path):
    from playerok_orders import load_orders, save_orders

    orders = {}
    upsert_deal(orders, deal_id="old", status="PAID", chat_id="c", sets=1)
    assert mark_trade_url_received(orders, chat_id="c", message_id="m1")[1] == "recorded"
    assert mark_trade_url_received(orders, chat_id="c", message_id="m2")[1] == "recorded_repeat"
    target = tmp_path / "ledger.json"
    save_orders({"orders": orders}, target)
    assert mark_trade_url_received(load_orders(target)["orders"], chat_id="c", message_id="m2")[1] == "duplicate"


def test_replayed_monitor_message_is_not_bound_to_new_deal_after_restart(tmp_path):
    from playerok_orders import load_orders, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    target = tmp_path / "ledger.json"
    ledger = {"orders": {}}
    upsert_deal(ledger["orders"], deal_id="old", status="PAID", chat_id="c", sets=1)
    save_orders(ledger, target)
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal, "mark_trade_url_received": mark_trade_url_received,
        "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    message = {"event_type": "NEW_MESSAGE", "chat_id": "c", "message_id": "m1", "has_trade_url": True}
    namespace["handle_playerok_event"](message)
    assert len(load_orders(target)["pending_notifications"]) == 1
    ledger = load_orders(target)
    upsert_deal(ledger["orders"], deal_id="old", status="CONFIRMED", chat_id="c", sets=1)
    upsert_deal(ledger["orders"], deal_id="new", status="PAID", chat_id="c", sets=1)
    save_orders(ledger, target)
    namespace["handle_playerok_event"](message)
    restored = load_orders(target)["orders"]
    assert restored["new"]["trade_url_received"] is False
    assert len(load_orders(target)["pending_notifications"]) == 1
    bot.send_message.assert_not_called()


@pytest.mark.parametrize("message_ids", [None, [], ["m", "m"], ["https://example.test/secret"]])
def test_corrupt_trade_message_ids_do_not_overwrite_ledger(tmp_path, message_ids):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {"d": {
        "deal_id": "d", "chat_id": "c", "trade_url_received": True,
        "trade_message_ids": message_ids,
    }}})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


def test_replayed_unmatched_message_is_not_bound_to_later_deal(tmp_path):
    from playerok_orders import load_orders, remember_unmatched_trade_message, save_orders

    target = tmp_path / "ledger.json"
    ledger = {"orders": {}}
    assert mark_trade_url_received(ledger["orders"], chat_id="c", message_id="m1")[1] == "unmatched"
    remember_unmatched_trade_message(ledger, chat_id="c", message_id="m1")
    save_orders(ledger, target)
    restored = load_orders(target)
    upsert_deal(restored["orders"], deal_id="new", status="PAID", chat_id="c", sets=1)
    assert mark_trade_url_received(
        restored["orders"], chat_id="c", message_id="m1",
        unmatched_messages=restored["unmatched_trade_messages"],
    )[1] == "duplicate"
    assert restored["orders"]["new"]["trade_url_received"] is False


@pytest.mark.parametrize("ambiguous", [False, True])
def test_unmatched_monitor_event_is_saved_and_deduplicated_after_restart(tmp_path, ambiguous):
    from playerok_orders import load_orders, remember_unmatched_trade_message, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    target = tmp_path / "ledger.json"
    ledger = {"orders": {}}
    if ambiguous:
        for deal_id in ("a", "b"):
            upsert_deal(ledger["orders"], deal_id=deal_id, status="PAID", chat_id="c", sets=1)
    save_orders(ledger, target)
    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save_orders,
        "upsert_deal": upsert_deal, "mark_trade_url_received": mark_trade_url_received,
        "remember_unmatched_trade_message": remember_unmatched_trade_message,
        "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    message = {"event_type": "NEW_MESSAGE", "chat_id": "c", "message_id": "m1", "has_trade_url": True}
    namespace["handle_playerok_event"](message)
    ledger = load_orders(target)
    assert ledger["unmatched_trade_messages"] == [{"chat_id": "c", "message_id": "m1"}]
    if ambiguous:
        for deal_id in ("a", "b"):
            upsert_deal(ledger["orders"], deal_id=deal_id, status="CONFIRMED", chat_id="c", sets=1)
    upsert_deal(ledger["orders"], deal_id="new", status="PAID", chat_id="c", sets=1)
    save_orders(ledger, target)
    namespace["handle_playerok_event"](message)
    assert load_orders(target)["orders"]["new"]["trade_url_received"] is False
    assert len(load_orders(target)["pending_notifications"]) == 1
    bot.send_message.assert_not_called()


@pytest.mark.parametrize("unmatched", [
    None, [{"chat_id": "c", "message_id": "m", "text": "not permitted"}],
    [{"chat_id": "c", "message_id": "m"}, {"chat_id": "c", "message_id": "m"}],
])
def test_corrupt_unmatched_message_data_is_not_overwritten(tmp_path, unmatched):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = json.dumps({"orders": {}, "unmatched_trade_messages": unmatched})
    target.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        load_orders(target)
    assert target.read_text(encoding="utf-8") == original


def test_unmatched_message_write_failure_preserves_ledger_and_can_be_retried(tmp_path):
    from playerok_orders import load_orders, remember_unmatched_trade_message, save_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    target = tmp_path / "ledger.json"
    save_orders({"orders": {}}, target)
    original = target.read_bytes()
    save = Mock(side_effect=[OSError("synthetic write failure"), None])

    def save_with_failure(data, path):
        save()
        save_orders(data, path)

    bot = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": load_orders, "save_playerok_orders": save_with_failure,
        "upsert_deal": upsert_deal, "mark_trade_url_received": mark_trade_url_received,
        "remember_unmatched_trade_message": remember_unmatched_trade_message,
        "logging": Mock(), "html": html, "bot": bot,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    message = {"event_type": "NEW_MESSAGE", "chat_id": "c", "message_id": "m1", "has_trade_url": True}
    assert namespace["handle_playerok_event"](message) is False
    assert target.read_bytes() == original
    namespace["handle_playerok_event"](message)
    assert load_orders(target)["unmatched_trade_messages"] == [{"chat_id": "c", "message_id": "m1"}]
    namespace["handle_playerok_event"](message)
    assert save.call_count == 2
    assert bot.send_message.call_count == 1
    assert len(load_orders(target)["pending_notifications"]) == 1


def test_unmatched_trade_message_history_fails_closed_at_capacity(monkeypatch):
    import playerok_orders
    from playerok_orders import PlayerokHistoryCapacityError

    monkeypatch.setattr(playerok_orders, "MAX_UNMATCHED_TRADE_MESSAGES", 1)
    ledger = {"orders": {}}
    playerok_orders.remember_unmatched_trade_message(ledger, chat_id="c", message_id="m1")

    with pytest.raises(PlayerokHistoryCapacityError):
        playerok_orders.remember_unmatched_trade_message(ledger, chat_id="c", message_id="m2")

    assert ledger["unmatched_trade_messages"] == [{"chat_id": "c", "message_id": "m1"}]


def test_trade_message_deduplication_history_fails_closed_at_capacity(monkeypatch):
    import playerok_orders
    from playerok_orders import PlayerokHistoryCapacityError

    monkeypatch.setattr(playerok_orders, "MAX_TRADE_MESSAGE_IDS_PER_DEAL", 1)
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", chat_id="c", sets=1)
    assert mark_trade_url_received(orders, chat_id="c", message_id="m1")[1] == "recorded"

    with pytest.raises(PlayerokHistoryCapacityError):
        mark_trade_url_received(orders, chat_id="c", message_id="m2")

    assert orders["d"]["trade_message_ids"] == ["m1"]


def test_conflicting_chat_history_fails_closed_at_capacity(monkeypatch):
    import playerok_orders
    from playerok_orders import PlayerokHistoryCapacityError

    monkeypatch.setattr(playerok_orders, "MAX_CONFLICTING_CHAT_IDS_PER_DEAL", 1)
    orders = {}
    upsert_deal(orders, deal_id="d", status="PAID", chat_id="c1", sets=1)
    upsert_deal(orders, deal_id="d", status="PAID", chat_id="c2", sets=1)

    with pytest.raises(PlayerokHistoryCapacityError):
        upsert_deal(orders, deal_id="d", status="PAID", chat_id="c3", sets=1)

    assert orders["d"]["conflicting_chat_ids"] == ["c2"]


@pytest.mark.parametrize("limit_name,data", [
    (
        "MAX_UNMATCHED_TRADE_MESSAGES",
        {"orders": {}, "unmatched_trade_messages": [
            {"chat_id": "c", "message_id": "m1"},
            {"chat_id": "c", "message_id": "m2"},
        ]},
    ),
    (
        "MAX_TRADE_MESSAGE_IDS_PER_DEAL",
        {"orders": {"d": {
            "deal_id": "d", "platform_status": "paid", "fulfillment_status": "manual_review",
            "item_id": "i", "item_name": None, "chat_id": "c", "sets": 1,
            "trade_url_received": True, "trade_message_ids": ["m1", "m2"],
            "created_at": 1, "updated_at": 1,
        }}},
    ),
    (
        "MAX_CONFLICTING_CHAT_IDS_PER_DEAL",
        {"orders": {"d": {
            "deal_id": "d", "platform_status": "paid", "fulfillment_status": "needs_review",
            "item_id": "i", "item_name": None, "chat_id": "c1", "sets": 1,
            "trade_url_received": False, "mapping_conflict": True,
            "conflicting_chat_ids": ["c2", "c3"], "created_at": 1, "updated_at": 1,
        }}},
    ),
])
def test_oversized_persisted_history_is_rejected_without_rewriting(tmp_path, monkeypatch, limit_name, data):
    import playerok_orders

    monkeypatch.setattr(playerok_orders, limit_name, 1)
    path = tmp_path / "ledger.json"
    original = json.dumps(data)
    path.write_text(original, encoding="utf-8")

    with pytest.raises(ValueError):
        playerok_orders.load_orders(path)

    assert path.read_text(encoding="utf-8") == original


def test_history_capacity_error_has_safe_actionable_russian_message():
    from playerok_orders import PlayerokHistoryCapacityError

    error = PlayerokHistoryCapacityError("unmatched_trade_messages", limit=10)

    assert "несопоставленных сообщений" in str(error)
    assert "10" in str(error)
    assert "очереди" in str(error)
    assert "secret" not in str(error).lower()


def test_playerok_handler_logs_history_capacity_reason_without_raw_message(tmp_path, monkeypatch):
    import playerok_orders

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_playerok_event"
    )
    monkeypatch.setattr(playerok_orders, "MAX_UNMATCHED_TRADE_MESSAGES", 1)
    target = tmp_path / "ledger.json"
    playerok_orders.save_orders({
        "orders": {}, "unmatched_trade_messages": [{"chat_id": "c", "message_id": "older"}],
    }, target)
    log = Mock()
    namespace = {
        "load_json": lambda *_: {"admin_id": 42}, "DB_FILE": "unused",
        "PLAYEROK_ORDERS_FILE": target, "playerok_orders_lock": threading.RLock(),
        "load_playerok_orders": playerok_orders.load_orders,
        "save_playerok_orders": playerok_orders.save_orders,
        "upsert_deal": playerok_orders.upsert_deal,
        "mark_trade_url_received": playerok_orders.mark_trade_url_received,
        "remember_unmatched_trade_message": playerok_orders.remember_unmatched_trade_message,
        "logging": SimpleNamespace(error=log), "html": html,
        "bot": SimpleNamespace(send_message=Mock()),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    result = namespace["handle_playerok_event"]({
        "event_type": "NEW_MESSAGE", "chat_id": "c", "message_id": "m",
        "has_trade_url": True, "text": "https://example.test/secret?token=private",
    })

    assert result is False
    assert any("несопоставленных сообщений" in str(call) for call in log.call_args_list)
    assert all("private" not in str(call) and "example.test" not in str(call) for call in log.call_args_list)
