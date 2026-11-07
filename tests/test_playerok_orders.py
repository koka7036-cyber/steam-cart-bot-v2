"""Behavior tests for Playerok order tracking.

These tests intentionally use only synthetic deal data and never contact Playerok.
"""
import ast
import html
import json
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
    bot.send_message.assert_called_once()
    assert "ручн" in bot.send_message.call_args.args[1].lower()


def test_duplicate_json_keys_cannot_silently_discard_orders(tmp_path):
    from playerok_orders import load_orders

    target = tmp_path / "ledger.json"
    original = '{"orders":{"d":{"deal_id":"d","sets":1},"d":{"deal_id":"d","sets":5}}}'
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


def test_replayed_paid_event_cannot_regress_pending_deal():
    orders = {}
    record, _, _ = upsert_deal(orders, deal_id="d", status="PAID", sets=1)
    upsert_deal(orders, deal_id="d", status="PENDING", sets=1)
    _, _, changed = upsert_deal(orders, deal_id="d", status="PAID", sets=1)
    assert record["platform_status"] == "pending"
    assert changed is False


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
    bot.send_message.assert_called_once()
    assert "ручн" in bot.send_message.call_args.args[1].lower()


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
    bot.send_message.assert_called_once()
    assert "ручн" in bot.send_message.call_args.args[1].lower()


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
