import ast
import contextlib
import copy
import os
import time
import uuid
from pathlib import Path
from unittest.mock import Mock

import pytest

from funpay_orders import (
    count_cancelled_orders,
    extract_order_number,
    filter_reserved_assets,
    funpay_cold_start_blockers,
)


def _refund_handler(ledger, restored_cache):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
    module = ast.parse(source)
    function = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "register_funpay_refund"
    )
    restore = Mock(return_value=restored_cache)
    save = Mock()
    journal = Mock()
    namespace = {
        "extract_order_number": extract_order_number,
        "funpay_orders_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: ledger,
        "save_json": save,
        "FP_ORDERS_FILE": "orders.json",
        "restore_reservation_to_cache": restore,
        "ASSET_RELEASE_JOURNAL": journal,
        "inventory_cache_path": lambda account: f"{account}.json",
        "time": time,
        "os": os,
        "uuid": uuid,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["register_funpay_refund"], restore, save, journal


def test_dashboard_counts_refunded_and_cancelled_orders_once():
    orders = [
        {"status": "cancelled"},
        {"status": "offer_sent", "funpay_refunded": True},
        {"status": "refunded"},
        {"status": "completed"},
        {"status": "retry_required"},
    ]
    assert count_cancelled_orders(orders) == 3


def test_dashboard_does_not_double_count_refund_flag_and_cancelled_status():
    assert count_cancelled_orders([{"status": "cancelled", "funpay_refunded": True}]) == 1


def test_cancelled_order_is_terminal_for_cold_start():
    assert funpay_cold_start_blockers({"order": {"status": "cancelled", "reservation": None}}) == []


def test_cancelled_order_reservation_is_not_kept_as_open_stock_reservation():
    cache = {"games": {"Game": {"Card": ["asset-1", "asset-2"]}}}
    orders = {"cancelled": {"status": "cancelled", "reservation": {"asset_ids": ["asset-1"]}}}
    filtered = filter_reserved_assets(cache, orders=orders)
    assert filtered["games"]["Game"]["Card"] == ["asset-1", "asset-2"]


@pytest.mark.parametrize(
    ("status", "offer_id"),
    [
        ("uncertain", None),
        ("delivery_uncertain", None),
        ("sending", None),
        ("identity_review", None),
        ("refund_review", None),
        ("created_unconfirmed", None),
        ("created_unconfirmed", "98765"),
        ("offer_pending_confirmation", None),
        ("offer_pending_confirmation", "98765"),
    ],
)
def test_refund_preserves_uncertain_delivery_reservation(status, offer_id):
    reservation = {"asset_ids": ["1001", "1002"]}
    record = {
        "status": status,
        "reservation": copy.deepcopy(reservation),
        "reserved_asset_ids": ["1001", "1002"],
        "steam_trade_offer_id": offer_id,
    }
    ledger = {"orders": {"fp-order-ABC123": record}}
    cache = {"steam_account": "test", "games": {"Game": {"Card": []}}}
    cache_before = copy.deepcopy(cache)
    refund, restore, save, journal = _refund_handler(ledger, cache)

    result, returned = refund("77", "Возврат заказа #ABC123")

    assert result == "manual_review" and returned is record
    assert record["status"] == "refund_review"
    assert record["reservation"] == reservation
    assert record["reserved_asset_ids"] == ["1001", "1002"]
    assert record["steam_trade_offer_id"] == offer_id
    assert cache == cache_before
    restore.assert_not_called()
    journal.commit.assert_not_called()
    save.assert_called_once_with("orders.json", ledger)

    after_first = copy.deepcopy(ledger)
    assert refund("77", "Возврат заказа #ABC123") == ("duplicate", record)
    assert ledger == after_first
    assert cache == cache_before
    restore.assert_not_called()
    journal.commit.assert_not_called()
    save.assert_called_once()


@pytest.mark.parametrize(
    "evidence",
    [
        {"delivery_outcome": "unknown"},
        {"delivery_outcome": "created_unconfirmed"},
        {"delivery_outcome": "sent"},
        {"trade_offer_id": "98765"},
    ],
)
def test_refund_rejects_retry_state_with_possible_offer(evidence):
    record = {
        "status": "retry_required",
        "reservation": {"asset_ids": ["1001"]},
        **evidence,
    }
    ledger = {"orders": {"fp-order-ABC123": record}}
    refund, restore, _save, journal = _refund_handler(ledger, None)

    assert refund("77", "Возврат заказа #ABC123")[0] == "manual_review"
    assert record["status"] == "refund_review"
    assert record["reservation"] == {"asset_ids": ["1001"]}
    restore.assert_not_called()
    journal.commit.assert_not_called()


@pytest.mark.parametrize(
    "evidence",
    [
        {},
        {"delivery_outcome": "failed", "delivery_attempt_id": "attempt-1"},
        {
            "delivery_outcome": "failed", "delivery_attempt_id": "attempt-1",
            "delivery_pre_send_failure_attempt_id": "other", "delivery_attempt_finished_at": 123,
        },
        {
            "delivery_outcome": "failed", "delivery_attempt_id": "attempt-1",
            "delivery_pre_send_failure_attempt_id": "attempt-1",
        },
        {"admin_verified_offer_id": "98765"},
    ],
)
def test_refund_rejects_retry_without_proof_of_pre_send_failure(evidence):
    record = {
        "status": "retry_required",
        "reservation": {"asset_ids": ["1001"]},
        **evidence,
    }
    ledger = {"orders": {"fp-order-ABC123": record}}
    refund, restore, save, journal = _refund_handler(ledger, None)

    assert refund("77", "Возврат заказа #ABC123")[0] == "manual_review"
    assert record["status"] == "refund_review"
    assert record["reservation"] == {"asset_ids": ["1001"]}
    assert refund("77", "Возврат заказа #ABC123")[0] == "duplicate"
    restore.assert_not_called()
    journal.commit.assert_not_called()
    save.assert_called_once()


def test_refund_preserves_existing_release_for_confirmed_pre_send_failure():
    reservation = {"asset_ids": ["1001"]}
    record = {
        "status": "retry_required",
        "reservation": reservation,
        "delivery_outcome": "failed",
        "delivery_attempt_id": "attempt-1",
        "delivery_pre_send_failure_attempt_id": "attempt-1",
        "delivery_attempt_finished_at": 123,
    }
    ledger = {"orders": {"fp-order-ABC123": record}}
    restored_cache = {"steam_account": "test", "games": {"Game": {"Card": ["1001"]}}}
    refund, restore, save, journal = _refund_handler(ledger, restored_cache)

    result, returned = refund("77", "Возврат заказа #ABC123")

    assert result == "refunded" and returned is record
    assert record["status"] == "refunded"
    assert record["reservation"] is None
    restore.assert_called_once_with(reservation, ledger, "fp-order-ABC123")
    journal.commit.assert_called_once()
    assert journal.commit.call_args.args[1] == {
        "orders.json": ledger,
        "test.json": restored_cache,
    }
    save.assert_not_called()

def test_refund_from_other_chat_leaves_order_and_reservation_unchanged():
    record = {"node_id": "77", "status": "reserved", "reservation": {"asset_ids": ["501"]}}
    ledger = {"orders": {"fp-order-ABC123": record}}
    before = copy.deepcopy(ledger)
    refund, restore, save, journal = _refund_handler(ledger, {})

    assert refund("88", "Возврат заказа #ABC123") == ("chat_mismatch", record)
    assert ledger == before
    restore.assert_not_called()
    save.assert_not_called()
    journal.commit.assert_not_called()
