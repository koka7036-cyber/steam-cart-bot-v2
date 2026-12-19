"""Regression tests for safe FunPay order matching."""
import pytest
import requests

from funpay_risk import получатель_подтверждён_для_предпросмотра
from funpay_orders import (decode_text_attachment, download_text_attachment, extract_chat_message_fragments, extract_last_chat_message_fragment, extract_last_customer_message_fragment, extract_steam_trade_url, extract_text_attachment_href, filter_reserved_assets, count_sold_sets, find_open_order_for_chat, funpay_cold_start_blockers, funpay_input_signature, inventory_cache_freshness_error, is_funpay_system_message, mark_input_received, register_payment, restore_reserved_assets, voucher_redemption_block_reason, voucher_reset_block_reason)
from order_parser import detect_order_sets_and_quantity, is_funpay_refund_notification, is_paid_order_notification
from services.steam_offer_service import classify_recipient_match, normalize_steam_account_id, validate_trade_recipient


def make_order(key, node_id="123", status="awaiting_input", updated_at=1):
    return {
        "key": key,
        "node_id": node_id,
        "status": status,
        "updated_at": updated_at,
        "input_kind": None,
        "input_received_at": None,
    }


def test_no_open_order_returns_none():
    assert find_open_order_for_chat({}, "123") is None


def test_single_open_order_is_returned():
    order = make_order("only")
    assert find_open_order_for_chat({"only": order}, "123") is order


def test_multiple_open_orders_in_same_chat_are_ambiguous():
    older = make_order("older", updated_at=10)
    newer = make_order("newer", updated_at=20)
    result = find_open_order_for_chat({"older": older, "newer": newer}, "123")
    assert result is None


def test_closed_order_is_not_considered_open():
    order = make_order("done", status="delivered")
    assert find_open_order_for_chat({"done": order}, "123") is None


def test_orders_from_another_chat_are_ignored():
    order = make_order("other", node_id="999")
    assert find_open_order_for_chat({"other": order}, "123") is None


def test_input_received_updates_status_and_input_kind():
    order = make_order("only")
    mark_input_received(order, "file_attachment")
    assert order["status"] == "input_received"
    assert order["input_kind"] == "file_attachment"
    assert isinstance(order["input_received_at"], int)


def test_repeated_input_does_not_overwrite_first_input():
    order = make_order("only")
    mark_input_received(order, "file_attachment")
    first_received_at = order["input_received_at"]
    mark_input_received(order, "chat_trade_url")
    assert order["input_kind"] == "file_attachment"
    assert order["input_received_at"] == first_received_at


def test_delivered_order_cannot_be_moved_back_by_late_input():
    order = make_order("done", status="delivered")
    mark_input_received(order, "file_attachment")
    assert order["status"] == "delivered"
    assert order["input_kind"] is None


def test_review_order_is_not_overwritten_by_late_input():
    order = make_order("review", status="review")
    mark_input_received(order, "chat_trade_url")
    assert order["status"] == "review"
    assert order["input_kind"] is None


def test_payment_registration_is_idempotent_for_order_number():
    orders = {}
    first, created_first = register_payment(
        orders, node_id="123", buyer="Buyer", text="Заказ #123456 оплачен",
        sets_per_item=5, quantity=2,
    )
    second, created_second = register_payment(
        orders, node_id="123", buyer="Buyer", text="Заказ #123456 оплачен повторно",
        sets_per_item=5, quantity=2,
    )
    assert created_first is True
    assert created_second is False
    assert first is second
    assert first["sets_total"] == 10
    assert len(orders) == 1


def test_payment_without_stable_order_number_is_review_only_and_not_reservable():
    orders = {}

    record, created = register_payment(
        orders,
        node_id="node-1",
        buyer="Buyer",
        text="Оплата получена: 1 сет Steam",
        sets_per_item=1,
        quantity=1,
    )

    assert created is True
    assert record["key"].startswith("fp-chat-node-1-")
    assert record["funpay_order_number"] is None
    assert record["status"] == "review"
    assert record["manual_review_reason"] == "missing_order_number"
    assert record["reservation"] is None


def test_missing_order_number_payment_is_persisted_without_reserving_stock():
    import ast
    from pathlib import Path
    from unittest.mock import Mock

    from funpay_orders import extract_order_number, payment_key

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "register_funpay_payment"
    )
    ledger = {"orders": {}, "refunds": {}, "terminal_order_keys": {}}
    reserve = Mock(return_value=(True, "reserved"))
    namespace = {
        "extract_order_number": extract_order_number,
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
        "load_funpay_orders": lambda: ledger,
        "FP_ORDERS_FILE": "orders.json",
        "payment_key": payment_key,
        "register_payment": register_payment,
        "save_json": Mock(),
        "log_funpay_audit": Mock(),
        "reserve_funpay_order": reserve,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    record, created = namespace["register_funpay_payment"](
        "node-1", "Buyer", "Оплата получена: 1 сет Steam", 1, 1
    )

    assert created is True
    assert record["status"] == "review"
    assert record["manual_review_reason"] == "missing_order_number"
    reserve.assert_not_called()


def test_unsupported_quantity_payment_is_durable_and_never_reserved():
    import ast
    from pathlib import Path
    from unittest.mock import Mock

    from funpay_orders import extract_order_number, payment_key

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "register_funpay_payment"
    )
    ledger = {"orders": {}, "refunds": {}, "terminal_order_keys": {}}
    save = Mock()
    reserve = Mock(side_effect=AssertionError("unsupported quantity must not reserve stock"))
    namespace = {
        "extract_order_number": extract_order_number,
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
        "load_funpay_orders": lambda: ledger,
        "FP_ORDERS_FILE": "orders.json",
        "payment_key": payment_key,
        "register_payment": register_payment,
        "save_json": save,
        "log_funpay_audit": Mock(),
        "reserve_funpay_order": reserve,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    record, created = namespace["register_funpay_payment"](
        "node-1", "Buyer", "Buyer paid for order #ABC12345: SET1 quantity 999", 1, 999
    )

    assert created is True
    assert ledger["orders"][record["key"]]["manual_review_reason"] == "unsupported_quantity"
    assert ledger["orders"][record["key"]]["quantity"] == 999
    assert ledger["orders"][record["key"]]["status"] == "review"
    save.assert_called_once_with("orders.json", ledger)
    reserve.assert_not_called()


@pytest.mark.parametrize("quantity", (101, 999, None))
def test_unsupported_quantity_payment_is_saved_for_review_without_reserving(quantity):
    orders = {}

    record, created = register_payment(
        orders,
        node_id="node-1",
        buyer="Buyer",
        text="Buyer paid for order #ABC12345: SET5",
        sets_per_item=5,
        quantity=quantity,
    )

    assert created is True
    assert record["status"] == "review"
    assert record["manual_review_reason"] == "unsupported_quantity"
    assert record["quantity"] == quantity
    assert record["sets_total"] == (5 * quantity if quantity is not None else None)
    assert record["reservation"] is None

    replay, replay_created = register_payment(
        orders,
        node_id="node-1",
        buyer="Buyer",
        text="Buyer paid for order #ABC12345: SET5",
        sets_per_item=5,
        quantity=quantity,
    )
    assert replay is record
    assert replay_created is False
    assert replay["status"] == "review"
    assert replay["manual_review_reason"] == "unsupported_quantity"


def test_payment_replay_with_different_set_total_is_quarantined_without_rebinding():
    reservation = {"asset_ids": ["11", "12", "13"]}
    record = {
        "key": "fp-order-123456",
        "node_id": "original-chat",
        "status": "reserved",
        "manual_review_reason": "wrong_recipient",
        "sets_total": 10,
        "reservation": reservation,
        "notes": [],
    }
    orders = {record["key"]: record}

    replay, created = register_payment(
        orders,
        node_id="different-chat",
        buyer="Buyer",
        text="Заказ #123456 успешно оплачен",
        sets_per_item=1,
        quantity=1,
    )

    assert replay is record
    assert created is False
    assert record["status"] == "review"
    assert record["manual_review_reason"] == "wrong_recipient"
    assert record["payment_terms_mismatch"] is True
    assert record["node_id"] == "original-chat"
    assert record["sets_total"] == 10
    assert record["reservation"] is reservation


def test_payment_terms_mismatch_does_not_demote_sending_state():
    record = {"status": "sending", "sets_total": 5, "notes": []}
    orders = {"fp-order-123456": record}

    replay, created = register_payment(
        orders,
        node_id="different-chat",
        buyer="Buyer",
        text="Заказ #123456 успешно оплачен",
        sets_per_item=1,
        quantity=1,
    )

    assert replay is record
    assert created is False
    assert record["status"] == "sending"
    assert record["payment_terms_mismatch"] is True


def test_payment_replay_with_same_total_but_different_product_quantity_is_quarantined():
    record = {
        "status": "awaiting_input",
        "sets_per_item": 1,
        "quantity": 5,
        "sets_total": 5,
        "notes": [],
    }
    orders = {"fp-order-123456": record}

    replay, created = register_payment(
        orders,
        node_id="new-chat",
        buyer="Buyer",
        text="Заказ #123456 успешно оплачен",
        sets_per_item=5,
        quantity=1,
    )

    assert replay is record
    assert created is False
    assert record["status"] == "review"
    assert record["payment_terms_mismatch"] is True
    assert record["sets_per_item"] == 1
    assert record["quantity"] == 5


@pytest.mark.parametrize("sets_per_item", (0, -1, 2, True, "1"))
def test_payment_registration_rejects_unsupported_set_size_without_mutation(sets_per_item):
    orders = {}
    with pytest.raises(ValueError, match="set size"):
        register_payment(
            orders, node_id="123", buyer="Buyer", text="Заказ #123456 оплачен",
            sets_per_item=sets_per_item, quantity=1,
        )
    assert orders == {}


@pytest.mark.parametrize("quantity", (0, -1, True, 1.5, "2", 1_000_000_000))
def test_payment_registration_rejects_invalid_quantity_without_mutation(quantity):
    orders = {}
    with pytest.raises(ValueError, match="quantity"):
        register_payment(
            orders, node_id="123", buyer="Buyer", text="Заказ #123456 оплачен",
            sets_per_item=1, quantity=quantity,
        )
    assert orders == {}


def test_different_explicit_order_numbers_do_not_collapse():
    orders = {}
    first, created_first = register_payment(
        orders, node_id="123", buyer="Buyer", text="Заказ #123456 оплачен",
        sets_per_item=1, quantity=1,
    )
    second, created_second = register_payment(
        orders, node_id="123", buyer="Buyer", text="Заказ #123457 оплачен",
        sets_per_item=1, quantity=1,
    )
    assert created_first and created_second
    assert first is not second
    assert len(orders) == 2


def test_message_signature_is_stable_and_does_not_expose_preview():
    from funpay_orders import message_signature
    preview = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=secret"
    first = message_signature("Buyer", preview)
    assert first == message_signature("Buyer", preview)
    assert preview not in first
    assert "secret" not in first


def test_message_signature_changes_when_preview_changes():
    from funpay_orders import message_signature
    assert message_signature("Buyer", "payment") != message_signature("Buyer", "file attached")


def test_extract_steam_trade_url_from_plain_text():
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123456&token=AbCdEf12"
    assert extract_steam_trade_url("Steam trade link: " + url) == url


def test_extract_steam_trade_url_rejects_non_steam_hosts():
    assert extract_steam_trade_url("https://example.com/tradeoffer/new/?partner=123&token=abc") is None


def test_extract_steam_trade_url_rejects_missing_token():
    assert extract_steam_trade_url("https://steamcommunity.com/tradeoffer/new/?partner=123") is None


@pytest.mark.parametrize(
    "url",
    [
        "https://steamcommunity.com/tradeoffer/new/?partner=123&partner=456&token=abc",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&partner=&token=abc",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=abc&token=def",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=abc&token=",
        "https://steamcommunity.com:443/tradeoffer/new/?partner=123&token=abc",
    ],
)
def test_extract_steam_trade_url_rejects_ambiguous_recipient_parameters(url):
    assert extract_steam_trade_url(url) is None


def test_extract_steam_trade_url_rejects_ambiguous_multiple_links():
    a = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=abc"
    b = "https://steamcommunity.com/tradeoffer/new/?partner=456&token=def"
    assert extract_steam_trade_url(a + "\n" + b) is None


def test_extract_text_attachment_href_from_funpay_chat_file():
    fragment = (
        '<div class="chat-msg-file">'
        '<a href="/file/12345" title="trade-url.txt">trade-url.txt</a>'
        '</div>'
    )
    assert extract_text_attachment_href(
        fragment, "https://funpay.com/chat/?node=987"
    ) == "https://funpay.com/file/12345"


def test_extract_text_attachment_href_rejects_external_hosts():
    fragment = '<div class="chat-msg-file"><a href="https://example.com/trade.txt">trade.txt</a></div>'
    assert extract_text_attachment_href(
        fragment, "https://funpay.com/chat/?node=987"
    ) is None


def test_extract_text_attachment_href_requires_unambiguous_attachment():
    fragment = (
        '<div class="chat-msg-file"><a href="/file/1">one.txt</a></div>'
        '<div class="chat-msg-file"><a href="/file/2">two.txt</a></div>'
    )
    assert extract_text_attachment_href(
        fragment, "https://funpay.com/chat/?node=987"
    ) is None


def test_decode_text_attachment_utf8_and_windows1251():
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123456&token=AbCdEf12"
    assert extract_steam_trade_url(
        decode_text_attachment(("Ссылка: " + url).encode("utf-8"))
    ) == url
    assert extract_steam_trade_url(
        decode_text_attachment(("Ссылка: " + url).encode("cp1251"))
    ) == url


def test_decode_text_attachment_rejects_binary_data():
    import pytest
    with pytest.raises(ValueError):
        decode_text_attachment(bytes([0, 1, 2, 3]))


def test_decode_text_attachment_enforces_size_limit():
    import pytest
    with pytest.raises(ValueError):
        decode_text_attachment(b"A" * (64 * 1024 + 1))


def test_retry_required_order_is_open_for_corrected_input():
    order = make_order("retry", status="retry_required")
    assert find_open_order_for_chat({"retry": order}, "123") is order


def test_extract_last_chat_message_fragment_does_not_reuse_old_trade_link_for_latest_file():
    old_url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=OLD"
    html_doc = (
        '<div class="chat-msg-item"><div class="chat-msg-text">' + old_url + '</div></div>'
        '<div class="chat-msg-item"><div class="chat-msg-file">'
        '<a href="/file/765" title="trade-url.txt">trade-url.txt</a>'
        '</div></div>'
    )
    fragment = extract_last_chat_message_fragment(html_doc)
    assert fragment is not None
    assert "token=OLD" not in fragment
    assert "trade-url.txt" in fragment
    assert extract_text_attachment_href(
        fragment, "https://funpay.com/chat/?node=987"
    ) == "https://funpay.com/file/765"


def test_extract_last_chat_message_fragment_returns_latest_text():
    html_doc = (
        '<div class="chat-msg-item"><div class="chat-msg-text">old</div></div>'
        '<div class="chat-msg-item"><div class="chat-msg-text">new</div></div>'
    )
    assert "new" in extract_last_chat_message_fragment(html_doc)
    assert "old" not in extract_last_chat_message_fragment(html_doc)


def test_restore_reserved_assets_is_idempotent():
    from funpay_orders import restore_reserved_assets

    cache = {"games": {"Game": {"Card A": ["10"]}}, "total_cards": 1}
    reservation = {
        "asset_ids": ["11", "12"],
        "asset_locations": [
            {"game": "Game", "card": "Card A", "asset_id": "11"},
            {"game": "Game", "card": "Card B", "asset_id": "12"},
        ],
    }

    once = restore_reserved_assets(cache, reservation)
    twice = restore_reserved_assets(once, reservation)

    assert once is not None
    assert twice is not None
    assert twice["games"]["Game"]["Card A"] == ["10", "11"]
    assert twice["games"]["Game"]["Card B"] == ["12"]
    assert twice["total_cards"] == 3
    assert cache["games"]["Game"]["Card A"] == ["10"]


def test_restore_reserved_assets_rejects_malformed_reservation_without_mutating_cache():
    from funpay_orders import restore_reserved_assets

    cache = {"games": {"Game": {"Card A": ["10"]}}, "total_cards": 1}
    before = {
        "games": {"Game": {"Card A": ["10"]}},
        "total_cards": 1,
    }
    malformed = {
        "asset_ids": ["11", "11"],
        "asset_locations": [
            {"game": "Game", "card": "Card A", "asset_id": "11"},
            {"game": "Game", "card": "Card B", "asset_id": "11"},
        ],
    }

    assert restore_reserved_assets(cache, malformed) is None
    assert cache == before


@pytest.mark.parametrize("invalid_id", ("１２３", "١٢٣"))
def test_restore_reserved_assets_rejects_non_ascii_asset_ids(invalid_id):
    from copy import deepcopy
    from funpay_orders import restore_reserved_assets

    cache = {"games": {"Game": {"Card": ["1"]}}, "total_cards": 1}
    before = deepcopy(cache)
    reservation = {
        "asset_ids": [invalid_id],
        "asset_locations": [{"game": "Game", "card": "Card", "asset_id": invalid_id}],
    }

    assert restore_reserved_assets(cache, reservation) is None
    assert cache == before


def test_restore_reserved_assets_rejects_asset_id_already_in_another_card():
    from copy import deepcopy
    from funpay_orders import restore_reserved_assets

    cache = {"games": {"Game A": {"Card A": ["123"]}, "Game B": {"Card B": []}}, "total_cards": 1}
    before = deepcopy(cache)
    reservation = {
        "asset_ids": ["123"],
        "asset_locations": [{"game": "Game B", "card": "Card B", "asset_id": "123"}],
    }

    assert restore_reserved_assets(cache, reservation) is None
    assert cache == before


def test_consume_reserved_assets_removes_stale_sold_ids_idempotently():
    from funpay_orders import consume_reserved_assets

    cache = {
        "games": {"Game": {"Card A": ["1", "2"], "Card B": ["3"]}},
        "total_cards": 3,
        "updated_at": 123,
    }
    reservation = {"asset_ids": ["1", "3"]}

    consumed = consume_reserved_assets(cache, reservation)
    repeated = consume_reserved_assets(consumed, reservation)

    assert consumed["games"] == {"Game": {"Card A": ["2"], "Card B": []}}
    assert consumed["total_cards"] == 1
    assert consumed["updated_at"] == 123
    assert repeated == consumed
    assert cache["games"]["Game"]["Card A"] == ["1", "2"]


def test_consume_reserved_assets_rejects_malformed_data_without_mutating_cache():
    from copy import deepcopy
    from funpay_orders import consume_reserved_assets

    cache = {"games": {"Game": {"Card": ["1"]}}, "total_cards": 1}
    before = deepcopy(cache)

    assert consume_reserved_assets(cache, {"asset_ids": ["1", "1"]}) is None
    assert cache == before


def test_filter_reserved_assets_excludes_pending_and_uncertain_offers():
    cache = {
        "total_cards": 5,
        "games": {
            "Game": {
                "Card A": ["1", "2"],
                "Card B": ["3", "4"],
                "Card C": ["5"],
            }
        },
    }
    orders = {
        "paid": {
            "status": "offer_sent",
            "reservation": {"asset_ids": ["1"], "asset_locations": []},
        },
        "uncertain": {
            "status": "delivery_uncertain",
            "reservation": {"asset_ids": ["3"], "asset_locations": []},
        },
        "cancelled_with_stale_reservation": {
            "status": "cancelled",
            "reservation": {"asset_ids": ["5"], "asset_locations": []},
        },
    }
    filtered = filter_reserved_assets(cache, orders, {})
    assert filtered["games"]["Game"]["Card A"] == ["2"]
    assert filtered["games"]["Game"]["Card B"] == ["4"]
    assert filtered["games"]["Game"]["Card C"] == []
    assert filtered["total_cards"] == 2
    assert cache["games"]["Game"]["Card A"] == ["1", "2"]


def test_wrong_recipient_review_keeps_assets_reserved_and_blocks_cold_start():
    cache = {"games": {"Game": {"Card": ["12345", "67890"]}}, "total_cards": 2}
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    orders = {"order-1": {
        "status": "review",
        "manual_review_reason": "wrong_recipient",
        "reservation": reservation,
    }}

    filtered = filter_reserved_assets(cache, orders, {})

    assert filtered["games"]["Game"]["Card"] == ["67890"]
    assert filtered["total_cards"] == 1
    assert funpay_cold_start_blockers(orders) == [("order-1", "review")]


def test_filter_reserved_assets_preserves_recipient_unverified_voucher_across_restart():
    cache = {"games": {"Game": {"Card": ["12345", "67890"]}}, "total_cards": 2}
    vouchers = {"PIN": {
        "used": False,
        "delivery_state": "recipient_unverified",
        "reserved_asset_ids": ["12345"],
    }}

    filtered = filter_reserved_assets(cache, {}, vouchers)

    assert filtered["games"]["Game"]["Card"] == ["67890"]
    assert filtered["total_cards"] == 1


def test_filter_reserved_assets_fails_closed_if_recipient_review_reservation_is_missing():
    cache = {"games": {"Game": {"Card": ["12345"]}}, "total_cards": 1}
    vouchers = {"PIN": {"used": False, "delivery_state": "recipient_unverified"}}

    filtered = filter_reserved_assets(cache, {}, vouchers)

    assert filtered["games"]["Game"]["Card"] == []
    assert filtered["total_cards"] == 0


def test_filter_reserved_assets_excludes_consumed_ids_from_late_inventory_snapshots():
    stale_snapshot = {"games": {"Game": {"Card": ["1001", "1002"]}}, "total_cards": 2}
    orders = {"completed": {
        "status": "completed",
        "reservation": None,
        "consumed_asset_ids": ["1001"],
    }}

    filtered = filter_reserved_assets(stale_snapshot, orders, {})

    assert filtered["games"]["Game"]["Card"] == ["1002"]
    assert filtered["total_cards"] == 1
    assert stale_snapshot["games"]["Game"]["Card"] == ["1001", "1002"]


def test_filter_reserved_assets_applies_ledger_level_tombstones_after_cold_start():
    filtered = filter_reserved_assets(
        {"games": {"Game": {"Card": ["1001", "1002"]}}, "total_cards": 2},
        {},
        {},
        ["1001"],
    )

    assert filtered["games"]["Game"]["Card"] == ["1002"]
    assert filtered["total_cards"] == 1


@pytest.mark.parametrize("record_ids", (["1002"], ["1001", "1002"]))
def test_collect_consumed_asset_ids_merges_order_and_ledger_tombstones(record_ids):
    from funpay_orders import collect_consumed_asset_ids

    merged = collect_consumed_asset_ids(
        {"completed": {"consumed_asset_ids": ["1001"]}}, record_ids,
    )

    assert merged == ["1001", "1002"]


def test_collect_consumed_asset_ids_rejects_corrupt_tombstones():
    from funpay_orders import collect_consumed_asset_ids

    assert collect_consumed_asset_ids({"completed": {"consumed_asset_ids": None}}) is None


def test_collect_consumed_asset_ids_by_steamid_merges_owned_tombstones():
    from funpay_orders import collect_consumed_asset_ids_by_steamid

    collected = collect_consumed_asset_ids_by_steamid(
        {"sold": {"consumed_steamid64": "76561197960265729", "consumed_asset_ids": ["1002"]}},
        {"76561197960265730": ["1001"]},
    )

    assert collected == {
        "76561197960265729": ["1002"],
        "76561197960265730": ["1001"],
    }


def test_collect_consumed_asset_ids_by_steamid_rejects_unknown_legacy_owner():
    from funpay_orders import collect_consumed_asset_ids_by_steamid

    assert collect_consumed_asset_ids_by_steamid(
        {"legacy": {"consumed_asset_ids": ["1001"]}}
    ) is None


@pytest.mark.parametrize(
    "reservation",
    ("malformed", {}, {"asset_ids": "5"}, {"asset_ids": []},
     {"asset_ids": ["not-an-asset"]}, {"asset_ids": ["5", "5"]}),
)
def test_filter_reserved_assets_fails_closed_on_malformed_reservation(reservation):
    from copy import deepcopy
    from funpay_orders import filter_reserved_assets

    cache = {"games": {"Game": {"Card": ["5", "6"]}}, "total_cards": 2, "updated_at": 123}
    before = deepcopy(cache)

    filtered = filter_reserved_assets(
        cache,
        {"order": {"status": "reserved", "reservation": reservation}},
        {},
    )

    assert filtered["games"]["Game"]["Card"] == []
    assert filtered["total_cards"] == 0
    assert filtered["updated_at"] == 123
    assert cache == before


@pytest.mark.parametrize(
    "orders,vouchers",
    [
        ({"invalid_record": None}, {}),
        ({}, {"invalid_voucher": None}),
        ({}, {"used_without_asset_ids": {"used": True, "trade_offer_id": "12345"}}),
        ({}, {"uncertain_bad_ids": {"delivery_state": "uncertain", "reserved_asset_ids": "5"}}),
    ],
)
def test_filter_reserved_assets_fails_closed_on_malformed_ledger_records(orders, vouchers):
    cache = {"games": {"Game": {"Card": ["5", "6"]}}, "total_cards": 2}

    filtered = filter_reserved_assets(cache, orders, vouchers)

    assert filtered["games"]["Game"]["Card"] == []
    assert filtered["total_cards"] == 0


@pytest.mark.parametrize(
    "games",
    [
        {"Game": {"Card A": ["5"], "Card B": ["5"]}},
        {"Game": {"Card A": ["not-an-asset"], "Card B": ["6"]}},
        {"Game": {"Card A": "5"}},
    ],
)
def test_filter_reserved_assets_fails_closed_on_invalid_or_duplicate_cache_asset_ids(games):
    from copy import deepcopy

    cache = {"games": games, "total_cards": 2, "updated_at": 123}
    before = deepcopy(cache)

    filtered = filter_reserved_assets(cache, {}, {})

    assert all(not asset_ids for cards in filtered["games"].values() for asset_ids in cards.values())
    assert filtered["total_cards"] == 0
    assert filtered["updated_at"] == 123
    assert cache == before


@pytest.mark.parametrize("consumed_ids", (None, "5", ["5", "5"], ["not-an-asset"]))
def test_filter_reserved_assets_fails_closed_on_malformed_consumed_asset_tombstones(consumed_ids):
    filtered = filter_reserved_assets(
        {"games": {"Game": {"Card": ["5", "6"]}}, "total_cards": 2},
        {"order": {"status": "completed", "consumed_asset_ids": consumed_ids}},
        {},
    )

    assert filtered["games"]["Game"]["Card"] == []
    assert filtered["total_cards"] == 0


@pytest.mark.parametrize(
    "status",
    ("reserved", "sending", "delivery_uncertain", "offer_sent",
     "offer_pending_confirmation", "completion_review", "refund_review"),
)
def test_filter_reserved_assets_fails_closed_when_delivery_state_lacks_reservation(status):
    cache = {"games": {"Game": {"Card": ["5"]}}, "total_cards": 1}

    filtered = filter_reserved_assets(
        cache,
        {"order": {"status": status, "reservation": None}},
        {},
    )

    assert filtered["games"]["Game"]["Card"] == []
    assert filtered["total_cards"] == 0


@pytest.mark.parametrize("reason", ("wrong_recipient", "recipient_unverified"))
def test_filter_reserved_assets_fails_closed_for_recipient_review_without_reservation(reason):
    cache = {"games": {"Game": {"Card": ["5"]}}, "total_cards": 1}

    filtered = filter_reserved_assets(
        cache,
        {"order": {"status": "review", "manual_review_reason": reason, "reservation": None}},
        {},
    )

    assert filtered["games"]["Game"]["Card"] == []
    assert filtered["total_cards"] == 0


def test_filter_reserved_assets_allows_unrelated_review_without_reservation():
    cache = {"games": {"Game": {"Card": ["5"]}}, "total_cards": 1}

    filtered = filter_reserved_assets(
        cache,
        {"order": {"status": "review", "manual_review_reason": "no_stock", "reservation": None}},
        {},
    )

    assert filtered["games"]["Game"]["Card"] == ["5"]
    assert filtered["total_cards"] == 1


def test_filter_reserved_assets_keeps_released_retry_required_stock_available():
    cache = {"games": {"Game": {"Card": ["5"]}}, "total_cards": 1}

    filtered = filter_reserved_assets(
        cache,
        {"order": {"status": "retry_required", "reservation": None}},
        {},
    )

    assert filtered["games"]["Game"]["Card"] == ["5"]
    assert filtered["total_cards"] == 1


def test_filter_reserved_assets_excludes_uncertain_voucher_assets():
    cache = {"games": {"Game": {"Card": ["1", "2", "3"]}}}
    vouchers = {
        "SET1-A": {
            "delivery_state": "uncertain",
            "reserved_asset_ids": ["2"],
        }
    }
    filtered = filter_reserved_assets(cache, {}, vouchers)
    assert filtered["games"]["Game"]["Card"] == ["1", "3"]


def test_extract_attachment_link_inside_funpay_message_wrapper():
    fragment = (
        '<div class="chat-msg-item">'
        '<div class="chat-message"><a href="/file/download/987">trade-url.txt</a></div>'
        '</div>'
    )
    assert extract_text_attachment_href(
        fragment, "https://funpay.com/chat/?node=987"
    ) == "https://funpay.com/file/download/987"


def test_order_creation_notification_is_not_treated_as_paid():
    assert not is_paid_order_notification("Создан заказ #123456: набор из 1 сета Steam")


def test_order_number_and_product_description_are_not_payment_proof():
    assert not is_paid_order_notification("Заказ #123456 — 1 сет карточек Steam")


def test_explicit_paid_order_notification_is_recognized():
    assert is_paid_order_notification("Покупатель оплатил заказ #123456: 1 сет карточек Steam")
    assert is_paid_order_notification("Покупатель CoolBuyer оплатил заказ #123456. Лот: 1 сет Steam")
    assert is_paid_order_notification("Buyer CoolBuyer paid for order #123456: 1 set of Steam cards")
    assert is_paid_order_notification("Order #123456 has been paid: 5 Steam card sets")
    assert is_paid_order_notification("Заказ успешно оплачен: 5 сетов Steam")
    assert is_paid_order_notification("Оплата получена, переведите товар покупателю")


def test_negative_payment_text_is_not_treated_as_paid():
    assert not is_paid_order_notification("Покупатель не оплатил заказ #123456: 1 сет Steam")
    assert not is_paid_order_notification("Оплата не прошла")


def test_system_message_requires_funpay_alert_marker():
    assert is_funpay_system_message('<div role="alert">Покупатель Alex оплатил заказ #ABC12345</div>')
    assert is_funpay_system_message(
        '<div class="alert alert-with-icon alert-info">Заказ оплачен</div>'
    )
    assert not is_funpay_system_message(
        '<div class="chat-msg-text">Покупатель Alex оплатил заказ #ABC12345</div>'
    )


def test_funpay_order_number_can_contain_letters():
    from funpay_orders import extract_order_number, payment_key
    text = "Покупатель Alex оплатил заказ #ABC12345. Лот: Steam cards"
    assert extract_order_number(text) == "ABC12345"
    assert payment_key("123", text) == "fp-order-ABC12345"


def test_cold_start_is_blocked_for_unresolved_orders_and_reservations():
    orders = {
        "completed": {"status": "completed", "reservation": None},
        "cancelled": {"status": "cancelled", "reservation": None},
        "paid": {"status": "reserved", "reservation": {"asset_ids": ["123"]}},
        "sent": {"status": "offer_sent", "reservation": {"asset_ids": ["456"]}},
        "review": {"status": "review", "reservation": None},
    }
    assert funpay_cold_start_blockers(orders) == [
        ("paid", "reserved"),
        ("sent", "offer_sent"),
        ("review", "review"),
    ]


def test_cold_start_allows_only_terminal_orders_without_reservations():
    assert funpay_cold_start_blockers({
        "completed": {"status": "completed", "reservation": None},
        "cancelled": {"status": "cancelled", "reservation": None},
    }) == []
    assert funpay_cold_start_blockers({
        "bad": {"status": "completed", "reservation": {"asset_ids": ["1"]}}
    }) == [("bad", "completed")]


def test_inventory_cache_freshness_guard():
    now = 1_800_000_000
    assert inventory_cache_freshness_error({"updated_at": now, "games": {}}, now=now) is None
    assert "устарел" in inventory_cache_freshness_error(
        {"updated_at": now - 7 * 3600, "games": {}}, now=now
    )
    assert "времени обновления" in inventory_cache_freshness_error({"games": {}}, now=now)
    assert "некорректным" in inventory_cache_freshness_error(
        {"updated_at": now + 600, "games": {}}, now=now
    )


@pytest.mark.parametrize("updated_at", (float("nan"), float("inf"), float("-inf")))
def test_inventory_cache_freshness_guard_rejects_non_finite_timestamps(updated_at):
    error = inventory_cache_freshness_error({"updated_at": updated_at, "games": {}}, now=1_800_000_000)
    assert error is not None
    assert "времени обновления" in error


@pytest.mark.parametrize("now", (float("nan"), float("inf"), float("-inf")))
def test_inventory_cache_freshness_guard_rejects_non_finite_clock(now):
    error = inventory_cache_freshness_error({"updated_at": 1_800_000_000, "games": {}}, now=now)
    assert error is not None
    assert "время не подтверждено" in error


def test_reset_blocks_used_or_previously_sent_vouchers():
    assert voucher_reset_block_reason({"used": True}) is not None
    assert voucher_reset_block_reason({"used": False, "delivery_state": "sending"}) is not None
    assert voucher_reset_block_reason({
        "used": False, "delivery_state": "uncertain", "reserved_asset_ids": ["123"]
    }) is not None
    assert voucher_reset_block_reason({
        "used": True, "delivery_state": "sent", "trade_offer_id": "987654"
    }) is not None
    assert voucher_reset_block_reason({
        "used": False, "delivery_state": "created_unconfirmed", "trade_offer_id": "987654"
    }) is not None


def test_reset_allows_unused_voucher_or_definite_failed_attempt():
    assert voucher_reset_block_reason({"used": False}) is None
    assert voucher_reset_block_reason({
        "used": False, "delivery_state": "failed", "delivery_error": "rejected"
    }) is None
    assert voucher_reset_block_reason(None) is not None


def test_redemption_guard_blocks_stale_reset_state_even_when_used_is_false():
    assert voucher_redemption_block_reason({
        "used": False, "delivery_state": "sent", "trade_offer_id": "987654"
    }) is not None
    assert voucher_redemption_block_reason({
        "used": False, "delivery_state": "created_unconfirmed", "reserved_asset_ids": ["1"]
    }) is not None
    assert voucher_redemption_block_reason({
        "used": False, "delivery_state": "sending", "reserved_asset_ids": ["1"]
    }) is not None
    assert voucher_redemption_block_reason({
        "used": False, "delivery_state": "recipient_unverified"
    }) is not None


def test_redemption_guard_allows_new_or_definitely_failed_code():
    assert voucher_redemption_block_reason({"used": False}) is None
    assert voucher_redemption_block_reason({
        "used": False, "delivery_state": "failed"
    }) is None


def test_extract_chat_message_fragments_returns_all_messages_in_order():
    from funpay_orders import extract_chat_message_fragments

    html_doc = (
        '<div class="chat-msg-item"><div role="alert" class="alert alert-info">'
        'Покупатель Buyer оплатил заказ #ABCD1234, Steam, 1 полный сет карточек</div></div>'
        '<div class="chat-msg-item"><div class="chat-msg-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123456&amp;token=AbCdEf12'
        '</div></div>'
    )
    fragments = extract_chat_message_fragments(html_doc)
    assert len(fragments) == 2
    assert "оплатил заказ #ABCD1234" in fragments[0]
    assert "token=AbCdEf12" in fragments[1]


def test_open_orders_for_chat_returns_candidates_oldest_first_for_manual_selection():
    from funpay_orders import open_orders_for_chat

    older = make_order("SW7M87P5", updated_at=10)
    older["created_at"] = 100
    newer = make_order("KUGQWJKH", updated_at=20)
    newer["created_at"] = 200
    other_chat = make_order("OTHER", node_id="999")
    other_chat["created_at"] = 50

    result = open_orders_for_chat(
        {"older": older, "newer": newer, "other": other_chat}, "123"
    )
    assert [item["key"] for item in result] == ["SW7M87P5", "KUGQWJKH"]


def test_open_orders_for_chat_excludes_closed_orders():
    from funpay_orders import open_orders_for_chat

    open_order = make_order("open")
    closed_order = make_order("closed", status="offer_sent")
    assert [item["key"] for item in open_orders_for_chat(
        {"open": open_order, "closed": closed_order}, "123"
    )] == ["open"]


def test_funpay_input_signature_is_stable_when_only_css_classes_change():
    first = '<div class="chat-msg unread"><span>17:23</span><p>https://steamcommunity.com/tradeoffer/new/?partner=123&token=abc</p></div>'
    second = '<div class="chat-msg"><span>17:23</span><p>https://steamcommunity.com/tradeoffer/new/?partner=123&token=abc</p></div>'
    assert funpay_input_signature("123", "Buyer", first, "trade URL") == funpay_input_signature("123", "Buyer", second, "trade URL")


def test_funpay_input_signature_distinguishes_a_new_message_with_same_url():
    first = '<div class="chat-msg"><span>17:23</span><p>same trade URL</p></div>'
    second = '<div class="chat-msg"><span>17:24</span><p>same trade URL</p></div>'
    assert funpay_input_signature("123", "Buyer", first, "same trade URL") != funpay_input_signature("123", "Buyer", second, "same trade URL")


def test_extract_paid_order_events_ignores_buyer_imitation_and_collects_system_events():
    from funpay_orders import extract_paid_order_events

    html_doc = (
        '<div class="chat-msg-item"><div role="alert" class="alert alert-info">'
        'Покупатель Buyer оплатил заказ #ABCD1234: 1 сет Steam</div></div>'
        '<div class="chat-msg-item"><div class="chat-msg-text">'
        'Покупатель оплатил заказ #BAD99999: 5 сетов Steam'
        '</div></div>'
        '<div class="chat-msg-item"><div role="alert" class="alert alert-info">'
        'Покупатель Other оплатил заказ #EFGH5678: 5 сетов Steam</div></div>'
    )
    events = extract_paid_order_events(html_doc)
    assert len(events) == 2
    assert "ABCD1234" in events[0][1]
    assert "EFGH5678" in events[1][1]
    assert all(is_funpay_system_message(fragment) for fragment, _ in events)


def test_payment_event_with_unrecognized_order_description_is_not_inferred():
    from funpay_orders import extract_paid_order_events

    html_doc = (
        '<div class="chat-msg-item"><div role="alert" class="alert alert-info">'
        'Покупатель Buyer оплатил заказ #ABCD1234</div></div>'
    )
    events = extract_paid_order_events(html_doc)
    assert len(events) == 1
    assert detect_order_sets_and_quantity(events[0][1]) == (None, 1)


def test_extract_paid_order_events_detects_standalone_funpay_payment_alert():
    from funpay_orders import extract_paid_order_events

    html_doc = (
        '<div class="alert-info alert alert-with-icon">'
        '<div>Покупатель Koka20111 оплатил заказ #LB9EF7W7.</div>'
        '<div>Steam, Предметы, 1 ПОЛНЫЙ СЕТ КАРТОЧЕК STEAM | +100 XP | Карточки, 1 шт.</div>'
        '</div>'
        '<div class="chat-msg-item"><div class="chat-msg-text">'
        'Покупатель Koka20111 оплатил заказ #FAKE12345'
        '</div></div>'
    )
    events = extract_paid_order_events(html_doc)

    assert len(events) == 1
    fragment, text = events[0]
    assert is_funpay_system_message(fragment)
    assert "LB9EF7W7" in text
    assert detect_order_sets_and_quantity(text) == (1, 1)


def test_is_funpay_system_message_accepts_alert_classes_in_any_order():
    assert is_funpay_system_message(
        '<div class="alert-info alert-with-icon alert">Заказ оплачен</div>'
    )



def test_extract_last_customer_message_does_not_reuse_old_trade_after_refund_alert():
    trade = (
        '<div class="chat-msg-item"><div class="chat-msg-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123&token=abc'
        '</div></div>'
    )
    refund = (
        '<div role="alert" class="alert alert-info">'
        'Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7.'
        '</div>'
    )
    html_doc = trade + refund

    # The newest timeline entry is the system refund, so there is no new buyer input.
    assert extract_last_customer_message_fragment(html_doc) is None
    assert "вернул деньги" in extract_last_chat_message_fragment(html_doc)
    # The historical URL remains in history but is not selected for delivery.
    assert extract_steam_trade_url(extract_last_customer_message_fragment(html_doc) or "") is None


def test_chat_timeline_preserves_order_of_buyer_message_and_standalone_alert():
    trade = (
        '<div class="chat-msg-item"><div class="chat-msg-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123&token=abc'
        '</div></div>'
    )
    refund = (
        '<div role="alert" class="alert alert-info">'
        'Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7.'
        '</div>'
    )
    fragments = extract_chat_message_fragments(trade + refund)

    assert len(fragments) == 2
    assert "token=abc" in fragments[0]
    assert "вернул деньги" in fragments[1]


def test_funpay_refund_notification_is_recognized_but_not_as_payment():
    from order_parser import is_funpay_refund_notification

    refund = "Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7."
    payment = "Покупатель Koka20111 оплатил заказ #S8QXD5R4: 1 полный сет карточек Steam"
    assert is_funpay_refund_notification(refund)
    assert not is_funpay_refund_notification(payment)
    assert not is_paid_order_notification(refund)



def test_compact_funpay_text_collapses_blank_layout_and_truncates():
    from funpay_orders import compact_funpay_text

    source = "  FunPay   <div>оповещение</div>\n\n\n   Продавец   вернул деньги "
    assert compact_funpay_text(source) == "FunPay оповещение Продавец вернул деньги"
    shortened = compact_funpay_text("x" * 200, max_chars=80)
    assert len(shortened) <= 80
    assert shortened.endswith("[сообщение сокращено]")


def test_register_payment_rebinds_only_unfulfilled_order_to_current_chat():
    order = make_order("fp-order-ABCD1234", node_id="111")
    order["funpay_order_number"] = "ABCD1234"
    order["status"] = "reserved"
    order.update({"sets_per_item": 1, "quantity": 1, "sets_total": 1})
    orders = {order["key"]: order}

    record, created = register_payment(
        orders,
        node_id="222",
        buyer="Buyer",
        text="Покупатель Buyer оплатил заказ #ABCD1234: 1 полный сет Steam",
        sets_per_item=1,
        quantity=1,
    )

    assert not created
    assert record is order
    assert record["node_id"] == "222"
    assert record["buyer"] == "Buyer"


def test_register_payment_does_not_rebind_order_under_manual_review():
    order = make_order("fp-order-ABCD1234", node_id="111", status="review")
    order.update({
        "funpay_order_number": "ABCD1234",
        "sets_per_item": 1,
        "quantity": 1,
        "sets_total": 1,
        "manual_review_reason": "wrong_recipient",
    })
    orders = {order["key"]: order}

    record, created = register_payment(
        orders,
        node_id="222",
        buyer="Buyer",
        text="Покупатель Buyer оплатил заказ #ABCD1234: 1 полный сет Steam",
        sets_per_item=1,
        quantity=1,
    )

    assert not created
    assert record is order
    assert record["node_id"] == "111"
    assert record["manual_review_reason"] == "wrong_recipient"


def test_register_payment_does_not_rebind_an_order_with_existing_offer():
    order = make_order("fp-order-ABCD1234", node_id="111", status="offer_sent")
    order["funpay_order_number"] = "ABCD1234"
    order["steam_trade_offer_id"] = "555"
    orders = {order["key"]: order}

    record, created = register_payment(
        orders,
        node_id="222",
        buyer="Buyer",
        text="Покупатель Buyer оплатил заказ #ABCD1234: 1 полный сет Steam",
        sets_per_item=1,
        quantity=1,
    )

    assert not created
    assert record["node_id"] == "111"

def test_screenshot_style_paid_notification_is_recognized_and_refund_is_not_payment():
    paid = (
        "Покупатель Koka20111 оплатил заказ #S8QXD5R4: Steam, Предметы, "
        "1 ПОЛНЫЙ СЕТ КАРТОЧЕК STEAM | +100 XP | Карточки, 1 шт."
    )
    refund = (
        "Продавец Koka2010 вернул деньги покупателю Koka20111 "
        "по заказу #LB9EF7W7."
    )
    assert is_paid_order_notification(paid)
    assert detect_order_sets_and_quantity(paid) == (1, 1)
    assert not is_paid_order_notification(refund)



def test_payment_history_extractor_keeps_paid_event_and_ignores_refund_alert():
    from funpay_orders import extract_paid_order_events

    html_doc = (
        '<div class="chat-msg-item"><div role="alert" class="alert alert-info">'
        'Покупатель Koka20111 оплатил заказ #S8QXD5R4: Steam, Предметы, '
        '1 ПОЛНЫЙ СЕТ КАРТОЧЕК STEAM | +100 XP | Карточки, 1 шт.'
        '</div></div>'
        '<div class="chat-msg-item"><div role="alert" class="alert alert-info">'
        'Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7.'
        '</div></div>'
    )

    events = extract_paid_order_events(html_doc)
    paid = [text for _fragment, text in events if is_paid_order_notification(text)]

    assert len(paid) == 1
    assert "#S8QXD5R4" in paid[0]
    assert detect_order_sets_and_quantity(paid[0]) == (1, 1)



def test_system_refund_only_chat_has_no_customer_message():
    from funpay_orders import extract_last_customer_message_fragment

    refund = (
        '<div class="chat-msg-item"><div role="alert" class="alert alert-info">'
        'Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7.'
        '</div></div>'
    )
    assert extract_last_customer_message_fragment(refund) is None



def test_download_text_attachment_accepts_funpay_text_and_preserves_trade_url():
    from funpay_orders import download_text_attachment

    url = "https://steamcommunity.com/tradeoffer/new/?partner=123456&token=AbCdEf12"

    class Response:
        status_code = 200
        url = "https://funpay.com/file/12345"
        headers = {"Content-Type": "text/plain; charset=utf-8", "Content-Length": "100"}

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            assert chunk_size == 8192
            yield ("Trade URL: " + url).encode("utf-8")

        def close(self):
            self.closed = True

    class Session:
        def get(self, request_url, timeout, stream, allow_redirects):
            assert request_url == "https://funpay.com/file/12345"
            assert timeout == 10 and stream is True
            assert allow_redirects is False
            return Response()

    text = download_text_attachment(Session(), "https://funpay.com/file/12345")
    assert extract_steam_trade_url(text) == url


def test_download_text_attachment_rejects_redirect_to_external_host():
    import pytest
    from funpay_orders import download_text_attachment

    class Response:
        status_code = 302
        url = "https://funpay.com/file/12345"
        headers = {
            "Content-Type": "text/plain",
            "Location": "https://example.com/steal.txt",
        }

        def raise_for_status(self):
            pass

        def iter_content(self, **_kwargs):
            raise AssertionError("redirect response body must not be read")

        def close(self):
            self.closed = True

    response = Response()

    class Session:
        def get(self, *args, **kwargs):
            assert args == ("https://funpay.com/file/12345",)
            assert kwargs == {
                "timeout": 10,
                "stream": True,
                "allow_redirects": False,
            }
            return response

    session = Session()
    with pytest.raises(ValueError, match="редиректу запрещены"):
        download_text_attachment(session, "https://funpay.com/file/12345")
    assert response.closed


def test_download_text_attachment_rejects_html_login_response():
    import pytest
    from funpay_orders import download_text_attachment

    class Response:
        url = "https://funpay.com/file/12345"
        headers = {"Content-Type": "text/html"}

        def raise_for_status(self):
            pass

        def close(self):
            pass

    class Session:
        def get(self, *args, **kwargs):
            return Response()

    with pytest.raises(ValueError, match="HTML"):
        download_text_attachment(Session(), "https://funpay.com/file/12345")


def test_cold_start_treats_refunded_order_without_reservation_as_terminal():
    assert funpay_cold_start_blockers({
        "refunded": {"status": "refunded", "reservation": None}
    }) == []



def test_latest_refund_alert_is_not_hidden_by_a_previously_seen_buyer_message():
    from funpay_orders import extract_chat_message_fragments, extract_last_customer_message_fragment

    old_message = (
        '<div class="chat-msg-item"><div class="chat-msg-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123&token=OLD'
        '</div></div>'
    )
    refund = (
        '<section role="alert" class="alert alert-info">'
        'Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7.'
        '</section>'
    )
    fragments = extract_chat_message_fragments(old_message + refund)

    assert len(fragments) == 2
    assert "вернул деньги" in fragments[-1]
    assert extract_last_customer_message_fragment(old_message + refund) is None


def test_find_open_order_is_ambiguous_when_another_order_is_sending_or_uncertain():
    from funpay_orders import find_open_order_for_chat, open_orders_for_chat

    pending = make_order("pending", status="awaiting_input")
    uncertain = make_order("uncertain", status="delivery_uncertain")
    orders = {"pending": pending, "uncertain": uncertain}

    assert find_open_order_for_chat(orders, "123") is None
    assert {item["key"] for item in open_orders_for_chat(orders, "123")} == {
        "pending", "uncertain"
    }


def test_funpay_order_number_is_case_normalized_for_payment_and_refund_keys():
    from funpay_orders import extract_order_number, payment_key

    text = "Покупатель buyer оплатил заказ #abC123xy: 1 сет Steam"
    assert extract_order_number(text) == "ABC123XY"
    assert payment_key("123", text) == "fp-order-ABC123XY"


def test_payment_and_refund_alerts_are_returned_in_page_order():
    from funpay_orders import extract_paid_order_events

    paid = (
        '<div role="alert" class="alert alert-info">'
        'Покупатель Buyer оплатил заказ #ABC12345: 1 полный сет карточек Steam'
        '</div>'
    )
    refund = (
        '<div role="alert" class="alert alert-info">'
        'Продавец Seller вернул деньги покупателю Buyer по заказу #ABC12345.'
        '</div>'
    )
    events = extract_paid_order_events(paid + refund)

    assert len(events) == 2
    assert is_paid_order_notification(events[0][1])
    assert is_funpay_refund_notification(events[1][1])



def test_extract_order_number_supports_funpay_refund_wording():
    from funpay_orders import extract_order_number, payment_key

    refund = "Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7."
    paid = "Покупатель Koka20111 оплатил заказ #S8QXD5R4."

    assert extract_order_number(refund) == "LB9EF7W7"
    assert payment_key("297865070", refund) == "fp-order-LB9EF7W7"
    assert extract_order_number(paid) == "S8QXD5R4"


def test_extract_order_number_supports_other_russian_cases():
    from funpay_orders import extract_order_number

    assert extract_order_number("возврат заказа #ABCD1234") == "ABCD1234"
    assert extract_order_number("сообщение по заказом #ABCD1234") == "ABCD1234"


def _history_message(message_id, author_id, html):
    return {"id": message_id, "author": author_id, "html": html}


def _history_payload(messages, buyer_id=123456789):
    return {
        "chat": {
            "node": {
                "id": 297865070,
                "name": f"chat-76543210-{buyer_id}",
            },
            "messages": messages,
        }
    }


def test_structured_funpay_history_trusts_author_zero_for_system_refund():
    from funpay_orders import parse_funpay_history_payload

    refund = (
        '<div class="alert alert-with-icon alert-info">'
        'Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7.'
        '</div>'
    )
    buyer_url = (
        '<div class="message-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123&token=buyerToken'
        '</div>'
    )
    timeline = parse_funpay_history_payload(
        _history_payload([
            _history_message(10, 0, refund),
            _history_message(11, 123456789, buyer_url),
        ]),
        expected_chat_id="297865070",
    )

    assert timeline["buyer_id"] == 123456789
    assert len(timeline["system_events"]) == 1
    assert "LB9EF7W7" in timeline["system_events"][0]["text"]
    assert timeline["latest_buyer_message"]["id"] == 11
    assert "token=buyerToken" in timeline["latest_buyer_message"]["html"]


def test_structured_funpay_history_does_not_reuse_old_buyer_url_after_refund():
    from funpay_orders import parse_funpay_history_payload

    old_url = (
        '<div class="message-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123&token=oldToken'
        '</div>'
    )
    refund = (
        '<div class="alert alert-with-icon alert-info">'
        'Продавец Koka2010 вернул деньги покупателю Koka20111 по заказу #LB9EF7W7.'
        '</div>'
    )
    timeline = parse_funpay_history_payload(
        _history_payload([
            _history_message(10, 123456789, old_url),
            _history_message(11, 0, refund),
        ]),
        expected_chat_id="297865070",
    )

    assert timeline["latest_message"]["author_id"] == 0
    assert timeline["latest_buyer_message"] is None
    assert len(timeline["system_events"]) == 1


def test_structured_funpay_history_does_not_trust_buyer_imitation_of_paid_alert():
    from funpay_orders import parse_funpay_history_payload

    fake_payment = (
        '<div class="message-text">'
        'Покупатель оплатил заказ #FAKE12345: 5 полных сетов Steam'
        '</div>'
    )
    timeline = parse_funpay_history_payload(
        _history_payload([_history_message(20, 123456789, fake_payment)]),
        expected_chat_id="297865070",
    )

    assert timeline["system_events"] == []
    assert timeline["latest_buyer_message"]["id"] == 20
    assert "FAKE12345" in timeline["latest_buyer_message"]["text"]


def test_structured_funpay_history_ignores_seller_message_as_buyer_input():
    from funpay_orders import parse_funpay_history_payload

    old_url = (
        '<div class="message-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123&token=oldToken'
        '</div>'
    )
    seller_reply = '<div class="message-text">Спасибо, проверяю заказ.</div>'
    timeline = parse_funpay_history_payload(
        _history_payload([
            _history_message(10, 123456789, old_url),
            _history_message(11, 76543210, seller_reply),
        ]),
        expected_chat_id="297865070",
    )

    assert timeline["latest_message"]["author_id"] == 76543210
    assert timeline["latest_buyer_message"] is None


def test_structured_funpay_history_sorts_by_message_id_and_uses_latest_buyer_event():
    from funpay_orders import parse_funpay_history_payload

    old_url = '<div class="message-text">old</div>'
    latest_url = (
        '<div class="message-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123&token=newToken'
        '</div>'
    )
    refund = (
        '<div class="alert alert-with-icon alert-info">'
        'Продавец вернул деньги покупателю по заказу #ABCD1234.'
        '</div>'
    )
    timeline = parse_funpay_history_payload(
        _history_payload([
            _history_message(12, 123456789, latest_url),
            _history_message(10, 0, refund),
            _history_message(11, 123456789, old_url),
        ]),
        expected_chat_id="297865070",
    )

    assert [item["id"] for item in timeline["messages"]] == [10, 11, 12]
    assert timeline["latest_buyer_message"]["id"] == 12
    assert "newToken" in timeline["latest_buyer_message"]["html"]


def test_structured_funpay_history_refuses_buyer_matching_when_peer_id_missing():
    import pytest
    from funpay_orders import parse_funpay_history_payload

    malformed = {
        "chat": {
            "node": {"id": 297865070, "name": "unknown-node-name"},
            "messages": [_history_message(1, 123456789, '<div class="message-text">url</div>')],
        }
    }
    timeline = parse_funpay_history_payload(malformed, expected_chat_id="297865070")

    assert timeline["buyer_id"] is None
    assert timeline["latest_buyer_message"] is None


def test_funpay_input_signature_uses_stable_message_id():
    fragment = '<div class="message-text">same trade URL</div>'
    first = funpay_input_signature("123", "Buyer", fragment, "same trade URL", message_id=100)
    repeated = funpay_input_signature("123", "Buyer", fragment, "same trade URL", message_id=100)
    second = funpay_input_signature("123", "Buyer", fragment, "same trade URL", message_id=101)

    assert first == repeated
    assert first != second




def test_extract_steam_trade_url_from_verified_funpay_anchor_href():
    from funpay_orders import extract_steam_trade_url

    fragment = (
        '<div class="message-text"><a href="https://steamcommunity.com/tradeoffer/new/'
        '?partner=123456&token=AbCdEf12">Открыть трейд</a></div>'
    )
    assert extract_steam_trade_url(fragment) == (
        "https://steamcommunity.com/tradeoffer/new/?partner=123456&token=AbCdEf12"
    )



def test_funpay_diagnostic_summarizes_order_match_without_exposing_trade_url():
    from funpay_orders import parse_funpay_history_payload, summarize_funpay_chat_diagnostics

    paid = (
        '<div class="alert alert-with-icon alert-info">'
        'Покупатель Buyer оплатил заказ #ABCD1234: 1 полный сет карточек Steam'
        '</div>'
    )
    buyer_url = (
        '<div class="message-text"><a href="https://steamcommunity.com/tradeoffer/new/'
        '?partner=123&token=PRIVATE_SECRET">Открыть трейд</a></div>'
    )
    timeline = parse_funpay_history_payload(
        _history_payload([
            _history_message(10, 0, paid),
            _history_message(11, 123456789, buyer_url),
        ]),
        expected_chat_id="297865070",
    )
    orders = {
        "fp-order-ABCD1234": {
            "key": "fp-order-ABCD1234",
            "funpay_order_number": "ABCD1234",
            "node_id": "297865070",
            "status": "reserved",
            "sets_total": 1,
            "reservation": {"asset_ids": ["123"]},
        }
    }

    result = summarize_funpay_chat_diagnostics(timeline, orders, "297865070")

    assert result["buyer_id"] == 123456789
    assert result["latest"]["author_kind"] == "buyer"
    assert result["latest_buyer_input"]["has_trade_url"] is True
    assert result["latest_buyer_input"]["trade_partner_id"] == "123"
    assert result["system_events"][0]["order_status"] == "reserved"
    assert result["system_events"][0]["order_node_matches"] is True
    assert result["open_orders"][0]["order_number"] == "ABCD1234"
    assert "PRIVATE_SECRET" not in repr(result)
    assert "steamcommunity.com" not in repr(result)


def test_funpay_diagnostic_does_not_reuse_old_buyer_url_after_latest_refund():
    from funpay_orders import parse_funpay_history_payload, summarize_funpay_chat_diagnostics

    old_url = (
        '<div class="message-text">'
        'https://steamcommunity.com/tradeoffer/new/?partner=123&token=OLD_SECRET'
        '</div>'
    )
    refund = (
        '<div class="alert alert-with-icon alert-info">'
        'Продавец Seller вернул деньги покупателю Buyer по заказу #ABCD1234.'
        '</div>'
    )
    timeline = parse_funpay_history_payload(
        _history_payload([
            _history_message(10, 123456789, old_url),
            _history_message(11, 0, refund),
        ]),
        expected_chat_id="297865070",
    )

    result = summarize_funpay_chat_diagnostics(timeline, {}, "297865070")

    assert result["latest"]["author_kind"] == "system"
    assert result["latest_buyer_input"]["message_id"] is None
    assert result["latest_buyer_input"]["has_trade_url"] is False
    assert result["latest_buyer_input"]["trade_partner_id"] is None
    assert "OLD_SECRET" not in repr(result)



def load_send_trade_offer_function():
    import ast
    import contextlib
    import json
    import logging
    import random
    import time
    import urllib.parse
    from pathlib import Path
    from services.steam_trade_transport import SteamTradeTransport
    from services.steam_trade_adapter import SteamTradeAdapter

    class FakeRequests:
        class RequestException(Exception):
            pass

        post = None

    source = open(Path(__file__).resolve().parents[1] / "bot.py", "r", encoding="utf-8").read()
    tree = ast.parse(source)
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "send_trade_offer"
    )
    namespace = {
        "json": json,
        "logging": logging,
        "random": random,
        "time": time,
        "urllib": urllib,
        "requests": FakeRequests,
        "SteamTradeTransport": SteamTradeTransport,
        "SteamTradeAdapter": SteamTradeAdapter,
        "остановка_активна": lambda _directory: False,
        "DATA_DIR": "synthetic",
        "STEAM_LOGIN": "test-login",
        "STEAM_TRADE_OFFERS_ENABLED": True,
        "extract_steam_trade_url": lambda value: value,
        "get_steam_session": lambda: ("test-session", None),
        "_steam_asf_bot_for_configured_session": lambda: "test-login",
        "проверить_доступность_asf": lambda: (True, "ok"),
        "получить_код_2фа_asf": lambda имя: (True, "A1B2C"),
        "подтвердить_2фа_asf": lambda имя: (True, "ok"),
        "_trade_offer_authorization_is_valid": lambda authorization, asset_ids: (True, ""),
        "validate_trade_recipient": validate_trade_recipient,
        "classify_recipient_match": classify_recipient_match,
        "funpay_orders_lock": contextlib.nullcontext(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["send_trade_offer"], namespace


def test_emergency_stop_blocks_steam_before_network():
    send_trade_offer, namespace = load_send_trade_offer_function()
    namespace["остановка_активна"] = lambda _directory: True
    result = send_trade_offer("https://example.invalid", ["1"], "test")
    assert result[0] == "failed"
    assert result[2] is None


def test_steam_offer_safety_gate_blocks_before_authorization_or_session_access():
    send_trade_offer, namespace = load_send_trade_offer_function()
    namespace["STEAM_TRADE_OFFERS_ENABLED"] = False
    accessed = []
    namespace["_trade_offer_authorization_is_valid"] = lambda *_args: accessed.append("authorization")
    namespace["get_steam_session"] = lambda: accessed.append("session")

    result = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=fake",
        ["12345"],
        "synthetic-order",
        authorization={"source": "funpay"},
    )

    assert result[0] == "failed"
    assert "Steam Trade Offer выключены" in result[1]
    assert result[2] is None
    assert accessed == []


def test_production_steam_offer_gate_defaults_to_false():
    import ast
    from pathlib import Path

    tree = ast.parse((Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8"))
    value = next(
        node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "STEAM_TRADE_OFFERS_ENABLED" for target in node.targets)
    )

    assert ast.literal_eval(value) is False


def test_every_bot_trade_offer_call_passes_an_authorization_object():
    import ast
    from pathlib import Path

    tree = ast.parse((Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8"))
    call_sites = []
    for function in (node for node in tree.body if isinstance(node, ast.FunctionDef)):
        for node in ast.walk(function):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id != "send_trade_offer":
                continue
            authorization_kwarg = any(
                keyword.arg == "authorization"
                or (keyword.arg is None and isinstance(keyword.value, ast.Name) and keyword.value.id == "trade_kwargs")
                for keyword in node.keywords
            )
            call_sites.append((function.name, authorization_kwarg))

    assert len(call_sites) == 2
    assert all(has_authorization for _function, has_authorization in call_sites)


def test_trade_offer_endpoint_is_confined_to_transport_called_by_authorized_sender():
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    endpoint = "https://steamcommunity.com/tradeoffer/new/send"
    occurrences = []
    paths = list(root.glob("*.py"))
    for source_dir in ("services", "runtime", "scripts"):
        paths.extend((root / source_dir).rglob("*.py"))
    for path in paths:
        relative = path.relative_to(root)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in (node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))):
            if any(
                isinstance(node, ast.Constant) and node.value == endpoint
                for node in ast.walk(function)
            ):
                occurrences.append((relative.as_posix(), function.name))

    assert occurrences == [("services/steam_trade_transport.py", "send_offer_form")]

    bot_tree = ast.parse((root / "bot.py").read_text(encoding="utf-8"))
    call_sites = []
    for function in (node for node in bot_tree.body if isinstance(node, ast.FunctionDef)):
        if any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "create_offer"
            for node in ast.walk(function)
        ):
            call_sites.append(function.name)
    assert call_sites == ["send_trade_offer"]

    adapter_tree = ast.parse((root / "services/steam_trade_adapter.py").read_text(encoding="utf-8"))
    transport_call_sites = []
    for function in (node for node in adapter_tree.body if isinstance(node, ast.ClassDef) for node in node.body):
        if isinstance(function, ast.FunctionDef) and any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "send_offer_form"
            for node in ast.walk(function)
        ):
            transport_call_sites.append(function.name)
    assert transport_call_sites == ["create_offer"]


def test_send_trade_offer_without_reservation_is_blocked_before_network(monkeypatch):
    send_trade_offer, namespace = load_send_trade_offer_function()
    namespace["_trade_offer_authorization_is_valid"] = lambda authorization, asset_ids: (False, "резерв отсутствует")
    called = []
    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: called.append(args) or None)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"], "FunPay-123",
    )

    assert outcome == "failed"
    assert "резерв" in message
    assert offer_id is None
    assert called == []


def test_send_trade_offer_without_independent_expected_recipient_is_blocked_before_network(monkeypatch):
    send_trade_offer, namespace = load_send_trade_offer_function()
    called = []
    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: called.append(args) or None)
    authorization = {
        "source": "funpay", "order_key": "test-order", "asset_ids": ["12345"],
        "expected_partner_id": None,
    }

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"], "FunPay-123", authorization=authorization,
    )

    assert outcome == "recipient_unverified"
    assert "Steam-отправка заблокирована" in message
    assert offer_id is None
    assert called == []


def test_send_trade_offer_rejects_buyer_trade_url_without_independent_expected_recipient(monkeypatch):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    namespace["time"].sleep = lambda _seconds: None
    post = Mock()
    monkeypatch.setattr(namespace["requests"], "post", post)

    outcome, _message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
        authorization={
            "source": "funpay",
            "order_key": "test-order",
            "asset_ids": ["12345"],
            "expected_partner_id": None,
            "recipient_source": "buyer_trade_url",
            "recipient_partner_id": "12345678",
        },
    )

    assert outcome == "recipient_unverified"
    assert offer_id is None
    post.assert_not_called()


def test_voucher_offer_without_independent_expected_recipient_is_blocked_before_network(monkeypatch):
    send_trade_offer, namespace = load_send_trade_offer_function()
    called = []
    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: called.append(args) or None)
    authorization = {
        "source": "voucher", "code": "PIN", "asset_ids": ["12345"],
    }

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"], "PIN", authorization=authorization,
    )

    assert outcome == "recipient_unverified"
    assert "Steam-отправка заблокирована" in message
    assert offer_id is None
    assert called == []


def test_voucher_offer_with_ambiguous_persisted_json_is_blocked_before_network():
    import ast
    from pathlib import Path
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    authorization_node = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_trade_offer_authorization_is_valid"
    )
    exec(compile(ast.Module(body=[authorization_node], type_ignores=[]), "bot.py", "exec"), namespace)
    namespace["load_json_for_update"] = Mock(side_effect=ValueError("duplicate JSON key"))
    namespace["DB_FILE"] = "synthetic-voucher-db.json"
    post = Mock()
    session = Mock()
    namespace["requests"].post = post
    namespace["get_steam_session"] = session

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEFGH",
        ["12345"], "PIN",
        authorization={"source": "voucher", "code": "PIN", "asset_ids": ["12345"]},
    )

    assert outcome == "failed"
    assert "хранилище кодов" in message
    assert offer_id is None
    post.assert_not_called()
    session.assert_not_called()


def test_send_trade_offer_wrong_expected_recipient_is_rejected_before_network(monkeypatch):
    send_trade_offer, namespace = load_send_trade_offer_function()
    called = []
    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: called.append(args) or None)
    authorization = {
        "source": "funpay", "order_key": "test-order", "asset_ids": ["12345"],
        "expected_partner_id": "7654321",
    }

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"], "FunPay-123", authorization=authorization,
    )

    assert outcome == "failed"
    assert "Steam-отправка заблокирована" in message
    assert offer_id is None
    assert called == []


@pytest.mark.parametrize(
    "partner_id",
    (
        str(76561197960265728 + 123456789),
        "0",
        "١٢٣",
        str(1 << 32),
        "9" * 5000,
    ),
)
def test_send_trade_offer_rejects_non_account_id_partner_before_session_or_network(
    monkeypatch, partner_id
):
    send_trade_offer, namespace = load_send_trade_offer_function()
    calls = {"session": 0, "post": 0}
    namespace["get_steam_session"] = lambda: calls.__setitem__("session", calls["session"] + 1)
    namespace["requests"].post = lambda *_args, **_kwargs: calls.__setitem__("post", calls["post"] + 1)
    authorization = {
        "source": "funpay",
        "order_key": "synthetic-order",
        "asset_ids": ["12345"],
        "expected_partner_id": partner_id,
    }

    outcome, _message, offer_id = send_trade_offer(
        f"https://steamcommunity.com/tradeoffer/new/?partner={partner_id}&token=ABCDEFGH",
        ["12345"],
        "FunPay-synthetic",
        authorization=authorization,
    )

    assert outcome == "failed"
    assert offer_id is None
    assert calls == {"session": 0, "post": 0}


def test_send_trade_offer_rechecks_order_authorization_immediately_before_post():
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    authorization_check = Mock(side_effect=[(True, ""), (False, "refund was recorded")])
    post = Mock()
    namespace["_trade_offer_authorization_is_valid"] = authorization_check
    namespace["requests"].post = post
    authorization = {
        "source": "funpay",
        "order_key": "order-1",
        "asset_ids": ["12345"],
        "expected_partner_id": "123",
    }

    outcome, _message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        ["12345"],
        "FunPay-order-1",
        authorization=authorization,
    )

    assert outcome == "failed"
    assert offer_id is None
    assert authorization_check.call_count == 2
    assert authorization_check.call_args_list[1].args[0]["trade_partner_id"] == "123"
    post.assert_not_called()


def test_send_trade_offer_holds_funpay_lock_across_final_check_and_post():
    send_trade_offer, namespace = load_send_trade_offer_function()

    class TrackingLock:
        held = False

        def __enter__(self):
            assert not self.held
            self.held = True
            return self

        def __exit__(self, *_args):
            self.held = False

    lock = TrackingLock()
    namespace["funpay_orders_lock"] = lock
    namespace["_trade_offer_authorization_is_valid"] = lambda _authorization, _assets: (True, "")

    class Response:
        status_code = 200

        def json(self):
            return {"strError": "synthetic rejection"}

    def post(*_args, **_kwargs):
        assert lock.held
        return Response()

    namespace["requests"].post = post
    authorization = {
        "source": "funpay", "order_key": "order-1", "asset_ids": ["12345"],
        "expected_partner_id": "123",
    }

    outcome, _message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        ["12345"], "FunPay-order-1", authorization=authorization,
    )

    assert outcome == "failed"
    assert offer_id is None
    assert lock.held is False


def test_funpay_post_authorization_rejects_changed_recipient_in_ledger():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_trade_offer_authorization_is_valid"
    )
    record = {
        "key": "fp-order-ABC123",
        "funpay_order_number": "ABC123",
        "status": "sending",
        "expected_steam_partner_id": "123",
        "steam_trade_partner_id": "123",
        "expected_recipient_verification": {
            "source": "admin_independent_attestation",
            "expected_partner_id": "123",
            "verified_by": 7,
            "verified_at": 100,
        },
        "reservation": {"asset_ids": ["12345"], "steamid64": "76561197960265729"},
    }
    namespace = {
        "STEAM_ID": "76561197960265729",
        "normalize_steam_account_id": normalize_steam_account_id,
        "получатель_подтверждён_для_предпросмотра": получатель_подтверждён_для_предпросмотра,
        "load_funpay_orders": lambda: {"orders": {"fp-order-ABC123": record}},
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    authorization = {
        "source": "funpay",
        "order_key": "fp-order-ABC123",
        "asset_ids": ["12345"],
        "expected_partner_id": "123",
        "trade_partner_id": "123",
        "steamid64": "76561197960265729",
    }

    assert namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"]) == (True, "")
    record["expected_steam_partner_id"] = "999"
    allowed, reason = namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"])
    assert not allowed
    assert "получател" in reason.lower()


def test_funpay_post_authorization_requires_persisted_independent_recipient_attestation():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_trade_offer_authorization_is_valid"
    )
    order_key = "fp-order-ABC123"
    record = {
        "key": order_key,
        "funpay_order_number": "ABC123",
        "status": "sending",
        "expected_steam_partner_id": "123",
        "steam_trade_partner_id": "123",
        "reservation": {"asset_ids": ["12345"], "steamid64": "76561197960265729"},
    }
    namespace = {
        "STEAM_ID": "76561197960265729",
        "normalize_steam_account_id": normalize_steam_account_id,
        "получатель_подтверждён_для_предпросмотра": получатель_подтверждён_для_предпросмотра,
        "load_funpay_orders": lambda: {"orders": {order_key: record}},
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    authorization = {
        "source": "funpay",
        "order_key": order_key,
        "asset_ids": ["12345"],
        "expected_partner_id": "123",
        "trade_partner_id": "123",
        "steamid64": "76561197960265729",
    }

    allowed, reason = namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"])

    assert not allowed
    assert "независим" in reason.lower()


def test_funpay_post_authorization_rejects_buyer_directed_recipient_without_independent_id():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_trade_offer_authorization_is_valid"
    )
    order_key = "fp-order-ABC123"
    record = {
        "key": order_key,
        "funpay_order_number": "ABC123",
        "node_id": "chat-1",
        "status": "sending",
        "steam_trade_partner_id": "123",
        "recipient_authorization": {
            "source": "buyer_trade_url",
            "partner_id": "123",
            "order_key": order_key,
            "node_id": "chat-1",
            "input_kind": "chat_trade_url",
            "authorized_by_auto_delivery": True,
        },
        "reservation": {"asset_ids": ["12345"]},
    }
    namespace = {
        "normalize_steam_account_id": normalize_steam_account_id,
        "load_funpay_orders": lambda: {"orders": {order_key: record}},
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    authorization = {
        "source": "funpay",
        "order_key": order_key,
        "asset_ids": ["12345"],
        "trade_partner_id": "123",
        "recipient_partner_id": "123",
        "recipient_source": "buyer_trade_url",
    }

    allowed, reason = namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"])
    assert not allowed
    assert "получател" in reason.lower()


def test_offer_authorization_requires_matching_persisted_steam_owner():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_trade_offer_authorization_is_valid"
    )
    steam_id = "76561197960265729"
    record = {
        "key": "fp-order-ABC123",
        "funpay_order_number": "ABC123",
        "status": "sending",
        "expected_steam_partner_id": "123",
        "steam_trade_partner_id": "123",
        "expected_recipient_verification": {
            "source": "admin_independent_attestation",
            "expected_partner_id": "123",
            "verified_by": 7,
            "verified_at": 100,
        },
        "reservation": {"asset_ids": ["12345"], "steamid64": steam_id},
    }
    namespace = {
        "STEAM_ID": steam_id,
        "normalize_steam_account_id": normalize_steam_account_id,
        "получатель_подтверждён_для_предпросмотра": получатель_подтверждён_для_предпросмотра,
        "load_funpay_orders": lambda: {"orders": {record["key"]: record}},
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    authorization = {
        "source": "funpay", "order_key": record["key"], "asset_ids": ["12345"],
        "expected_partner_id": "123", "trade_partner_id": "123", "steamid64": steam_id,
    }

    assert namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"]) == (True, "")
    authorization["steamid64"] = "76561197960265730"
    allowed, reason = namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"])
    assert not allowed
    assert "владелец резерва" in reason
    authorization["steamid64"] = steam_id
    record["reservation"]["steamid64"] = "76561197960265730"
    allowed, reason = namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"])
    assert not allowed
    assert "владелец резерва" in reason


def test_send_trade_offer_rejects_reservation_for_non_configured_steam_profile_before_network(monkeypatch):
    import ast
    from pathlib import Path
    from unittest.mock import Mock

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    authorization_function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_trade_offer_authorization_is_valid"
    )
    send_trade_offer, namespace = load_send_trade_offer_function()
    configured_steam_id = "76561197960265729"
    alternate_steam_id = "76561197960265730"
    voucher = {
        "delivery_state": "sending",
        "reserved_asset_ids": ["12345"],
        "steamid64": alternate_steam_id,
    }
    calls = {"session": 0}
    post = Mock()
    namespace.update(
        STEAM_ID=configured_steam_id,
        DB_FILE="synthetic-db.json",
        load_json_for_update=lambda _path, _default: {"vouchers": {"synthetic-code": voucher}},
        get_steam_session=lambda: calls.__setitem__("session", calls["session"] + 1),
    )
    exec(
        compile(ast.Module(body=[authorization_function], type_ignores=[]), "bot.py", "exec"),
        namespace,
    )
    namespace["requests"].post = post

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        ["12345"],
        "synthetic-code",
        authorization={
            "source": "voucher",
            "code": "synthetic-code",
            "asset_ids": ["12345"],
            "steamid64": alternate_steam_id,
            "expected_partner_id": "123",
        },
    )

    assert outcome == "failed"
    assert "настроенным профилем" in message
    assert offer_id is None
    assert calls["session"] == 0
    post.assert_not_called()


def test_voucher_offer_authorization_requires_matching_persisted_steam_owner():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_trade_offer_authorization_is_valid"
    )
    steam_id = "76561197960265729"
    voucher = {"delivery_state": "sending", "reserved_asset_ids": ["12345"], "steamid64": steam_id}
    namespace = {
        "STEAM_ID": steam_id,
        "load_json_for_update": lambda _path, _default: {"vouchers": {"PIN": voucher}},
        "DB_FILE": "synthetic-db.json",
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    authorization = {"source": "voucher", "code": "PIN", "asset_ids": ["12345"], "steamid64": steam_id}

    assert namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"]) == (True, "")
    voucher.pop("steamid64")
    allowed, reason = namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"])
    assert not allowed
    assert "владелец резерва" in reason


@pytest.mark.parametrize("bad_assets", (["12345", "12345"], ["12345", "invalid"], ["12345", "١٢٣"]))
@pytest.mark.parametrize("bad_location", ("argument", "authorization", "reservation"))
@pytest.mark.parametrize("auth_source", ("funpay", "voucher"))
def test_offer_post_rejects_malformed_asset_ids_before_steam_api(bad_assets, bad_location, auth_source):
    import ast
    from pathlib import Path
    from unittest.mock import Mock

    source_text = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source_text)
    authorization_node = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_trade_offer_authorization_is_valid"
    )
    send_trade_offer, namespace = load_send_trade_offer_function()
    record = (
        {
            "key": "fp-order-ABC123",
            "funpay_order_number": "ABC123",
            "status": "sending",
            "reservation": {"asset_ids": bad_assets if bad_location == "reservation" else ["12345"]},
        }
        if auth_source == "funpay"
        else {
            "delivery_state": "sending",
            "reserved_asset_ids": bad_assets if bad_location == "reservation" else ["12345"],
        }
    )
    calls = {"session": 0}
    namespace.update(
        normalize_steam_account_id=normalize_steam_account_id,
        load_funpay_orders=lambda: {"orders": {record["key"]: record}} if auth_source == "funpay" else {},
        load_json=lambda _path, default: {"vouchers": {"synthetic-code": record}},
        load_json_for_update=lambda _path, default: {"vouchers": {"synthetic-code": record}},
        DB_FILE="synthetic-db.json",
        get_steam_session=lambda: calls.__setitem__("session", calls["session"] + 1),
    )
    exec(compile(ast.Module(body=[authorization_node], type_ignores=[]), "bot.py", "exec"), namespace)
    post = Mock()
    namespace["requests"].post = post
    authorization = {"source": auth_source, "asset_ids": bad_assets if bad_location == "authorization" else ["12345"]}
    if auth_source == "funpay":
        authorization["order_key"] = record["key"]
    else:
        authorization["code"] = "synthetic-code"

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        bad_assets if bad_location == "argument" else ["12345"],
        "synthetic-order",
        authorization=authorization,
    )

    assert outcome == "failed"
    assert "Steam-отправка заблокирована" in message
    assert offer_id is None
    assert calls["session"] == 0
    post.assert_not_called()


def test_funpay_post_authorization_rejects_fallback_key_without_stable_order_number():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_trade_offer_authorization_is_valid"
    )
    order_key = "fp-chat-node-1-0123456789abcdef"
    record = {
        "key": order_key,
        "status": "sending",
        "reservation": {"asset_ids": ["12345"]},
    }
    namespace = {
        "normalize_steam_account_id": normalize_steam_account_id,
        "load_funpay_orders": lambda: {"orders": {order_key: record}},
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    authorization = {
        "source": "funpay",
        "order_key": order_key,
        "asset_ids": ["12345"],
    }

    allowed, reason = namespace["_trade_offer_authorization_is_valid"](authorization, ["12345"])

    assert not allowed
    assert "стабильный номер FunPay" in reason


def test_trade_url_for_fallback_payment_record_is_blocked_before_delivery():
    from unittest.mock import Mock

    from funpay_orders import payment_key

    _, _, namespace = load_reserve_and_refund_functions()
    text = "Оплата получена: 1 сет Steam"
    key = payment_key("node-1", text)
    record, _created = register_payment(
        {}, node_id="node-1", buyer="Buyer", text=text,
        sets_per_item=1, quantity=1,
    )
    ledger = {"orders": {key: record}, "refunds": {}}
    send = Mock()
    save = Mock()
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: ledger,
        save_json=save,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
        FP_ORDERS_FILE="orders.json",
    )

    result_record, result, detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert result == "unmatched"
    assert "устойчивого номера FunPay" in detail
    assert result_record["status"] == "review"
    assert result_record["reservation"] is None
    send.assert_not_called()
    save.assert_not_called()


def test_send_trade_offer_without_offer_id_and_without_error_is_uncertain(monkeypatch):
    send_trade_offer, namespace = load_send_trade_offer_function()

    class Response:
        status_code = 200

        def json(self):
            return {"success": True}

    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: Response())

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "unknown"
    assert "результат неясен" in message
    assert offer_id is None


def test_send_trade_offer_non_object_success_json_is_uncertain_and_not_retried(monkeypatch):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()

    class Response:
        status_code = 200

        def json(self):
            return []

    post = Mock(return_value=Response())
    monkeypatch.setattr(namespace["requests"], "post", post)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "unknown"
    assert "результат создания предложения неясен" in message
    assert offer_id is None
    post.assert_called_once()


@pytest.mark.parametrize("offer_id", ("", "offer-123", "1" * 33, "１２３４"))
def test_send_trade_offer_malformed_offer_id_is_uncertain_without_confirmation(monkeypatch, offer_id):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()

    class Response:
        status_code = 200

        def json(self):
            return {"tradeofferid": offer_id}

    post = Mock(return_value=Response())
    confirm = Mock(return_value=(True, "confirmed"))
    monkeypatch.setattr(namespace["requests"], "post", post)
    monkeypatch.setitem(namespace, "подтвердить_2фа_asf", confirm)

    outcome, message, returned_offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "unknown"
    assert "результат создания предложения неясен" in message
    assert returned_offer_id is None
    post.assert_called_once()
    confirm.assert_not_called()


def test_send_trade_offer_rate_limit_is_uncertain(monkeypatch):
    send_trade_offer, namespace = load_send_trade_offer_function()

    class Response:
        status_code = 429

        def json(self):
            return {"error": "rate limited"}

    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: Response())

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "unknown"
    assert "429" in message
    assert "результат создания предложения неясен" in message
    assert offer_id is None


def test_send_trade_offer_http_408_is_uncertain_and_not_retried(monkeypatch):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    response = type("Response", (), {"status_code": 408})()
    post = Mock(return_value=response)
    monkeypatch.setattr(namespace["requests"], "post", post)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "unknown"
    assert "408" in message and "результат создания предложения неясен" in message
    assert offer_id is None
    post.assert_called_once()


def test_send_trade_offer_http_409_is_uncertain_and_not_retried(monkeypatch):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    response = type("Response", (), {"status_code": 409})()
    post = Mock(return_value=response)
    monkeypatch.setattr(namespace["requests"], "post", post)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "unknown"
    assert "409" in message and "результат создания предложения неясен" in message
    assert offer_id is None
    post.assert_called_once()


@pytest.mark.parametrize("status_code", (500, 502, 503))
def test_send_trade_offer_http_5xx_is_uncertain_without_parsing_or_retry(monkeypatch, status_code):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    response = type("Response", (), {"status_code": status_code, "json": Mock()})()
    post = Mock(return_value=response)
    monkeypatch.setattr(namespace["requests"], "post", post)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"], "FunPay-123",
    )

    assert outcome == "unknown"
    assert f"HTTP {status_code}" in message
    assert "результат создания предложения неясен" in message
    assert offer_id is None
    post.assert_called_once()
    response.json.assert_not_called()


@pytest.mark.parametrize("parse_error", ("value_error", "request_exception"))
def test_send_trade_offer_malformed_success_body_is_uncertain_without_retry(monkeypatch, parse_error):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    error = (
        ValueError("malformed token=SYNTHETIC_SECRET")
        if parse_error == "value_error"
        else namespace["requests"].RequestException("truncated token=SYNTHETIC_SECRET")
    )
    logger = Mock()

    class Response:
        status_code = 200

        def json(self):
            raise error

    post = Mock(return_value=Response())
    monkeypatch.setattr(namespace["requests"], "post", post)
    monkeypatch.setitem(namespace, "logging", logger)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"], "FunPay-123",
    )

    assert outcome == "unknown"
    assert "результат создания предложения неясен" in message
    assert "SYNTHETIC_SECRET" not in message
    assert "SYNTHETIC_SECRET" not in str(logger.mock_calls)
    logger.assert_not_called()
    assert offer_id is None
    post.assert_called_once()


def test_send_trade_offer_http_400_is_definite_rejection(monkeypatch):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    response = type("Response", (), {
        "status_code": 400,
        "json": lambda self: {"error": "invalid request token=SYNTHETIC_SECRET; sessionid=SYNTHETIC_SESSION"},
    })()
    post = Mock(return_value=response)
    logger = Mock()
    monkeypatch.setattr(namespace["requests"], "post", post)
    monkeypatch.setitem(namespace, "logging", logger)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "failed"
    assert "HTTP 400" in message
    assert "SYNTHETIC_SECRET" not in message
    assert "SYNTHETIC_SESSION" not in message
    logger.assert_not_called()
    assert offer_id is None
    post.assert_called_once()


def test_send_trade_offer_request_timeout_is_uncertain_without_retry_or_secret_leak(monkeypatch):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    post = Mock(side_effect=namespace["requests"].RequestException("token=SYNTHETIC_SECRET"))
    logger = Mock()
    monkeypatch.setattr(namespace["requests"], "post", post)
    monkeypatch.setitem(namespace, "logging", logger)
    authorization = {
        "source": "funpay",
        "order_key": "order-1",
        "asset_ids": ["12345"],
        "expected_partner_id": "123",
    }

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEF12",
        ["12345"], "FunPay-123", authorization=authorization,
    )

    assert outcome == "unknown"
    assert "результат неясен" in message
    assert "SYNTHETIC_SECRET" not in message
    assert "SYNTHETIC_SECRET" not in str(logger.mock_calls)
    logger.assert_not_called()
    assert offer_id is None
    post.assert_called_once()


def test_send_trade_offer_with_explicit_steam_error_is_definite_failure(monkeypatch):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    logger = Mock()

    class Response:
        status_code = 200

        def json(self):
            return {"strError": "Trade URL is invalid token=UPSTREAM_SECRET; sessionid=SESSION_SECRET"}

    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: Response())
    monkeypatch.setitem(namespace, "logging", logger)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "failed"
    assert "Steam отклонил создание предложения" in message
    assert "UPSTREAM_SECRET" not in message
    assert "SESSION_SECRET" not in message
    logger.assert_not_called()
    assert offer_id is None


def test_send_trade_offer_does_not_echo_asf_confirmation_response(monkeypatch):
    send_trade_offer, namespace = load_send_trade_offer_function()

    class Response:
        status_code = 200

        def json(self):
            return {"tradeofferid": "987654321"}

    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: Response())
    monkeypatch.setattr(namespace["time"], "sleep", lambda *_args: None)
    monkeypatch.setitem(namespace, "подтвердить_2фа_asf", lambda _login: (False, "cookie=ASF_SECRET"))

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"], "FunPay-123",
    )

    assert outcome == "created_unconfirmed"
    assert offer_id == "987654321"
    assert "ASF_SECRET" not in message
    assert "не отправлять" in message


def test_send_trade_offer_preserves_known_id_when_asf_confirmation_raises(monkeypatch):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()

    class Response:
        status_code = 200

        def json(self):
            return {"tradeofferid": "987654321"}

    post = Mock(return_value=Response())
    confirm = Mock(side_effect=RuntimeError("synthetic-secret-cookie"))
    logger = Mock()
    monkeypatch.setattr(namespace["requests"], "post", post)
    monkeypatch.setattr(namespace["time"], "sleep", lambda *_args: None)
    monkeypatch.setitem(namespace, "подтвердить_2фа_asf", confirm)
    monkeypatch.setitem(namespace, "logging", logger)

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"], "FunPay-123",
    )

    assert outcome == "created_unconfirmed"
    assert offer_id == "987654321"
    assert "synthetic-secret-cookie" not in message
    assert "не отправлять" in message
    logger.warning.assert_called_once_with(
        "ASF confirmation failed after Steam offer %s was created (%s)",
        "987654321",
        "RuntimeError",
    )
    assert "synthetic-secret-cookie" not in str(logger.mock_calls)
    post.assert_called_once()
    confirm.assert_called_once_with("test-login")


def test_send_trade_offer_blocks_asf_profile_mismatch_before_session_or_network():
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    namespace["_steam_asf_bot_for_configured_session"] = Mock(
        side_effect=ValueError("профиль не совпадает")
    )
    session = Mock()
    post = Mock()
    namespace["get_steam_session"] = session
    namespace["requests"].post = post

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "failed"
    assert "ASF" in message and "STEAM_ID" in message
    assert offer_id is None
    session.assert_not_called()
    post.assert_not_called()


def load_reserve_and_refund_functions():
    import ast
    import pathlib

    source = (
        pathlib.Path(__file__).resolve().parents[1] / "bot.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {
            "reserve_funpay_order", "register_funpay_payment", "register_funpay_refund",
            "register_funpay_completion", "record_funpay_buyer_input", "record_consumed_asset_ids",
        }
    }
    namespace = {
        "time": __import__("time"),
        "delivery_lock": __import__("contextlib").nullcontext(),
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
        "normalize_steam_account_id": normalize_steam_account_id,
        "consume_reservation_from_cache": lambda _reservation: True,
    }
    namespace["оценить_реальную_выдачу"] = lambda *args, **kwargs: (type("Результат", (), {"решение": type("Решение", (), {"value": "разрешить"})()})(), None)
    exec(
        compile(
            ast.Module(
                body=list(functions.values()),
                type_ignores=[],
            ),
            "bot.py",
            "exec",
        ),
        namespace,
    )
    return namespace["reserve_funpay_order"], namespace["register_funpay_refund"], namespace


def test_funpay_reservation_persists_inventory_steam_owner():
    from unittest.mock import Mock

    reserve, _, namespace = load_reserve_and_refund_functions()
    steam_id = "76561197960265729"
    cache = {"steamid64": steam_id, "games": {}}
    namespace.update({
        "delivery_lock": __import__("contextlib").nullcontext(),
        "pick_cards_for_sets": lambda _sets: (["12345"], (cache, ["Game"], []), None),
        "save_json": Mock(),
        "log_funpay_audit": Mock(),
        "time": __import__("time"),
        "FP_ORDERS_FILE": "orders.json",
        "CACHE_FILE": "cache.json",
    })
    record = {"key": "fp-order-ABC123", "sets_total": 1, "status": "paid"}

    reserved, _message = reserve(record, {"orders": {record["key"]: record}})

    assert reserved is True
    assert record["reservation"]["steamid64"] == steam_id


def test_corrupt_funpay_ledger_blocks_buyer_input_before_steam_or_write():
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    load_ledger = Mock(side_effect=ValueError("Invalid FunPay order ledger; processing is blocked."))
    send = Mock()
    save = Mock()
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=load_ledger,
        save_json=save,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
        FP_ORDERS_FILE="orders.json",
    )

    with pytest.raises(ValueError, match="processing is blocked"):
        namespace["record_funpay_buyer_input"](
            "node-1",
            "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
            "chat_trade_url",
            selected_order_key="order-1",
        )

    load_ledger.assert_called_once()
    send.assert_not_called()
    save.assert_not_called()


def test_definite_steam_rejection_retains_reservation_for_controlled_retry():
    from copy import deepcopy
    from contextlib import nullcontext
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-definite-reject"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {key: {
        "key": key,
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}}
    send = Mock(return_value=("failed", "Steam отклонил запрос.", None))

    def save_json(path, data):
        assert path == "orders.json"
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert result == "retry_required"
    assert record["reservation"] == reservation
    assert persistent["orders"][key]["reservation"] == reservation
    assert record["status"] == "retry_required"
    assert send.call_count == 1


def test_created_unconfirmed_offer_id_is_durable_and_replay_never_posts_again():
    from copy import deepcopy
    from contextlib import nullcontext
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-asf-unconfirmed"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {key: {
        "key": key,
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}, "refunds": {}}
    send = Mock(return_value=("created_unconfirmed", "ASF confirmation unavailable", "987654321"))

    def save_json(path, data):
        assert path == "orders.json"
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_funpay_order_number=lambda _text: None,
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )
    trade_url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH"

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1", trade_url, "chat_trade_url", selected_order_key=key,
    )

    assert result == "offer_pending_confirmation"
    assert record["status"] == "offer_pending_confirmation"
    assert record["steam_trade_offer_id"] == "987654321"
    assert record["steam_offer_confirmed"] is False
    assert record["reservation"] == reservation
    assert persistent["orders"][key]["steam_trade_offer_id"] == "987654321"

    replay, replay_result, _detail = namespace["record_funpay_buyer_input"](
        "node-1", trade_url, "chat_trade_url", selected_order_key=key,
    )

    assert replay_result == "duplicate"
    assert replay["steam_trade_offer_id"] == "987654321"
    assert replay["reservation"] == reservation
    send.assert_called_once()


def test_concurrent_funpay_buyer_input_creates_only_one_steam_call():
    from copy import deepcopy
    from threading import Event, Lock, Thread
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    order_key = "fp-order-concurrent"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {order_key: {
        "key": order_key,
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}}
    lock = Lock()
    sender_entered = Event()
    permit_sender_finish = Event()
    send = Mock()

    def send_once(*_args, **_kwargs):
        send()
        sender_entered.set()
        assert permit_sender_finish.wait(3), "test did not release mocked Steam boundary"
        return "unknown", "uncertain", None

    def save_json(path, data):
        assert path == "orders.json"
        assert lock.locked()
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=lock,
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send_once,
        restore_reservation_to_cache=Mock(),
    )
    results = []
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH"

    def deliver():
        results.append(namespace["record_funpay_buyer_input"](
            "node-1", url, "chat_trade_url", selected_order_key=order_key,
        ))

    first = Thread(target=deliver)
    first.start()
    assert sender_entered.wait(3), "first call did not reach mocked Steam boundary"
    second = Thread(target=deliver)
    second.start()
    second.join(3)
    permit_sender_finish.set()
    first.join(3)

    assert not first.is_alive() and not second.is_alive()
    assert send.call_count == 1
    assert len(results) == 2
    assert sorted(result for _record, result, _detail in results) == ["delivery_uncertain", "in_progress"]
    assert persistent["orders"][order_key]["status"] == "delivery_uncertain"
    assert persistent["orders"][order_key]["reservation"] == reservation


def test_funpay_sending_ledger_write_failure_stops_before_steam_and_retry_keeps_reservation():
    from copy import deepcopy
    from contextlib import nullcontext
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    order_key = "fp-order-send-save-failure"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {order_key: {
        "key": order_key,
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}}
    fail_first_write = True
    writes = []
    send = Mock(return_value=("unknown", "uncertain", None))

    def save_json(path, data):
        nonlocal fail_first_write
        writes.append(path)
        if fail_first_write:
            fail_first_write = False
            raise OSError("synthetic ledger write failure")
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH"

    with pytest.raises(OSError, match="synthetic ledger write failure"):
        namespace["record_funpay_buyer_input"](
            "node-1", url, "chat_trade_url", selected_order_key=order_key,
        )

    assert persistent["orders"][order_key]["status"] == "reserved"
    assert persistent["orders"][order_key]["reservation"] == reservation
    send.assert_not_called()

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1", url, "chat_trade_url", selected_order_key=order_key,
    )

    assert result == "delivery_uncertain"
    assert record["status"] == "delivery_uncertain"
    assert record["reservation"] == reservation
    send.assert_called_once()
    assert writes == ["orders.json", "orders.json", "orders.json"]


@pytest.mark.parametrize("failed_final_writes", (1, 2))
@pytest.mark.parametrize(
    "outcome,expected_status",
    (("sent", "offer_sent"), ("created_unconfirmed", "offer_pending_confirmation")),
)
def test_post_offer_ledger_write_failure_retries_once_and_blocks_replay(
    failed_final_writes, outcome, expected_status,
):
    from copy import deepcopy
    from contextlib import nullcontext
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    order_key = "fp-order-post-offer-save-failure"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {order_key: {
        "key": order_key,
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}}
    writes = 0
    send = Mock(return_value=(outcome, "created", "steam-offer-1"))

    def save_json(path, data):
        nonlocal writes
        assert path == "orders.json"
        writes += 1
        if 2 <= writes < 2 + failed_final_writes:
            raise OSError("synthetic post-offer ledger write failure")
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
        logging=Mock(),
    )
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH"

    if failed_final_writes == 1:
        record, result, _detail = namespace["record_funpay_buyer_input"](
            "node-1", url, "chat_trade_url", selected_order_key=order_key,
        )
        assert result == expected_status
        assert record["steam_trade_offer_id"] == "steam-offer-1"
    else:
        record, result, detail = namespace["record_funpay_buyer_input"](
            "node-1", url, "chat_trade_url", selected_order_key=order_key,
        )
        assert result == "delivery_uncertain"
        assert record["status"] == "delivery_uncertain"
        assert record["steam_trade_offer_id"] == "steam-offer-1"
        assert "steam-offer-1" in detail

    persisted_record = persistent["orders"][order_key]
    assert persisted_record["reservation"] == reservation
    if failed_final_writes == 1:
        assert persisted_record["status"] == expected_status
        assert persisted_record["steam_trade_offer_id"] == "steam-offer-1"
    else:
        assert persisted_record["status"] == "sending"
        assert persisted_record.get("steam_trade_offer_id") is None
    send.assert_called_once()

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1", url, "chat_trade_url", selected_order_key=order_key,
    )

    assert result == ("duplicate" if failed_final_writes == 1 else "in_progress")
    assert record["status"] == (expected_status if failed_final_writes == 1 else "sending")
    assert record["reservation"] == reservation
    assert writes == 3
    send.assert_called_once()
    assert "synthetic post-offer ledger write failure" not in str(namespace["logging"].mock_calls)


def test_audit_log_failure_after_offer_persistence_does_not_hide_success_or_offer_id():
    from copy import deepcopy
    from contextlib import nullcontext
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    order_key = "fp-order-audit-failure"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {order_key: {
        "key": order_key,
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}}
    audit = Mock(side_effect=OSError("synthetic audit sink failure"))
    send = Mock(return_value=("sent", "created", "steam-offer-987"))

    def save_json(path, data):
        assert path == "orders.json"
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=audit,
        logging=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )

    record, result, detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=order_key,
    )

    assert result == "offer_sent"
    assert record["steam_trade_offer_id"] == "steam-offer-987"
    assert persistent["orders"][order_key]["steam_trade_offer_id"] == "steam-offer-987"
    assert detail.startswith("Аудит: ")
    send.assert_called_once()
    audit.assert_called_once()
    assert "synthetic audit sink failure" not in str(namespace["logging"].mock_calls)


def test_telegram_notification_failure_after_offer_commit_does_not_repeat_steam_post():
    import ast
    import html
    import re
    from copy import deepcopy
    from contextlib import nullcontext
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    order_key = "fp-order-telegram-notify-failure"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {order_key: {
        "key": order_key,
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}}
    steam_post = Mock(return_value=("sent", "created", "steam-offer-555"))

    def save_json(path, data):
        assert path == "orders.json"
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=steam_post,
    )

    record, outcome, detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=order_key,
    )
    assert outcome == "offer_sent"
    assert persistent["orders"][order_key]["steam_trade_offer_id"] == "steam-offer-555"

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_report_funpay_input_result"
    )
    function.decorator_list = []
    telegram = SimpleNamespace(send_message=Mock(side_effect=RuntimeError("synthetic Telegram API failure")))
    report_ns = {"bot": telegram, "re": re, "redact_text": lambda value: value, "html": html}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), report_ns)
    with pytest.raises(RuntimeError, match="synthetic Telegram API failure"):
        report_ns["_report_funpay_input_result"](
            7, "node-1", record, outcome, detail, "chat_trade_url",
        )

    replay, replay_result, _ = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=order_key,
    )
    assert replay_result == "duplicate"
    assert replay["steam_trade_offer_id"] == "steam-offer-555"
    steam_post.assert_called_once()


def test_telegram_notification_failure_after_uncertain_result_keeps_quarantine_and_reservation():
    import ast
    import html
    import re
    from copy import deepcopy
    from contextlib import nullcontext
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    order_key = "fp-order-uncertain-notify-failure"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {order_key: {
        "key": order_key,
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}}
    steam_post = Mock(return_value=("unknown", "Steam request timed out; result uncertain.", None))

    def save_json(path, data):
        assert path == "orders.json"
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=steam_post,
    )

    record, outcome, detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=order_key,
    )
    assert outcome == "delivery_uncertain"
    assert persistent["orders"][order_key]["status"] == "delivery_uncertain"
    assert persistent["orders"][order_key]["reservation"] == reservation

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_report_funpay_input_result"
    )
    function.decorator_list = []
    telegram = SimpleNamespace(send_message=Mock(side_effect=RuntimeError("synthetic Telegram timeout")))
    report_ns = {"bot": telegram, "re": re, "redact_text": lambda value: value, "html": html}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), report_ns)
    with pytest.raises(RuntimeError, match="synthetic Telegram timeout"):
        report_ns["_report_funpay_input_result"](
            7, "node-1", record, outcome, detail, "chat_trade_url",
        )

    replay, replay_result, _ = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=order_key,
    )
    assert replay_result == "uncertain"
    assert replay["status"] == "delivery_uncertain"
    assert replay["reservation"] == reservation
    steam_post.assert_called_once()


def test_reserve_then_refund_restores_reserved_assets():
    reserve_funpay_order, register_funpay_refund, namespace = (
        load_reserve_and_refund_functions()
    )
    saved = []
    restored = []

    def fake_save_json(path, data):
        saved.append((path, data))

    def fake_pick_cards_for_sets(_sets_total):
        return (
            ["asset-1"],
            ({"cached": True}, [{"game": "Game A"}], {"asset-1": "cache"}),
            None,
        )

    def fake_restore_reservation_to_cache(reservation):
        restored.append(reservation)
        return True

    namespace.update(
        {
            "save_json": fake_save_json,
            "pick_cards_for_sets": fake_pick_cards_for_sets,
            "restore_reservation_to_cache": fake_restore_reservation_to_cache,
            "log_funpay_audit": lambda *args, **kwargs: None,
            "FP_ORDERS_FILE": "orders.json",
            "CACHE_FILE": "cache.json",
            "extract_order_number": lambda text: "ABC123"
            if "#ABC123" in text
            else None,
        }
    )

    record = {
        "key": "fp-order-ABC123",
        "node_id": "node-1",
        "funpay_order_number": "ABC123",
        "status": "awaiting_input",
        "sets_total": 1,
    }
    ledger = {"orders": {"fp-order-ABC123": record}, "refunds": {}}
    namespace["load_funpay_orders"] = lambda: ledger

    reserved, reserve_message = reserve_funpay_order(record, ledger)
    assert reserved
    assert reserve_message == "Карточки зарезервированы."
    assert record["status"] == "reserved"
    assert record["reservation"]["asset_ids"] == ["asset-1"]

    result, refunded_record = register_funpay_refund(
        "node-1",
        "Продавец вернул деньги покупателю по заказу #ABC123.",
    )

    assert result == "refunded"
    assert refunded_record is record
    assert record["status"] == "refunded"
    assert record["reservation"] is None
    assert "consumed_asset_ids" not in record
    assert len(restored) == 1
    restored_reservation = restored[0]
    assert restored_reservation["asset_ids"] == ["asset-1"]
    assert restored_reservation["asset_locations"] == {"asset-1": "cache"}
    assert restored_reservation["picked_games"] == [{"game": "Game A"}]
    assert isinstance(restored_reservation["created_at"], int)
    assert any(path == "orders.json" for path, _data in saved)


@pytest.mark.parametrize("failed_write", ("orders.json", "cache.json"))
def test_reservation_write_failure_never_exposes_assets_for_reuse(failed_write):
    from copy import deepcopy
    from unittest.mock import Mock

    reserve, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    cache = {"games": {"Game": {"Card": ["1"]}}, "total_cards": 1}
    updated_cache = {"games": {"Game": {"Card": []}}, "total_cards": 0}
    record = {"key": key, "status": "awaiting_input", "sets_total": 1}
    ledger = {"orders": {key: record}, "refunds": {}}
    persisted = {"orders": {key: deepcopy(record)}, "refunds": {}}
    cache_persisted = deepcopy(cache)
    cache_write = Mock()
    attempted_writes = []

    def save_json(path, data):
        nonlocal persisted, cache_persisted
        attempted_writes.append(path)
        if path == failed_write:
            raise OSError("synthetic atomic write failure")
        if path == "orders.json":
            persisted = deepcopy(data)
        elif path == "cache.json":
            cache_write()
            cache_persisted = deepcopy(data)

    namespace.update(
        delivery_lock=__import__("contextlib").nullcontext(),
        pick_cards_for_sets=lambda _sets: (
            ["1"],
            (deepcopy(updated_cache), ["Game"], [{"game": "Game", "card": "Card", "asset_id": "1"}]),
            None,
        ),
        save_json=save_json,
        log_funpay_audit=Mock(),
        FP_ORDERS_FILE="orders.json",
        CACHE_FILE="cache.json",
    )

    with pytest.raises(OSError, match="synthetic atomic write failure"):
        reserve(record, ledger)

    if failed_write == "orders.json":
        assert attempted_writes == ["orders.json"]
        assert persisted["orders"][key].get("reservation") is None
        assert cache_persisted == cache
        cache_write.assert_not_called()
    else:
        assert attempted_writes == ["orders.json", "cache.json"]
        reservation = persisted["orders"][key]["reservation"]
        assert reservation["asset_ids"] == ["1"]
        assert cache_persisted == cache
        from funpay_orders import filter_reserved_assets

        available = filter_reserved_assets(cache_persisted, persisted["orders"], {})
        assert available["games"]["Game"]["Card"] == []
        cache_write.assert_not_called()


def test_refund_after_manually_verified_accepted_offer_keeps_stock_out_of_cache():
    from copy import deepcopy
    from unittest.mock import Mock

    _, register_funpay_refund, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    evidence = {
        "source": "steam_offer_history",
        "partner_id": "716429282",
        "asset_count": 2,
        "verified_by": 7,
        "verified_at": 123,
    }
    record = {
        "key": key,
        "node_id": "node-1",
        "status": "completed",
        "steam_trade_offer_id": "offer-1",
        "manual_recipient_verification": evidence,
        "consumed_asset_ids": ["1001", "1002"],
        "reservation": None,
    }
    persisted = {
        "orders": {key: record},
        "refunds": {},
        "terminal_order_keys": {key: "completed"},
    }
    restored = Mock(return_value=True)
    saved = []

    def save_ledger(path, data):
        persisted.clear()
        persisted.update(deepcopy(data))
        saved.append((path, deepcopy(data)))

    audit = Mock()
    namespace.update(
        load_funpay_orders=lambda: deepcopy(persisted),
        save_json=save_ledger,
        restore_reservation_to_cache=restored,
        extract_order_number=lambda _text: "ABC123",
        log_funpay_audit=audit,
        FP_ORDERS_FILE="orders.json",
    )

    outcome, refunded = register_funpay_refund(
        "node-1", "Системный возврат по заказу #ABC123.",
    )

    assert outcome == "manual_review"
    assert refunded["status"] == "refund_review"
    assert refunded["reservation"] is None
    assert refunded["manual_recipient_verification"] == evidence
    assert refunded["consumed_asset_ids"] == ["1001", "1002"]
    assert refunded["funpay_refunded"] is True
    restored.assert_not_called()
    assert saved and saved[0][0] == "orders.json"

    replay, duplicate = register_funpay_refund(
        "node-1", "Повторное системное сообщение о возврате #ABC123.",
    )
    assert replay == "duplicate"
    assert duplicate["status"] == "refund_review"
    assert len(saved) == 1
    restored.assert_not_called()
    assert audit.call_count == 2


@pytest.mark.parametrize(
    "expected_partner,trade_partner,verification,review_reason",
    [
        (None, "123", None, None),
        ("123", "123", None, None),
        ("123", "123", {
            "source": "pre_send", "expected_partner_id": "123", "trade_partner_id": "999", "verified_at": 1,
        }, None),
        ("123", "123", {
            "source": "pre_send", "expected_partner_id": "123", "trade_partner_id": "123", "verified_at": 1,
        }, "wrong_recipient"),
    ],
)
def test_funpay_completion_requires_matching_pre_send_recipient_evidence(
    expected_partner, trade_partner, verification, review_reason,
):
    from copy import deepcopy
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    reservation = {"asset_ids": ["1"]}
    record = {
        "key": "fp-order-ABC123",
        "node_id": "node-1",
        "status": "offer_sent",
        "steam_trade_offer_id": "offer-1",
        "expected_steam_partner_id": expected_partner,
        "steam_trade_partner_id": trade_partner,
        "steam_recipient_verification": verification,
        "reservation": reservation,
    }
    if review_reason:
        record["manual_review_reason"] = review_reason
    ledger = {"orders": {record["key"]: record}, "refunds": {}, "terminal_order_keys": {}}
    saved = []
    audit = Mock()
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: ledger,
        save_json=lambda path, data: saved.append((path, deepcopy(data))),
        log_funpay_audit=audit,
        extract_order_number=lambda _text: "ABC123",
        FP_ORDERS_FILE="orders.json",
    )

    outcome, result = namespace["register_funpay_completion"](
        "node-1", "Покупатель подтвердил выполнение заказа #ABC123.",
    )

    assert outcome == "manual_review"
    assert result["status"] == "completion_review"
    assert result["manual_review_reason"] == "recipient_unverified"
    assert result["reservation"] == reservation
    assert result["funpay_completed"] is True
    assert saved and saved[0][0] == "orders.json"
    assert audit.call_args.args[4] == "manual_review"

    outcome, duplicate = namespace["register_funpay_completion"](
        "node-1", "Повторное подтверждение выполнения заказа #ABC123.",
    )
    assert outcome == "duplicate"
    assert duplicate["reservation"] == reservation
    assert len(saved) == 1


def test_funpay_completion_closes_order_only_with_persisted_pre_send_recipient_evidence():
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    evidence = {
        "source": "pre_send",
        "expected_partner_id": "123",
        "trade_partner_id": "123",
        "verified_at": 1,
    }
    record = {
        "key": "fp-order-ABC123",
        "node_id": "node-1",
        "status": "offer_sent",
        "steam_trade_offer_id": "offer-1",
        "expected_steam_partner_id": "123",
        "steam_trade_partner_id": "123",
        "steam_recipient_verification": evidence,
        "reservation": {"asset_ids": ["1"]},
    }
    ledger = {"orders": {record["key"]: record}, "refunds": {}, "terminal_order_keys": {}}
    save = Mock()
    consume = Mock(return_value=True)
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: ledger,
        save_json=save,
        log_funpay_audit=Mock(),
        consume_reservation_from_cache=consume,
        extract_order_number=lambda _text: "ABC123",
        FP_ORDERS_FILE="orders.json",
    )

    outcome, result = namespace["register_funpay_completion"](
        "node-1", "Покупатель подтвердил выполнение заказа #ABC123.",
    )

    assert outcome == "completed"
    assert result["status"] == "completed"
    assert result["reservation"] is None
    assert result["consumed_asset_ids"] == ["1"]
    assert ledger["terminal_order_keys"][record["key"]] == "completed"
    consume.assert_called_once_with({"asset_ids": ["1"]})
    save.assert_called_once_with("orders.json", ledger)


def test_completion_ledger_save_failure_keeps_stock_tombstoned_for_safe_replay():
    from copy import deepcopy
    from unittest.mock import Mock
    from funpay_orders import consume_reserved_assets

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["1"]}
    order = {
        "key": key,
        "node_id": "node-1",
        "status": "offer_sent",
        "steam_trade_offer_id": "offer-1",
        "expected_steam_partner_id": "123",
        "steam_trade_partner_id": "123",
        "steam_recipient_verification": {
            "source": "pre_send",
            "expected_partner_id": "123",
            "trade_partner_id": "123",
        },
        "reservation": reservation,
    }
    files = {
        "orders.json": {"orders": {key: order}, "refunds": {}, "terminal_order_keys": {}},
        "cache.json": {"games": {"Game": {"Card": ["1"]}}, "total_cards": 1},
    }
    save_attempts = 0
    audit = Mock()

    def save_json(path, data):
        nonlocal save_attempts
        save_attempts += 1
        if path == "orders.json" and save_attempts == 1:
            raise OSError("synthetic ledger write failure")
        files[path] = deepcopy(data)

    def consume(reserved):
        updated = consume_reserved_assets(files["cache.json"], reserved)
        if updated is None:
            return False
        files["cache.json"] = updated
        return True

    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: deepcopy(files["orders.json"]),
        save_json=save_json,
        log_funpay_audit=audit,
        consume_reservation_from_cache=consume,
        extract_order_number=lambda _text: "ABC123",
        FP_ORDERS_FILE="orders.json",
    )

    with pytest.raises(OSError, match="synthetic ledger write failure"):
        namespace["register_funpay_completion"](
            "node-1", "Покупатель подтвердил выполнение заказа #ABC123.",
        )

    assert files["orders.json"]["orders"][key]["status"] == "offer_sent"
    assert files["orders.json"]["orders"][key]["reservation"] == reservation
    assert files["cache.json"]["games"]["Game"]["Card"] == []
    audit.assert_not_called()

    outcome, result = namespace["register_funpay_completion"](
        "node-1", "Повторное подтверждение выполнения заказа #ABC123.",
    )

    assert outcome == "completed"
    assert result["reservation"] is None
    assert result["consumed_asset_ids"] == ["1"]
    assert files["cache.json"]["games"]["Game"]["Card"] == []
    assert files["orders.json"]["terminal_order_keys"][key] == "completed"
    assert save_attempts == 2
    audit.assert_called_once()


def test_funpay_completion_keeps_reservation_without_independent_recipient_id():
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    record = {
        "key": "fp-order-ABC123",
        "node_id": "node-1",
        "status": "offer_sent",
        "steam_trade_offer_id": "offer-1",
        "steam_trade_partner_id": "123",
        "recipient_authorization": {
            "source": "buyer_trade_url",
            "partner_id": "123",
            "authorized_by_auto_delivery": True,
        },
        "steam_recipient_verification": {
            "source": "buyer_directed",
            "partner_id": "123",
            "verified_at": 1,
        },
        "reservation": {"asset_ids": ["1"]},
    }
    ledger = {"orders": {record["key"]: record}, "refunds": {}, "terminal_order_keys": {}}
    consume = Mock(return_value=True)
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: ledger,
        save_json=Mock(),
        log_funpay_audit=Mock(),
        consume_reservation_from_cache=consume,
        extract_order_number=lambda _text: "ABC123",
        FP_ORDERS_FILE="orders.json",
    )

    outcome, result = namespace["register_funpay_completion"](
        "node-1", "Покупатель подтвердил выполнение заказа #ABC123.",
    )

    assert outcome == "manual_review"
    assert result["status"] == "completion_review"
    assert result["manual_review_reason"] == "recipient_unverified"
    assert result["reservation"] == {"asset_ids": ["1"]}
    consume.assert_not_called()


def test_funpay_completion_rejects_buyer_directed_evidence_for_different_partner():
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    reservation = {"asset_ids": ["1"]}
    record = {
        "key": "fp-order-ABC123",
        "node_id": "node-1",
        "status": "offer_sent",
        "steam_trade_offer_id": "offer-1",
        "steam_trade_partner_id": "999",
        "recipient_authorization": {
            "source": "buyer_trade_url",
            "partner_id": "123",
            "authorized_by_auto_delivery": True,
        },
        "steam_recipient_verification": {
            "source": "buyer_directed",
            "partner_id": "123",
            "verified_at": 1,
        },
        "reservation": reservation,
    }
    ledger = {"orders": {record["key"]: record}, "refunds": {}, "terminal_order_keys": {}}
    save = Mock()
    consume = Mock(return_value=True)
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: ledger,
        save_json=save,
        log_funpay_audit=Mock(),
        consume_reservation_from_cache=consume,
        extract_order_number=lambda _text: "ABC123",
        FP_ORDERS_FILE="orders.json",
    )

    outcome, result = namespace["register_funpay_completion"](
        "node-1", "Покупатель подтвердил выполнение заказа #ABC123.",
    )

    assert outcome == "manual_review"
    assert result["status"] == "completion_review"
    assert result["manual_review_reason"] == "recipient_unverified"
    assert result["reservation"] == reservation
    consume.assert_not_called()
    save.assert_called_once_with("orders.json", ledger)


def test_funpay_completion_keeps_reservation_when_cache_consumption_fails():
    from copy import deepcopy
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    reservation = {"asset_ids": ["1"]}
    record = {
        "key": "fp-order-ABC123",
        "node_id": "node-1",
        "status": "offer_sent",
        "steam_trade_offer_id": "offer-1",
        "expected_steam_partner_id": "123",
        "steam_trade_partner_id": "123",
        "steam_recipient_verification": {
            "source": "pre_send",
            "expected_partner_id": "123",
            "trade_partner_id": "123",
        },
        "reservation": reservation,
    }
    ledger = {"orders": {record["key"]: record}, "refunds": {}, "terminal_order_keys": {}}
    saved = []
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: ledger,
        save_json=lambda path, data: saved.append((path, deepcopy(data))),
        log_funpay_audit=Mock(),
        consume_reservation_from_cache=lambda _reservation: False,
        extract_order_number=lambda _text: "ABC123",
        FP_ORDERS_FILE="orders.json",
    )

    outcome, result = namespace["register_funpay_completion"](
        "node-1", "Покупатель подтвердил выполнение заказа #ABC123.",
    )

    assert outcome == "manual_review"
    assert result["status"] == "completion_review"
    assert result["manual_review_reason"] == "cache_reconcile_failed"
    assert result["reservation"] == reservation
    assert not ledger["terminal_order_keys"]
    assert saved and saved[-1][0] == "orders.json"


def test_funpay_completion_from_different_chat_cannot_consume_reservation():
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    reservation = {"asset_ids": ["1"]}
    record = {
        "key": "fp-order-ABC123",
        "node_id": "paid-order-chat",
        "status": "offer_sent",
        "steam_trade_offer_id": "offer-1",
        "expected_steam_partner_id": "123",
        "steam_trade_partner_id": "123",
        "steam_recipient_verification": {
            "source": "pre_send",
            "expected_partner_id": "123",
            "trade_partner_id": "123",
        },
        "reservation": reservation,
    }
    ledger = {"orders": {record["key"]: record}, "refunds": {}, "terminal_order_keys": {}}
    save = Mock()
    consume = Mock(return_value=True)
    audit = Mock()
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: ledger,
        save_json=save,
        log_funpay_audit=audit,
        consume_reservation_from_cache=consume,
        extract_order_number=lambda _text: "ABC123",
        FP_ORDERS_FILE="orders.json",
    )

    outcome, result = namespace["register_funpay_completion"](
        "different-chat", "Покупатель подтвердил выполнение заказа #ABC123.",
    )

    assert outcome == "blocked"
    assert result is record
    assert record["status"] == "offer_sent"
    assert record["reservation"] is reservation
    assert "funpay_completed" not in record
    consume.assert_not_called()
    save.assert_not_called()
    assert audit.call_args.args[-1] == "chat_mismatch"


def test_funpay_refund_from_different_chat_cannot_restore_reserved_assets():
    from unittest.mock import Mock

    _, register_refund, namespace = load_reserve_and_refund_functions()
    reservation = {"asset_ids": ["1"]}
    record = {
        "key": "fp-order-ABC123",
        "node_id": "paid-order-chat",
        "status": "reserved",
        "reservation": reservation,
    }
    ledger = {"orders": {record["key"]: record}, "refunds": {}, "terminal_order_keys": {}}
    save = Mock()
    restore = Mock(return_value=True)
    audit = Mock()
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: ledger,
        save_json=save,
        log_funpay_audit=audit,
        restore_reservation_to_cache=restore,
        extract_order_number=lambda _text: "ABC123",
        FP_ORDERS_FILE="orders.json",
    )

    outcome, result = register_refund(
        "different-chat", "Возврат по заказу #ABC123.",
    )

    assert outcome == "blocked"
    assert result is record
    assert record["status"] == "reserved"
    assert record["reservation"] is reservation
    assert not ledger["refunds"]
    restore.assert_not_called()
    save.assert_not_called()
    assert audit.call_args.args[-1] == "chat_mismatch"


def test_refund_after_completion_review_keeps_reservation_without_offer_id():
    from copy import deepcopy
    from unittest.mock import Mock

    _, register_refund, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {
        "asset_ids": ["123"],
        "asset_locations": [{"game": "Game", "card": "Card", "asset_id": "123"}],
    }
    record = {
        "key": key,
        "node_id": "node-1",
        "status": "completion_review",
        "funpay_completed": True,
        "manual_review_reason": "recipient_unverified",
        "reservation": reservation,
    }
    persisted = {"orders": {key: record}, "refunds": {}, "terminal_order_keys": {}}
    restore = Mock(return_value=True)
    saved = []

    def save_ledger(path, data):
        persisted.clear()
        persisted.update(deepcopy(data))
        saved.append((path, deepcopy(data)))

    namespace.update(
        load_funpay_orders=lambda: deepcopy(persisted),
        save_json=save_ledger,
        restore_reservation_to_cache=restore,
        extract_order_number=lambda _text: "ABC123",
        log_funpay_audit=Mock(),
        FP_ORDERS_FILE="orders.json",
    )

    outcome, result = register_refund("node-1", "Возврат по заказу #ABC123.")

    assert outcome == "manual_review"
    assert result["status"] == "refund_review"
    assert result["reservation"] == reservation
    restore.assert_not_called()
    assert saved


def test_restart_then_replayed_payment_and_refund_keep_uncertain_reservation():
    import ast
    import time
    from copy import deepcopy
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    from funpay_orders import payment_key, register_payment as register_funpay_payment

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    recovery = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "recover_interrupted_funpay_deliveries"
    )
    key = "fp-order-ABC123"
    reservation = {
        "asset_ids": ["1"],
        "asset_locations": [{"asset_id": "1", "game": "Game", "card": "Card"}],
    }
    record = {
        "key": key,
        "funpay_order_number": "ABC123",
        "node_id": "node-1",
        "buyer": "buyer",
        "status": "sending",
        "expected_steam_partner_id": "123",
        "reservation": reservation,
    }
    persisted = {"orders": {key: record}, "refunds": {}, "terminal_order_keys": {}}
    writes = []

    def save_ledger(path, data):
        assert path == "orders.json"
        persisted.clear()
        persisted.update(deepcopy(data))
        writes.append(path)

    recovery_namespace = {
        "load_funpay_orders": lambda: deepcopy(persisted),
        "load_json": lambda _path, default: default,
        "load_json_for_update": lambda _path, default: default,
        "save_json": save_ledger,
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
        "delivery_lock": __import__("contextlib").nullcontext(),
        "time": time,
        "FP_ORDERS_FILE": "orders.json",
        "DB_FILE": "db.json",
        "bot": SimpleNamespace(send_message=Mock()),
        "log_funpay_audit": Mock(),
    }
    exec(
        compile(ast.Module(body=[recovery], type_ignores=[]), str(bot_path), "exec"),
        recovery_namespace,
    )
    recovery_namespace["recover_interrupted_funpay_deliveries"]()

    uncertain = persisted["orders"][key]
    assert uncertain["status"] == "delivery_uncertain"
    assert uncertain["reservation"] == reservation
    assert uncertain["expected_steam_partner_id"] == "123"
    recovered_cache = {
        "total_cards": 2,
        "games": {"Game": {"Card": ["1", "2"]}},
    }
    filtered_cache = filter_reserved_assets(recovered_cache, persisted["orders"], {})
    assert filtered_cache["games"]["Game"]["Card"] == ["2"]
    assert filtered_cache["total_cards"] == 1

    paid_text = "Оплата получена по заказу #ABC123."
    assert payment_key("node-1", paid_text) == key
    repeated, created = register_funpay_payment(
        persisted["orders"], node_id="node-1", buyer="buyer", text=paid_text,
        sets_per_item=1, quantity=1,
    )
    assert not created
    assert repeated["status"] == "delivery_uncertain"
    assert repeated["reservation"] == reservation

    _, register_funpay_refund, refund_namespace = load_reserve_and_refund_functions()
    restore = Mock()
    refund_saves = []
    refund_namespace.update(
        load_funpay_orders=lambda: deepcopy(persisted),
        save_json=lambda path, data: (refund_saves.append(path), save_ledger(path, data)),
        restore_reservation_to_cache=restore,
        extract_order_number=lambda _text: "ABC123",
        log_funpay_audit=Mock(),
        FP_ORDERS_FILE="orders.json",
    )

    outcome, refunded = register_funpay_refund("node-1", "Возврат по заказу #ABC123.")
    assert outcome == "manual_review"
    assert refunded["status"] == "refund_review"
    assert refunded["reservation"] == reservation
    assert refunded["expected_steam_partner_id"] == "123"
    restore.assert_not_called()

    replay, _ = register_funpay_refund("node-1", "Повтор возврата по заказу #ABC123.")
    assert replay == "duplicate"
    assert persisted["orders"][key]["status"] == "refund_review"
    assert persisted["orders"][key]["reservation"] == reservation
    assert refund_saves == ["orders.json"]


def test_interrupted_funpay_recovery_write_failure_keeps_retry_quarantined():
    import ast
    from copy import deepcopy
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    recovery = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "recover_interrupted_funpay_deliveries"
    )
    key = "fp-order-RECOVERY"
    reservation = {"asset_ids": ["7"]}
    persisted = {
        "orders": {key: {
            "status": "sending",
            "reservation": reservation,
            "expected_steam_partner_id": "76561198000000000",
        }},
        "refunds": {},
    }
    audit = Mock()
    send_message = Mock()
    namespace = {
        "load_funpay_orders": lambda: deepcopy(persisted),
        "load_json": lambda _path, _default: {"admin_id": 1, "vouchers": {}},
        "load_json_for_update": lambda _path, _default: {"admin_id": 1, "vouchers": {}},
        "save_json": Mock(side_effect=OSError("simulated ledger write failure")),
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
        "delivery_lock": __import__("contextlib").nullcontext(),
        "time": SimpleNamespace(time=lambda: 123),
        "FP_ORDERS_FILE": "orders.json",
        "DB_FILE": "db.json",
        "bot": SimpleNamespace(send_message=send_message),
        "log_funpay_audit": audit,
        "logging": SimpleNamespace(error=Mock()),
    }
    exec(
        compile(ast.Module(body=[recovery], type_ignores=[]), str(bot_path), "exec"),
        namespace,
    )

    namespace["recover_interrupted_funpay_deliveries"]()

    # The durable ledger remains sending (which is still non-retryable); the
    # unpersisted in-memory quarantine must never be presented as confirmed.
    assert persisted["orders"][key]["status"] == "sending"
    assert persisted["orders"][key]["reservation"] == reservation
    assert persisted["orders"][key]["expected_steam_partner_id"] == "76561198000000000"
    still_reserved = filter_reserved_assets(
        {"total_cards": 2, "games": {"Game": {"Card": ["7", "8"]}}},
        persisted["orders"],
        {},
    )
    assert still_reserved["games"]["Game"]["Card"] == ["8"]
    audit.assert_not_called()
    assert "Сохранение recovery не подтверждено" in send_message.call_args.args[1]
    assert "Автоматический повтор заблокирован" in send_message.call_args.args[1]


def test_replayed_payment_reuses_order_and_reserves_once():
    from copy import deepcopy

    _, _, namespace = load_reserve_and_refund_functions()
    persisted = {"orders": {}, "refunds": {}}
    reserve_calls = []
    pick_calls = []
    cache_writes = []
    writes = []
    original_reserve = namespace["reserve_funpay_order"]

    def fake_register_payment(orders, **kwargs):
        if "fp-order-ABC123" not in orders:
            orders["fp-order-ABC123"] = {
                "key": "fp-order-ABC123",
                "funpay_order_number": "ABC123",
                "status": "awaiting_input",
                "sets_total": 1,
            }
            return orders["fp-order-ABC123"], True
        return orders["fp-order-ABC123"], False

    def fake_pick_cards_for_sets(_sets_total):
        pick_calls.append(True)
        return (
            ["asset-1"],
            ({"cached": True}, [{"game": "Game A"}], {"asset-1": "cache"}),
            None,
        )

    def fake_reserve(order, data):
        reserve_calls.append(order["key"])
        return original_reserve(order, data)

    def save_json(path, data):
        nonlocal persisted
        writes.append(path)
        if path == "orders.json":
            persisted = deepcopy(data)
        else:
            assert path == "cache.json"
            cache_writes.append(deepcopy(data))

    namespace.update(
        {
            "load_funpay_orders": lambda: deepcopy(persisted),
            "save_json": save_json,
            "register_payment": fake_register_payment,
            "payment_key": lambda _node_id, _text: "fp-order-ABC123",
            "extract_order_number": lambda _text: "ABC123",
            "reserve_funpay_order": fake_reserve,
            "pick_cards_for_sets": fake_pick_cards_for_sets,
            "log_funpay_audit": lambda *args, **kwargs: None,
            "FP_ORDERS_FILE": "orders.json",
            "CACHE_FILE": "cache.json",
        }
    )

    first, first_created = namespace["register_funpay_payment"](
        "node-1", "buyer", "Оплата заказа #ABC123.", 1, 1
    )
    second, second_created = namespace["register_funpay_payment"](
        "node-1", "buyer", "Оплата заказа #ABC123.", 1, 1
    )

    assert first_created is True
    assert second_created is False
    assert first["status"] == second["status"] == "reserved"
    assert second["reservation"]["asset_ids"] == ["asset-1"]
    assert reserve_calls == ["fp-order-ABC123"]
    assert len(pick_calls) == 1
    assert len(cache_writes) == 1
    assert writes.index("orders.json") < writes.index("cache.json")
    assert persisted["orders"] == {"fp-order-ABC123": second}


def test_concurrent_funpay_payment_events_create_one_reservation():
    from copy import deepcopy
    from threading import Barrier, Lock, Thread
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    persisted = {"orders": {}, "refunds": {}, "terminal_order_keys": {}}
    ledger_lock = Lock()
    start = Barrier(3)
    reservation = {"asset_ids": ["synthetic-asset"]}
    reserve = Mock()
    results = []
    errors = []

    def reserve_once(record, _ledger):
        reserve()
        record["status"] = "reserved"
        record["reservation"] = deepcopy(reservation)
        return True, "reserved"

    namespace.update({
        "funpay_orders_lock": ledger_lock,
        "load_funpay_orders": lambda: deepcopy(persisted),
        "save_json": lambda _path, data: (persisted.clear(), persisted.update(deepcopy(data))),
        "register_payment": register_payment,
        "payment_key": __import__("funpay_orders").payment_key,
        "extract_order_number": __import__("funpay_orders").extract_order_number,
        "reserve_funpay_order": reserve_once,
        "log_funpay_audit": Mock(),
        "FP_ORDERS_FILE": "orders.json",
    })

    def handle_payment():
        try:
            start.wait(timeout=3)
            results.append(namespace["register_funpay_payment"](
                "node-1", "buyer", "Оплата заказа #ABC123.", 1, 1
            ))
        except Exception as exc:
            errors.append(exc)

    threads = [Thread(target=handle_payment) for _ in range(2)]
    for thread in threads:
        thread.start()
    start.wait(timeout=3)
    for thread in threads:
        thread.join(timeout=3)

    assert all(not thread.is_alive() for thread in threads)
    assert errors == []
    assert len(results) == 2
    assert sorted(created for _record, created in results) == [False, True]
    assert reserve.call_count == 1
    assert len(persisted["orders"]) == 1
    saved = next(iter(persisted["orders"].values()))
    assert saved["status"] == "reserved"
    assert saved["reservation"] == reservation


@pytest.mark.parametrize("failed_stage", ("reservation_ledger", "cache"))
def test_payment_replay_recovers_reservation_write_failure_without_reusing_asset(failed_stage):
    from copy import deepcopy

    from funpay_orders import filter_reserved_assets, payment_key

    reserve, _, namespace = load_reserve_and_refund_functions()
    persisted_orders = {"orders": {}, "refunds": {}}
    original_cache = {"games": {"Game": {"Card": ["1"]}}, "total_cards": 1}
    persisted_cache = deepcopy(original_cache)
    save_counts = {"orders.json": 0, "cache.json": 0}
    failed_once = False
    pick_calls = []
    audit = []
    text = "Заказ #ABC123 оплачен: 1 сет Steam."
    order_key = payment_key("node-1", text)

    def save_json(path, data):
        nonlocal failed_once, persisted_orders, persisted_cache
        save_counts[path] += 1
        should_fail = (
            failed_stage == "reservation_ledger"
            and path == "orders.json"
            and save_counts[path] == 2
        ) or (failed_stage == "cache" and path == "cache.json")
        if should_fail and not failed_once:
            failed_once = True
            raise OSError(f"synthetic {failed_stage} write failure")
        if path == "orders.json":
            persisted_orders = deepcopy(data)
        elif path == "cache.json":
            persisted_cache = deepcopy(data)

    namespace.update({
        "load_funpay_orders": lambda: deepcopy(persisted_orders),
        "save_json": save_json,
        "register_payment": register_payment,
        "payment_key": payment_key,
        "extract_order_number": __import__("funpay_orders").extract_order_number,
        "reserve_funpay_order": reserve,
        "pick_cards_for_sets": lambda _sets: (
            pick_calls.append(True) or ["1"],
            (deepcopy(original_cache | {"games": {"Game": {"Card": []}}, "total_cards": 0}), ["Game"],
             [{"game": "Game", "card": "Card", "asset_id": "1"}]),
            None,
        ),
        "log_funpay_audit": lambda *args, **_kwargs: audit.append(args),
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
        "delivery_lock": __import__("contextlib").nullcontext(),
        "FP_ORDERS_FILE": "orders.json",
        "CACHE_FILE": "cache.json",
    })

    with pytest.raises(OSError, match=f"synthetic {failed_stage} write failure"):
        namespace["register_funpay_payment"]("node-1", "buyer", text, 1, 1)

    if failed_stage == "reservation_ledger":
        assert persisted_orders["orders"][order_key]["status"] == "awaiting_input"
        assert persisted_cache == original_cache
    else:
        saved_order = persisted_orders["orders"][order_key]
        assert saved_order["status"] == "reserved"
        assert saved_order["reservation"]["asset_ids"] == ["1"]
        assert persisted_cache == original_cache

    replayed, created = namespace["register_funpay_payment"]("node-1", "buyer", text, 1, 1)

    assert created is False
    assert replayed["status"] == "reserved"
    assert replayed["reservation"]["asset_ids"] == ["1"]
    available = filter_reserved_assets(persisted_cache, persisted_orders["orders"], {})
    assert available["games"]["Game"]["Card"] == []
    assert available["total_cards"] == 0
    assert len(pick_calls) == (2 if failed_stage == "reservation_ledger" else 1)
    assert persisted_cache["games"]["Game"]["Card"] == ([] if failed_stage == "reservation_ledger" else ["1"])


def test_payment_audit_is_emitted_only_after_ledger_save():
    from unittest.mock import Mock

    import pytest

    _, _, namespace = load_reserve_and_refund_functions()
    record = {"key": "fp-order-ABC123", "status": "awaiting_input"}
    audit = Mock()
    namespace.update({
        "load_funpay_orders": lambda: {"orders": {}, "refunds": {}},
        "extract_order_number": lambda _text: "ABC123",
        "payment_key": lambda _node_id, _text: "fp-order-ABC123",
        "register_payment": lambda orders, **_kwargs: (record, True),
        "save_json": Mock(side_effect=OSError("synthetic ledger failure")),
        "log_funpay_audit": audit,
        "FP_ORDERS_FILE": "orders.json",
    })

    with pytest.raises(OSError, match="synthetic ledger failure"):
        namespace["register_funpay_payment"](
            "node-1", "buyer", "Оплата заказа #ABC123.", 1, 1
        )

    audit.assert_not_called()


def test_refund_save_failure_keeps_persistent_reservation():
    from copy import deepcopy
    from unittest.mock import Mock

    _, register_funpay_refund, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {
        "asset_ids": ["123"],
        "asset_locations": [{"game": "Game A", "card": "Card A", "asset_id": "123"}],
    }
    persistent = {
        "orders": {key: {"node_id": "node-1", "status": "reserved", "reservation": reservation}},
        "refunds": {},
    }
    cache = {"games": {"Game A": {"Card A": []}}, "total_cards": 0}
    restored_cache = restore_reserved_assets(cache, reservation)
    assert restored_cache is not None
    restore = Mock(return_value=True)
    saves = []

    def save_json(path, data):
        saves.append((path, deepcopy(data)))
        if path == "orders.json":
            raise OSError("ledger disk full")

    namespace.update(
        {
            "load_funpay_orders": lambda: deepcopy(persistent),
            "save_json": save_json,
            "restore_reservation_to_cache": restore,
            "extract_order_number": lambda _text: "ABC123",
            "FP_ORDERS_FILE": "orders.json",
        }
    )

    try:
        register_funpay_refund("node-1", "Возврат по заказу #ABC123.")
    except OSError as error:
        assert str(error) == "ledger disk full"
    else:
        raise AssertionError("ledger save failure must be surfaced")

    assert persistent["orders"][key]["status"] == "reserved"
    assert persistent["orders"][key]["reservation"] == reservation
    assert persistent["refunds"] == {}
    restore.assert_called_once_with(reservation)
    assert saves and saves[-1][0] == "orders.json"



@pytest.mark.parametrize("outcome, offer_id", [("sent", "12345"), ("unknown", None)])
def test_funpay_late_steam_result_preserves_refund_review(outcome, offer_id):
    from copy import deepcopy
    from threading import Lock
    from unittest.mock import Mock

    _, register_refund, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["123"], "asset_locations": [{"asset_id": "123"}]}
    ledger = {"orders": {key: {
        "key": key, "node_id": "node-1", "status": "reserved", "reservation": reservation,
        "expected_steam_partner_id": "123",
    }}}
    files = {"orders.json": deepcopy(ledger), "cache.json": {"total_cards": 0}}
    cache_before = deepcopy(files["cache.json"])
    lock = Lock()
    restore = Mock()
    audit = Mock()
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test-token"

    def save_json(path, data):
        assert lock.locked()
        files[path] = deepcopy(data)

    def send_trade_offer(*_args, **_kwargs):
        assert not lock.locked()
        assert files["orders.json"]["orders"][key]["status"] == "sending"
        result, _ = register_refund("node-1", "Возврат по заказу #ABC123.")
        assert result == "manual_review"
        assert files["orders.json"]["orders"][key]["status"] == "refund_review"
        return outcome, "Steam response details", offer_id

    namespace.update(
        funpay_orders_lock=lock,
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(files["orders.json"]),
        save_json=save_json,
        restore_reservation_to_cache=restore,
        log_funpay_audit=audit,
        extract_order_number=lambda _text: "ABC123",
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send_trade_offer,
    )

    record, result, _ = namespace["record_funpay_buyer_input"](
        "node-1", url, "chat_trade_url", selected_order_key=key,
    )

    assert result == "refunded"
    assert record == files["orders.json"]["orders"][key]
    assert record["status"] == "refund_review"
    assert record["funpay_refunded"] is True
    assert record["reservation"] == reservation
    assert record.get("steam_trade_offer_id") == offer_id
    if offer_id:
        assert record["steam_offer_confirmed"] is True
        assert "trade_offer_created_at" in record
        assert record["steam_recipient_verification"] == {
            "source": "pre_send",
            "expected_partner_id": "123",
            "trade_partner_id": "123",
            "verified_at": record["steam_recipient_verification"]["verified_at"],
        }
    assert "last_delivery_message" not in record
    assert files["cache.json"] == cache_before
    restore.assert_not_called()
    audit.assert_any_call(
        key, "refund", "sending", "register_refund", "manual_review", "unsafe_refund_state",
    )
    if offer_id:
        audit.assert_any_call(
            key, "delivery", "reserved", "send_trade_offer",
            "refund_review_late_offer", "refund_race", source="funpay_steam",
        )
    else:
        assert audit.call_count == 1


@pytest.mark.parametrize("risk_allows", (True, False))
def test_refund_during_risk_check_prevents_steam_post_and_preserves_refund(risk_allows):
    from copy import deepcopy
    from types import SimpleNamespace
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["asset-1"]}
    files = {"orders.json": {"orders": {key: {
        "key": key, "node_id": "node-1", "status": "reserved",
        "expected_steam_partner_id": "123", "reservation": reservation,
    }}, "refunds": {}}}
    send = Mock(return_value=("sent", "ok", "123456789"))

    def assess_risk(*_args, **_kwargs):
        current = files["orders.json"]["orders"][key]
        assert current["status"] == "sending"
        current["status"] = "refund_review"
        current["funpay_refunded"] = True
        return SimpleNamespace(решение=SimpleNamespace(
            value="разрешить" if risk_allows else "запретить",
        )), None

    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: files["orders.json"],
        save_json=lambda path, data: files.__setitem__(path, deepcopy(data)),
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
        оценить_реальную_выдачу=assess_risk,
    )

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert result == "refunded"
    assert record["status"] == "refund_review"
    assert record["funpay_refunded"] is True
    assert record["reservation"] == reservation
    send.assert_not_called()


@pytest.mark.parametrize("raised_error", (TypeError, RuntimeError, requests.Timeout))
def test_steam_call_exception_is_not_retried_without_authorization(raised_error):
    from copy import deepcopy
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["asset-1"]}
    files = {"orders.json": {"orders": {key: {
        "key": key,
        "node_id": "node-1",
        "status": "reserved",
        "expected_steam_partner_id": "123",
        "reservation": reservation,
    }}, "refunds": {}}}
    send = Mock(side_effect=raised_error("synthetic call failure"))

    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: files["orders.json"],
        save_json=lambda path, data: files.__setitem__(path, deepcopy(data)),
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert result == "delivery_uncertain"
    assert record["status"] == "delivery_uncertain"
    assert record["reservation"] == reservation
    assert record["expected_steam_partner_id"] == "123"
    send.assert_called_once()
    assert send.call_args.kwargs["authorization"]["expected_partner_id"] == "123"

    replay, replay_result, _detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )
    assert replay_result == "uncertain"
    assert replay["status"] == "delivery_uncertain"
    assert replay["reservation"] == reservation
    send.assert_called_once()


def test_unknown_steam_result_is_durable_and_replay_keeps_reservation_without_retry():
    from copy import deepcopy
    from contextlib import nullcontext
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-unknown-result"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {key: {
        "key": key,
        "node_id": "node-1",
        "status": "reserved",
        "expected_steam_partner_id": "123",
        "reservation": reservation,
    }}, "refunds": {}}
    send = Mock(return_value=("unknown", "Steam result unclear", None))

    def save_json(path, data):
        assert path == "orders.json"
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )
    trade_url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH"

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1", trade_url, "chat_trade_url", selected_order_key=key,
    )

    assert result == "delivery_uncertain"
    assert persistent["orders"][key]["status"] == "delivery_uncertain"
    assert record["reservation"] == reservation
    assert record["expected_steam_partner_id"] == "123"

    replay, replay_result, _detail = namespace["record_funpay_buyer_input"](
        "node-1", trade_url, "chat_trade_url", selected_order_key=key,
    )

    assert replay_result == "uncertain"
    assert replay["status"] == "delivery_uncertain"
    assert replay["reservation"] == reservation
    send.assert_called_once()


@pytest.mark.parametrize("response_kind", ("http_503", "malformed_json"))
def test_steam_5xx_and_malformed_response_flow_to_durable_quarantine(response_kind, monkeypatch):
    from copy import deepcopy
    from contextlib import nullcontext
    from unittest.mock import Mock

    send_trade_offer, send_namespace = load_send_trade_offer_function()
    post = Mock()

    class Response:
        status_code = 503 if response_kind == "http_503" else 200

        def json(self):
            raise ValueError("synthetic malformed response")

    post.return_value = Response()
    monkeypatch.setattr(send_namespace["requests"], "post", post)
    _, _, namespace = load_reserve_and_refund_functions()
    key = f"fp-order-{response_kind}"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    persistent = {"orders": {key: {
        "key": key,
        "node_id": "node-1",
        "status": "reserved",
        "expected_steam_partner_id": "123",
        "reservation": reservation,
    }}, "refunds": {}}
    send = Mock(wraps=send_trade_offer)

    def save_json(path, data):
        assert path == "orders.json"
        persistent.clear()
        persistent.update(deepcopy(data))

    namespace.update(
        funpay_orders_lock=nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(persistent),
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )
    trade_url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH"

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1", trade_url, "chat_trade_url", selected_order_key=key,
    )

    assert result == "delivery_uncertain"
    assert persistent["orders"][key]["status"] == "delivery_uncertain"
    assert record["reservation"] == reservation
    assert record["steam_trade_partner_id"] == "123"
    send.assert_called_once()
    post.assert_called_once()

    replay, replay_result, _detail = namespace["record_funpay_buyer_input"](
        "node-1", trade_url, "chat_trade_url", selected_order_key=key,
    )

    assert replay_result == "uncertain"
    assert replay["reservation"] == reservation
    send.assert_called_once()
    post.assert_called_once()


def test_funpay_delivery_off_policy_blocks_before_ledger_mutation_or_steam_call():
    from copy import deepcopy
    from contextlib import nullcontext
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-delivery-disabled"
    reservation = {"asset_ids": ["12345"], "asset_locations": []}
    ledger = {"orders": {key: {
        "key": key,
        "node_id": "node-1",
        "status": "reserved",
        "expected_steam_partner_id": "123",
        "reservation": reservation,
    }}, "refunds": {}}
    before = deepcopy(ledger)
    load = Mock(return_value=ledger)
    save = Mock()
    send = Mock()
    namespace.update(
        funpay_orders_lock=nullcontext(),
        load_funpay_orders=load,
        save_json=save,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {
            "allow_chat_trade_url": True,
            "auto_delivery": False,
        },
        send_trade_offer=send,
        FP_ORDERS_FILE="orders.json",
    )

    record, result, _detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert record is None
    assert result == "disabled"
    assert ledger == before
    load.assert_not_called()
    save.assert_not_called()
    send.assert_not_called()


def test_auto_delivery_blocks_trade_url_without_independent_expected_recipient():
    from copy import deepcopy
    from types import SimpleNamespace
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["asset-1"]}
    files = {"orders.json": {"orders": {key: {
        "key": key, "node_id": "node-1", "status": "reserved", "reservation": reservation,
    }}, "refunds": {}}}
    send = Mock(return_value=("sent", "Steam offer created", "offer-1"))
    risk_calls = []

    def assess_risk(*args, **kwargs):
        risk_calls.append(kwargs)
        return SimpleNamespace(решение=SimpleNamespace(value="разрешить")), None

    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(files["orders.json"]),
        save_json=lambda path, data: files.__setitem__(path, deepcopy(data)),
        log_funpay_audit=Mock(),
        extract_order_number=lambda _text: "ABC123",
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
        оценить_реальную_выдачу=assess_risk,
    )
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123456&token=ABCDEFGH"

    first, result, detail = namespace["record_funpay_buyer_input"](
        "node-1", url, "chat_trade_url", selected_order_key=key,
    )

    assert result == "recipient_unverified"
    assert first["status"] == "reserved"
    assert "recipient_authorization" not in first
    assert first["reservation"] == reservation
    send.assert_not_called()
    assert risk_calls == []

    second, result, detail = namespace["record_funpay_buyer_input"](
        "node-1", url, "chat_trade_url", selected_order_key=key,
    )

    assert result == "recipient_unverified"
    assert second["status"] == "reserved"
    assert second["reservation"] == reservation
    send.assert_not_called()


def test_auto_delivery_keeps_independent_recipient_mismatch_in_review():
    from copy import deepcopy
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["asset-1"]}
    order = {
        "key": key,
        "node_id": "node-1",
        "status": "reserved",
        "expected_steam_partner_id": "999",
        "reservation": reservation,
    }
    ledger = {"orders": {key: order}, "refunds": {}}
    save = Mock()
    send = Mock()
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(ledger),
        save_json=save,
        log_funpay_audit=Mock(),
        extract_order_number=lambda _text: "ABC123",
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )

    record, result, detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert result == "wrong_recipient"
    assert record["status"] == "review"
    assert record["manual_review_reason"] == "wrong_recipient"
    assert record["reservation"] == reservation
    assert "not independently" not in detail.lower()
    send.assert_not_called()


def test_recipient_unverified_operator_message_does_not_request_new_trade_url():
    import ast
    import re
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock
    from log_redaction import redact_text

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    handler = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_report_funpay_input_result"
    )
    telegram_bot = SimpleNamespace(send_message=Mock())
    namespace = {"bot": telegram_bot, "re": re, "redact_text": redact_text}
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(bot_path), "exec"), namespace)

    namespace["_report_funpay_input_result"](
        10, "node-1", {"key": "order-1"}, "recipient_unverified", "details", "chat_trade_url",
    )

    message = telegram_bot.send_message.call_args.args[1]
    assert "нет независимо подтверждённого ID получателя" in message
    assert "Резерв сохранён" in message
    assert "Новая trade-ссылка не поможет" in message


def test_funpay_input_notifications_redact_trade_urls_and_bound_untrusted_fields():
    import ast
    import re
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock
    from log_redaction import redact_text, register_secret

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    handler = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_report_funpay_input_result"
    )
    telegram_bot = SimpleNamespace(send_message=Mock())
    namespace = {"bot": telegram_bot, "re": re, "redact_text": redact_text}
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(bot_path), "exec"), namespace)

    upstream_secret = "synthetic-upstream-token-for-notification"
    register_secret("test_funpay_input_notification", upstream_secret)
    trade_url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=secret"
    namespace["_report_funpay_input_result"](
        10,
        "node-1",
        {"key": "order-1"},
        "retry_required",
        f"upstream rejected {upstream_secret} {trade_url}",
        "chat_trade_url",
    )

    message = telegram_bot.send_message.call_args.args[1]
    register_secret("test_funpay_input_notification", "")
    assert trade_url not in message
    assert "[трейд-ссылка скрыта]" in message
    assert "secret" not in message
    assert upstream_secret not in message

    namespace["_report_funpay_input_result"](
        10, "node-1", {"key": "order-1", "steam_trade_offer_id": "987654", "sets_total": 1},
        "offer_sent", "Аудит: ledger сохранён, но событие не записано (OSError).", "chat_trade_url",
    )
    assert "Аудит: ledger сохранён" in telegram_bot.send_message.call_args.args[1]

    namespace["_report_funpay_input_result"](
        10, "node-1", {"key": "order-1"}, "delivery_uncertain",
        "Steam returned offer #987654, but ledger persistence failed.", "chat_trade_url",
    )
    assert "offer #987654" in telegram_bot.send_message.call_args.args[1]

    namespace["_report_funpay_input_result"](
        10, "node-1", {"key": "order-1"}, "uncertain", "x" * 5000, "chat_trade_url",
    )
    assert len(telegram_bot.send_message.call_args.args[1]) == 3500

    namespace["_report_funpay_input_result"](
        10,
        "node-1",
        {"key": "fp-order-ABC12345"},
        "review",
        "Количество заказа превышает предел автоматической выдачи.",
        "chat_trade_url",
    )
    assert "требует ручной проверки" in telegram_bot.send_message.call_args.args[1]
    assert "Автоматическая выдача заблокирована" in telegram_bot.send_message.call_args.args[1]


def test_funpay_sender_name_for_admin_notification_is_control_free_and_bounded():
    import ast
    from pathlib import Path
    from funpay_orders import compact_funpay_text

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    helper = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_safe_funpay_sender_name"
    )
    namespace = {"compact_funpay_text": compact_funpay_text}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(bot_path), "exec"), namespace)

    result = namespace["_safe_funpay_sender_name"]("buyer\x00" + "x" * 500)
    assert "\x00" not in result
    assert len(result) <= 120


def test_funpay_buyer_notification_redacts_registered_secret_and_trade_url():
    import ast
    import re
    from pathlib import Path
    from funpay_orders import compact_funpay_text
    from log_redaction import redact_text, register_secret

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    helper = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_safe_funpay_buyer_text"
    )
    namespace = {"re": re, "compact_funpay_text": compact_funpay_text, "redact_text": redact_text}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(bot_path), "exec"), namespace)

    secret = "synthetic-funpay-key-for-notification"
    register_secret("test_funpay_buyer_notification", secret)
    trade_url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic-trade-token"
    try:
        result = namespace["_safe_funpay_buyer_text"](f"please check {secret} and {trade_url}")
    finally:
        register_secret("test_funpay_buyer_notification", "")

    assert secret not in result
    assert "synthetic-trade-token" not in result
    assert "[трейд-ссылка скрыта]" in result
    assert len(namespace["_safe_funpay_buyer_text"]("x" * 2000)) <= 900


def test_funpay_exception_log_omits_sensitive_exception_text():
    import ast
    from pathlib import Path
    from unittest.mock import Mock

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    helper = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_log_funpay_exception"
    )
    logger = Mock()
    namespace = {"logging": logger}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(bot_path), "exec"), namespace)

    class SensitiveRequestError(Exception):
        pass

    error = SensitiveRequestError("https://example.invalid/?golden_key=synthetic-secret")
    namespace["_log_funpay_exception"]("request failed", error)

    assert logger.error.call_args.args == ("%s (%s)", "request failed", "SensitiveRequestError")
    assert "synthetic-secret" not in str(logger.mock_calls)


@pytest.mark.parametrize(
    "status, expected_result, review_reason",
    [
        ("sending", "in_progress", None),
        ("delivery_uncertain", "uncertain", None),
        ("review", "recipient_unverified", "recipient_unverified"),
        ("retry_required", "recipient_unverified", "recipient_unverified"),
        ("retry_required", "recipient_unverified", "wrong_recipient"),
        ("offer_sent", "duplicate", None),
        ("offer_pending_confirmation", "duplicate", None),
        ("completed", "duplicate", None),
    ],
)
def test_replayed_trade_url_never_sends_second_offer(status, expected_result, review_reason):
    from copy import deepcopy
    from types import SimpleNamespace

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    record = {
        "key": key,
        "node_id": "node-1",
        "status": status,
            "reservation": {"asset_ids": ["1"]},
        "steam_trade_offer_id": "offer-1" if status in {"offer_sent", "offer_pending_confirmation", "completed"} else None,
    }
    if review_reason:
        record["manual_review_reason"] = review_reason
    ledger = {"orders": {key: record}, "refunds": {}}
    saved = []
    send = []
    audits = []

    namespace.update(
        {
            "funpay_orders_lock": __import__("contextlib").nullcontext(),
            "load_funpay_orders": lambda: deepcopy(ledger),
            "save_json": lambda path, data: saved.append((path, deepcopy(data))),
            "extract_steam_trade_url": extract_steam_trade_url,
            "get_funpay_delivery_policy": lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
            "send_trade_offer": lambda *args, **kwargs: send.append((args, kwargs)),
            "log_funpay_audit": lambda *args, **kwargs: audits.append((args, kwargs)),
            "оценить_реальную_выдачу": lambda *args, **kwargs: SimpleNamespace(
                решение=SimpleNamespace(value="разрешить")
            ),
        }
    )

    result_record, result, _ = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123456&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert result_record == record
    assert result == expected_result
    assert send == []
    assert saved == []
    if status in {"sending", "delivery_uncertain"}:
        assert audits


def test_payment_terms_mismatch_blocks_buyer_input_and_preserves_reservation():
    from copy import deepcopy
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    record = {
        "key": key,
        "node_id": "node-1",
        "status": "review",
        "manual_review_reason": "payment_terms_mismatch",
        "payment_terms_mismatch": True,
        "sets_total": 10,
        "reservation": {"asset_ids": ["12345"]},
        "notes": [],
    }
    ledger = {"orders": {key: record}, "refunds": {}}
    send = Mock()
    save = Mock()
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: deepcopy(ledger),
        save_json=save,
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )

    returned, outcome, message = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert outcome == "review"
    assert "ручной сверки" in message
    assert returned["reservation"] == record["reservation"]
    send.assert_not_called()
    save.assert_not_called()


def test_unsupported_quantity_blocks_buyer_trade_url_before_reservation_or_steam():
    from copy import deepcopy
    from unittest.mock import Mock

    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC12345"
    record = {
        "key": key,
        "node_id": "node-1",
        "status": "review",
        "manual_review_reason": "unsupported_quantity",
        "sets_per_item": 5,
        "quantity": 999,
        "sets_total": 4995,
        "reservation": None,
    }
    ledger = {"orders": {key: record}, "refunds": {}}
    reserve = Mock(side_effect=AssertionError("unsupported quantity must not reserve stock"))
    send = Mock(side_effect=AssertionError("unsupported quantity must not send an offer"))
    namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        load_funpay_orders=lambda: deepcopy(ledger),
        reserve_funpay_order=reserve,
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
        log_funpay_audit=Mock(),
    )

    returned, outcome, detail = namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert returned["manual_review_reason"] == "unsupported_quantity"
    assert outcome == "review"
    assert "превышает предел" in detail
    reserve.assert_not_called()
    send.assert_not_called()


def load_funpay_audit_function():
    import ast
    import json
    import time

    class FakeLogging:
        def __init__(self):
            self.messages = []

        def info(self, template, payload):
            self.messages.append(template % payload)

    logging = FakeLogging()
    source = open(
        __import__("pathlib").Path(__file__).resolve().parents[1] / "bot.py",
        "r",
        encoding="utf-8",
    ).read()
    tree = ast.parse(source)
    function = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "log_funpay_audit"
    )
    namespace = {
        "json": json,
        "time": time,
        "logging": logging,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["log_funpay_audit"], logging


def test_log_funpay_audit_emits_structured_secret_free_event():
    log_funpay_audit, logging = load_funpay_audit_function()

    log_funpay_audit(
        "fp-order-ABC123",
        "delivery",
        "sending",
        "send_trade_offer",
        "delivery_uncertain",
        "steam_result_uncertain",
        source="funpay_steam",
    )

    assert len(logging.messages) == 1
    message = logging.messages[0]
    assert message.startswith("FUNPAY_AUDIT ")
    payload = __import__("json").loads(message.split("FUNPAY_AUDIT ", 1)[1])
    assert payload["order_id"] == "fp-order-ABC123"
    assert payload["event"] == "delivery"
    assert payload["state_before"] == "sending"
    assert payload["action"] == "send_trade_offer"
    assert payload["result"] == "delivery_uncertain"
    assert payload["error"] == "steam_result_uncertain"
    assert payload["source"] == "funpay_steam"
    assert payload["correlation_id"].startswith("funpay_steam:fp-order-ABC123:")
    assert isinstance(payload["timestamp"], int)
    assert "steamcommunity.com" not in message
    assert "token=" not in message


def load_funpay_admin_commands():
    import ast
    import pathlib

    source = (
        pathlib.Path(__file__).resolve().parents[1] / "bot.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {
        "_archive_funpay_ledger",
        "funpay_cold_start_cmd",
        "funpay_expected_recipient_cmd",
        "funpay_offer_resolve_cmd",
        "funpay_refund_resolve_cmd",
        "funpay_release_cmd",
        "record_consumed_asset_ids",
    }
    functions = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
    ]
    assert {node.name for node in functions} == names
    for function in functions:
        function.decorator_list = []
    namespace = {}
    exec(
        compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"),
        namespace,
    )
    return namespace


def make_funpay_admin_command_namespace():
    import contextlib
    import html
    import time
    from types import SimpleNamespace
    from funpay_orders import collect_consumed_asset_ids, collect_consumed_asset_ids_by_steamid

    log_funpay_audit, audit_logging = load_funpay_audit_function()
    namespace = load_funpay_admin_commands()
    namespace.update(
        {
            "DB_FILE": "db.json",
            "FP_ORDERS_FILE": "orders.json",
            "bot": SimpleNamespace(send_message=lambda *args, **kwargs: None),
            "funpay_orders_lock": contextlib.nullcontext(),
            "_reservation_assets_present_on_steam": lambda reservation: (True, "all assets found"),
            "restore_reservation_to_cache": lambda reservation: True,
            "html": html,
            "load_json": lambda *args, **kwargs: {"admin_id": 7},
            "load_funpay_orders": lambda: {"orders": {}},
            "log_funpay_audit": log_funpay_audit,
            "logging": SimpleNamespace(warning=lambda *args, **kwargs: None),
            "normalize_steam_account_id": normalize_steam_account_id,
            "consume_reservation_from_cache": lambda _reservation: True,
            "collect_consumed_asset_ids": collect_consumed_asset_ids,
            "collect_consumed_asset_ids_by_steamid": collect_consumed_asset_ids_by_steamid,
        "os": __import__("os"),
            "save_json": lambda *args, **kwargs: None,
            "time": time,
        }
    )
    return namespace, audit_logging


def make_admin_message(text):
    from types import SimpleNamespace

    return SimpleNamespace(
        chat=SimpleNamespace(id=7, type="private"),
        from_user=SimpleNamespace(id=7),
        text=text,
    )


def test_fpreceiver_records_independent_admin_attestation_without_sending_offer():
    import json
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {"asset_ids": ["asset-1"]}
    record = {"key": "order-1", "status": "reserved", "reservation": reservation}
    ledger = {"orders": {"order-1": record}}
    saved = []
    namespace.update(
        load_funpay_orders=lambda: ledger,
        save_json=lambda path, data: saved.append((path, deepcopy(data))),
    )
    namespace["send_trade_offer"] = Mock(side_effect=AssertionError("must not send"))

    namespace["funpay_expected_recipient_cmd"](
        make_admin_message("/fpreceiver order-1 76561197960265851 CONFIRM_INDEPENDENT")
    )

    assert record["expected_steam_partner_id"] == "123"
    assert record["expected_recipient_verification"]["source"] == "admin_independent_attestation"
    assert record["expected_recipient_verification"]["expected_partner_id"] == "123"
    assert record["expected_recipient_verification"]["verified_by"] == 7
    assert isinstance(record["expected_recipient_verification"]["verified_at"], int)
    assert record["reservation"] == reservation
    assert record["status"] == "reserved"
    assert saved and saved[0][0] == "orders.json"
    assert len(audit_logging.messages) == 1
    payload = json.loads(audit_logging.messages[0].split("FUNPAY_AUDIT ", 1)[1])
    assert payload["action"] == "set_expected_steam_partner_id"
    assert payload["result"] == "verified"
    assert "76561197960265851" not in audit_logging.messages[0]


def test_fpreceiver_save_failure_does_not_claim_verification_or_audit_success():
    from copy import deepcopy
    from types import SimpleNamespace
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    persisted = {"orders": {"order-1": {
        "key": "order-1", "status": "reserved", "reservation": {"asset_ids": ["12345"]},
    }}}
    send = Mock()
    save = Mock(side_effect=OSError("synthetic disk failure"))
    error_log = Mock()
    namespace.update(
        load_funpay_orders=lambda: deepcopy(persisted),
        save_json=save,
        bot=SimpleNamespace(send_message=send),
        logging=SimpleNamespace(error=error_log, warning=Mock()),
    )

    namespace["funpay_expected_recipient_cmd"](
        make_admin_message("/fpreceiver order-1 123 CONFIRM_INDEPENDENT")
    )

    save.assert_called_once()
    assert persisted["orders"]["order-1"].get("expected_steam_partner_id") is None
    assert not audit_logging.messages
    send.assert_called_once()
    assert "не сохранена" in send.call_args.args[1].lower()
    assert "steam offer" not in send.call_args.args[1].lower()
    error_log.assert_called_once()


@pytest.mark.parametrize(
    "status,reason,offer_id",
    [
        ("sending", None, None),
        ("delivery_uncertain", None, None),
        ("offer_sent", None, "12345"),
        ("review", "wrong_recipient", None),
        ("review", "other_review", None),
        ("refund_review", None, None),
    ],
)
def test_fpreceiver_rejects_unsafe_or_unrelated_orders(status, reason, offer_id):
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    record = {
        "key": "order-1",
        "status": status,
        "reservation": {"asset_ids": ["asset-1"]},
        "steam_trade_offer_id": offer_id,
    }
    if reason:
        record["manual_review_reason"] = reason
    ledger = {"orders": {"order-1": record}}
    before = deepcopy(ledger)
    save = Mock()
    reply = Mock()
    namespace["bot"].send_message = reply
    namespace.update(
        load_funpay_orders=lambda: ledger,
        save_json=save,
        funpay_cold_start_blockers=funpay_cold_start_blockers,
    )

    namespace["funpay_expected_recipient_cmd"](
        make_admin_message("/fpreceiver order-1 123 CONFIRM_INDEPENDENT")
    )

    assert ledger == before
    save.assert_not_called()
    assert not audit_logging.messages
    reply.assert_called_once()


@pytest.mark.parametrize("existing_id", ("123", "456"))
def test_fpreceiver_never_replaces_an_existing_expected_id(existing_id):
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    record = {"key": "order-1", "status": "reserved", "expected_steam_partner_id": existing_id}
    ledger = {"orders": {"order-1": record}}
    before = deepcopy(ledger)
    save = Mock()
    namespace.update(load_funpay_orders=lambda: ledger, save_json=save)

    namespace["funpay_expected_recipient_cmd"](
        make_admin_message("/fpreceiver order-1 123 CONFIRM_INDEPENDENT")
    )

    assert ledger == before
    save.assert_not_called()
    assert not audit_logging.messages


def test_fpreceiver_requires_private_configured_admin():
    from copy import deepcopy
    from types import SimpleNamespace
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    ledger = {"orders": {"order-1": {"key": "order-1", "status": "reserved"}}}
    before = deepcopy(ledger)
    save = Mock()
    namespace.update(load_funpay_orders=lambda: ledger, save_json=save)
    message = make_admin_message("/fpreceiver order-1 123 CONFIRM_INDEPENDENT")
    message.chat = SimpleNamespace(id=8, type="private")
    message.from_user = SimpleNamespace(id=8)

    namespace["funpay_expected_recipient_cmd"](message)

    assert ledger == before
    save.assert_not_called()
    assert not audit_logging.messages


@pytest.mark.parametrize(
    "handler_name,command",
    (
        ("funpay_expected_recipient_cmd", "/fpreceiver order-1 123 CONFIRM_INDEPENDENT"),
        ("funpay_offer_resolve_cmd", "/fpofferresolve order-1 accepted 123 1"),
    ),
)
def test_funpay_admin_recipient_handlers_fail_closed_on_non_object_admin_state(
    handler_name, command,
):
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    namespace["load_json"] = lambda *_args: []
    load_orders = Mock(return_value={"orders": {"order-1": {"status": "reserved"}}})
    save = Mock()
    replies = Mock()
    namespace.update(load_funpay_orders=load_orders, save_json=save)
    namespace["bot"].send_message = replies

    namespace[handler_name](make_admin_message(command))

    load_orders.assert_not_called()
    save.assert_not_called()
    replies.assert_not_called()
    assert not audit_logging.messages


def test_fpreceiver_requires_explicit_attestation_and_valid_id():
    from unittest.mock import Mock

    for command in (
        "/fpreceiver order-1 123",
        "/fpreceiver order-1 123 not-confirmed",
        "/fpreceiver order-1 0 CONFIRM_INDEPENDENT",
        "/fpreceiver order-1 １２３ CONFIRM_INDEPENDENT",
    ):
        namespace, audit_logging = make_funpay_admin_command_namespace()
        ledger = {"orders": {"order-1": {"key": "order-1", "status": "reserved"}}}
        save = Mock()
        namespace.update(load_funpay_orders=lambda: ledger, save_json=save)

        namespace["funpay_expected_recipient_cmd"](make_admin_message(command))

        assert "expected_steam_partner_id" not in ledger["orders"]["order-1"]
        save.assert_not_called()
        assert not audit_logging.messages


def test_independently_recorded_recipient_mismatch_blocks_steam_post(monkeypatch):
    from copy import deepcopy
    from unittest.mock import Mock

    admin_namespace, _ = make_funpay_admin_command_namespace()
    _, _, delivery_namespace = load_reserve_and_refund_functions()
    send_trade_offer, send_namespace = load_send_trade_offer_function()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["12345"]}
    record = {
        "key": key,
        "funpay_order_number": "ABC123",
        "node_id": "node-1",
        "status": "reserved",
        "reservation": reservation,
    }
    files = {"orders.json": {"orders": {key: record}, "refunds": {}}}
    writes = []

    def save_json(path, data):
        files[path] = deepcopy(data)
        writes.append(path)

    admin_namespace.update(
        load_funpay_orders=lambda: files["orders.json"],
        save_json=save_json,
    )
    admin_namespace["funpay_expected_recipient_cmd"](
        make_admin_message(f"/fpreceiver {key} 123 CONFIRM_INDEPENDENT")
    )
    send = Mock(wraps=send_trade_offer)
    post = Mock()
    send_namespace.update(
        _trade_offer_authorization_is_valid=lambda _authorization, _assets: (True, ""),
        get_steam_session=lambda: ("test-cookie", None),
        time=__import__("types").SimpleNamespace(sleep=lambda _seconds: None),
        подтвердить_2фа_asf=lambda _login: (True, "ok"),
    )
    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"tradeofferid": "987654321"}

    post.return_value = Response()
    monkeypatch.setattr(send_namespace["requests"], "post", post)
    delivery_namespace.update(
        funpay_orders_lock=__import__("contextlib").nullcontext(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: files["orders.json"],
        save_json=save_json,
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )

    result_record, result, _detail = delivery_namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=999&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )

    assert result == "wrong_recipient"
    assert result_record["status"] == "review"
    assert result_record["manual_review_reason"] == "wrong_recipient"
    assert result_record["expected_steam_partner_id"] == "123"
    assert result_record["steam_trade_partner_id"] == "999"
    assert result_record["reservation"] == reservation
    assert result_record.get("steam_trade_offer_id") is None
    send.assert_not_called()
    post.assert_not_called()
    assert writes

    result_record, result, _detail = delivery_namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )
    assert result == "offer_sent"
    assert result_record["status"] == "offer_sent"
    assert result_record["steam_trade_offer_id"] == "987654321"
    assert result_record["steam_recipient_verification"]["expected_partner_id"] == "123"
    assert post.call_count == 1

    replay_record, replay_result, _detail = delivery_namespace["record_funpay_buyer_input"](
        "node-1",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=ABCDEFGH",
        "chat_trade_url",
        selected_order_key=key,
    )
    assert replay_result == "duplicate"
    assert replay_record["steam_trade_offer_id"] == "987654321"
    assert send.call_count == 1
    assert post.call_count == 1


def test_fpofferresolve_audits_success_without_logging_user_input_or_secrets():
    import json

    namespace, audit_logging = make_funpay_admin_command_namespace()
    trade_url = (
        "https://steamcommunity.com/tradeoffer/new/"
        "?partner=123456&token=TRADE_SECRET"
    )
    record = {
        "status": "delivery_uncertain",
        "expected_steam_partner_id": "123456",
        "reservation": {"asset_ids": ["1"]},
        "golden_key": "GOLDEN_SECRET",
        "telegram_token": "TELEGRAM_SECRET",
        "steam_session": "STEAM_SESSION_SECRET",
        "steam_trade_offer_id": "987654321",
    }
    ledger = {"orders": {trade_url: record}}
    saved = []
    namespace.update(
        {
            "load_funpay_orders": lambda: ledger,
            "save_json": lambda path, data: saved.append((path, data)),
        }
    )

    namespace["funpay_offer_resolve_cmd"](
        make_admin_message(f"/fpofferresolve {trade_url} accepted 123456 1")
    )

    assert record["status"] == "completed"
    assert record["manual_recipient_verification"]["partner_id"] == "123456"
    assert saved
    assert len(audit_logging.messages) == 1
    payload = json.loads(
        audit_logging.messages[0].split("FUNPAY_AUDIT ", 1)[1]
    )
    assert payload["event"] == "manual_state_change"
    assert payload["state_before"] == "delivery_uncertain"
    assert payload["action"] == "fpofferresolve"
    assert payload["result"] == "accepted"
    for secret in (
        trade_url,
        "TRADE_SECRET",
        "GOLDEN_SECRET",
        "TELEGRAM_SECRET",
        "STEAM_SESSION_SECRET",
        "987654321",
    ):
        assert secret not in audit_logging.messages[0]


def test_fpofferresolve_returned_audits_only_after_restore_and_ledger_save():
    import json
    from unittest.mock import Mock

    import pytest

    for outcome in ("missing_reservation", "restore_failed", "save_failed", "success"):
        namespace, audit_logging = make_funpay_admin_command_namespace()
        key = "test-order-id"
        reservation = None if outcome == "missing_reservation" else {
            "asset_ids": ["123"],
            "asset_locations": [{"asset_id": "123", "game": "test-game", "card": "test-card"}],
        }
        record = {
            "status": "offer_sent",
            "reservation": reservation,
            "steam_trade_offer_id": "test-offer-id",
            "steam_offer_confirmed": True,
            "trade_url": "https://steamcommunity.com/tradeoffer/new/?token=test-token",
            "user_text": "private test message",
            "steam_session": "fake-credential",
            "golden_key": "fake-secret",
        }
        ledger = {"orders": {key: record}}
        restore = Mock(return_value=outcome != "restore_failed")

        def save_ledger(path, data):
            restore.assert_called_once_with(reservation)
            assert not audit_logging.messages
            assert data["orders"][key]["status"] == "retry_required"
            assert data["orders"][key]["reservation"] is None
            if outcome == "save_failed":
                raise OSError("test ledger write failure")

        save = Mock(side_effect=save_ledger)
        namespace.update(
            load_funpay_orders=lambda: ledger,
            restore_reservation_to_cache=restore,
            save_json=save,
        )
        command = namespace["funpay_offer_resolve_cmd"]
        message = make_admin_message(f"/fpofferresolve {key} returned")
        if outcome == "save_failed":
            with pytest.raises(OSError, match="test ledger write failure"):
                command(message)
        else:
            command(message)

        if outcome in {"missing_reservation", "restore_failed"}:
            save.assert_not_called()
            assert record["status"] == "offer_sent"
            assert record["reservation"] is reservation
            if outcome == "missing_reservation":
                restore.assert_not_called()
            else:
                restore.assert_called_once_with(reservation)
        else:
            save.assert_called_once_with("orders.json", ledger)

        if outcome != "success":
            assert not audit_logging.messages
            continue

        [entry] = audit_logging.messages
        assert entry.startswith("FUNPAY_AUDIT ")
        payload = json.loads(entry.removeprefix("FUNPAY_AUDIT "))
        assert isinstance(payload.pop("timestamp"), int)
        assert payload.pop("correlation_id").startswith("funpay_admin::")
        assert payload == {
            "order_id": "",
            "event": "manual_state_change",
            "state_before": "offer_sent",
            "action": "fpofferresolve",
            "result": "returned",
            "error": "",
            "source": "funpay_admin",
        }


@pytest.mark.parametrize("resolution", ("accepted", "returned"))
def test_fpofferresolve_rejects_sending_without_side_effects(resolution):
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    ledger = {"orders": {"order-1": {
        "status": "sending",
            "expected_steam_partner_id": "123",
        "reservation": {
            "asset_ids": ["123"],
            "asset_locations": [{"asset_id": "123", "game": "test-game", "card": "test-card"}],
            "picked_games": {"test-game": 1},
            "created_at": 1,
        },
    }}}
    before = deepcopy(ledger)
    restore = Mock(return_value=True)
    save = Mock()
    send_offer = Mock()
    reply = Mock()
    namespace["bot"].send_message = reply
    namespace.update(
        load_funpay_orders=lambda: ledger,
        restore_reservation_to_cache=restore,
        save_json=save,
        send_trade_offer=send_offer,
    )

    resolution_args = "accepted 123 1" if resolution == "accepted" else "returned"
    namespace["funpay_offer_resolve_cmd"](
        make_admin_message(f"/fpofferresolve order-1 {resolution_args}")
    )

    assert ledger == before
    restore.assert_not_called()
    save.assert_not_called()
    assert not audit_logging.messages
    send_offer.assert_not_called()
    reply.assert_called_once()
    assert reply.call_args.args[0] == 7
    assert "отправка Steam ещё не завершена" in reply.call_args.args[1]


@pytest.mark.parametrize("reason", ("wrong_recipient", "recipient_unverified"))
def test_fpofferresolve_accepted_cannot_bypass_recipient_review(reason):
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {
        "asset_ids": ["asset-1"],
        "asset_locations": [{"asset_id": "asset-1", "game": "test-game", "card": "test-card"}],
    }
    ledger = {"orders": {"order-1": {
        "status": "delivery_uncertain",
        "manual_review_reason": reason,
        "steam_trade_offer_id": "987654321",
        "reservation": reservation,
    }}}
    before = deepcopy(ledger)
    restore = Mock(return_value=True)
    save = Mock()
    notify = Mock()
    namespace["bot"].send_message = notify
    namespace.update(
        load_funpay_orders=lambda: ledger,
        restore_reservation_to_cache=restore,
        save_json=save,
    )

    namespace["funpay_offer_resolve_cmd"](
        make_admin_message("/fpofferresolve order-1 accepted")
    )

    assert ledger == before
    restore.assert_not_called()
    save.assert_not_called()
    assert not audit_logging.messages
    notify.assert_called_once()
    assert "Использование: /fpofferresolve" in notify.call_args.args[1]


@pytest.mark.parametrize(
    "reason,expected_partner,args",
    [
        ("wrong_recipient", "716429282", "order-1 accepted"),
        ("wrong_recipient", "716429282", "order-1 accepted 999 2"),
        ("wrong_recipient", "716429282", "order-1 accepted 716429282 1"),
        ("recipient_unverified", None, "order-1 accepted 716429282 2"),
        (None, None, "order-1 accepted 716429282 2"),
    ],
)
def test_fpofferresolve_requires_matching_recipient_and_reserved_asset_count(
    reason, expected_partner, args,
):
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {
        "asset_ids": ["1", "2"],
        "asset_locations": [{"asset_id": "1"}, {"asset_id": "2"}],
    }
    record = {
        "status": "delivery_uncertain",
        "expected_steam_partner_id": expected_partner,
        "steam_trade_offer_id": "offer-1",
        "reservation": reservation,
    }
    if reason:
        record["manual_review_reason"] = reason
    ledger = {"orders": {"order-1": record}}
    before = deepcopy(ledger)
    restore = Mock()
    save = Mock()
    notify = Mock()
    namespace["bot"].send_message = notify
    namespace.update(
        load_funpay_orders=lambda: ledger,
        restore_reservation_to_cache=restore,
        save_json=save,
    )

    namespace["funpay_offer_resolve_cmd"](
        make_admin_message(f"/fpofferresolve {args}")
    )

    assert ledger == before
    restore.assert_not_called()
    save.assert_not_called()
    assert not audit_logging.messages
    notify.assert_called_once()


def test_fpofferresolve_accepts_recipient_review_only_with_full_matching_evidence():
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {
        "asset_ids": ["1", "2"],
        "asset_locations": [{"asset_id": "1"}, {"asset_id": "2"}],
    }
    record = {
        "status": "delivery_uncertain",
        "manual_review_reason": "wrong_recipient",
        "expected_steam_partner_id": "716429282",
        "steam_trade_offer_id": "987654321",
        "reservation": reservation,
    }
    ledger = {"orders": {"order-1": record}}
    save = Mock()
    consume = Mock(return_value=True)
    namespace.update(
        load_funpay_orders=lambda: ledger,
        save_json=save,
        consume_reservation_from_cache=consume,
    )
    steam_id64 = str(76561197960265728 + 716429282)

    namespace["funpay_offer_resolve_cmd"](
        make_admin_message(f"/fpofferresolve order-1 accepted {steam_id64} 2")
    )

    assert record["status"] == "completed"
    assert record["reservation"] is None
    assert record["consumed_asset_ids"] == ["1", "2"]
    evidence = record["manual_recipient_verification"]
    assert evidence["source"] == "steam_offer_history"
    assert evidence["partner_id"] == "716429282"
    assert evidence["asset_count"] == 2
    assert evidence["verified_by"] == 7
    assert isinstance(evidence["verified_at"], int)
    consume.assert_called_once_with(reservation)
    save.assert_called_once_with("orders.json", ledger)
    assert len(audit_logging.messages) == 1


def test_fpofferresolve_accepted_retry_after_ledger_save_failure_keeps_asset_consumed():
    from copy import deepcopy
    from unittest.mock import Mock

    from funpay_orders import consume_reserved_assets

    namespace, audit_logging = make_funpay_admin_command_namespace()
    key = "order-1"
    reservation = {
        "asset_ids": ["1"],
        "asset_locations": [{"asset_id": "1", "game": "Game", "card": "Card"}],
    }
    persisted = {"orders": {key: {
        "status": "delivery_uncertain",
        "expected_steam_partner_id": "716429282",
        "steam_trade_offer_id": "987654321",
        "reservation": reservation,
    }}}
    cache = {"games": {"Game": {"Card": ["1"]}}, "total_cards": 1}
    save_attempts = []

    def save_json(path, data):
        save_attempts.append(path)
        if len(save_attempts) == 1:
            raise OSError("simulated ledger write failure")
        persisted.clear()
        persisted.update(deepcopy(data))

    def consume_from_cache(value):
        updated = consume_reserved_assets(cache, value)
        if updated is None:
            return False
        cache.clear()
        cache.update(updated)
        return True

    namespace.update(
        load_funpay_orders=lambda: deepcopy(persisted),
        save_json=save_json,
        consume_reservation_from_cache=consume_from_cache,
    )
    command = namespace["funpay_offer_resolve_cmd"]
    args = f"{key} accepted 716429282 1"
    message = make_admin_message(f"/fpofferresolve {args}")

    with pytest.raises(OSError, match="simulated ledger write failure"):
        command(message)

    assert cache["games"]["Game"]["Card"] == []
    assert persisted["orders"][key]["reservation"] == reservation
    assert not audit_logging.messages

    command(message)

    assert cache["games"]["Game"]["Card"] == []
    assert cache["total_cards"] == 0
    assert persisted["orders"][key]["status"] == "completed"
    assert persisted["orders"][key]["reservation"] is None
    assert persisted["orders"][key]["consumed_asset_ids"] == ["1"]
    assert save_attempts == ["orders.json", "orders.json"]
    assert len(audit_logging.messages) == 1


def test_fpofferresolve_accepted_keeps_reservation_if_stale_cache_cannot_be_cleaned():
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {
        "asset_ids": ["1"],
        "asset_locations": [{"asset_id": "1", "game": "Game", "card": "Card"}],
    }
    record = {
        "status": "delivery_uncertain",
        "expected_steam_partner_id": "716429282",
        "steam_trade_offer_id": "987654321",
        "reservation": reservation,
    }
    ledger = {"orders": {"order-1": record}}
    before = deepcopy(ledger)
    notify = Mock()
    save = Mock()
    namespace["bot"].send_message = notify
    namespace.update(
        load_funpay_orders=lambda: ledger,
        save_json=save,
        consume_reservation_from_cache=lambda _reservation: False,
    )

    namespace["funpay_offer_resolve_cmd"](
        make_admin_message("/fpofferresolve order-1 accepted 716429282 1")
    )

    assert ledger == before
    save.assert_not_called()
    assert not audit_logging.messages
    assert "кэш" in notify.call_args.args[1].lower()


def test_fpofferresolve_accepted_requires_recorded_offer_id():
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    record = {
        "status": "delivery_uncertain",
        "expected_steam_partner_id": "123",
        "reservation": {"asset_ids": ["1"], "asset_locations": [{"asset_id": "1"}]},
    }
    ledger = {"orders": {"order-1": record}}
    before = deepcopy(ledger)
    save = Mock()
    notify = Mock()
    namespace["bot"].send_message = notify
    namespace.update(load_funpay_orders=lambda: ledger, save_json=save)

    namespace["funpay_offer_resolve_cmd"](
        make_admin_message("/fpofferresolve order-1 accepted 123 1")
    )

    assert ledger == before
    save.assert_not_called()
    assert not audit_logging.messages
    notify.assert_called_once()
    assert "нет проверяемого числового Steam offer ID" in notify.call_args.args[1]


def test_manual_recipient_verification_survives_funpay_ledger_reload(tmp_path):
    import ast
    import json
    import os
    from pathlib import Path

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    loader = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "load_funpay_orders"
    )
    evidence = {
        "source": "steam_offer_history",
        "partner_id": "716429282",
        "asset_count": 2,
        "verified_by": 7,
        "verified_at": 123,
    }
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps({
        "orders": {"order-1": {
            "status": "completed",
            "steam_trade_offer_id": "offer-1",
            "manual_recipient_verification": evidence,
            "consumed_asset_ids": ["1001", "1002"],
            "reservation": None,
        }},
        "refunds": {},
        "terminal_order_keys": {"order-1": "completed"},
    }), encoding="utf-8")
    from funpay_orders import reservation_assets_are_unique

    namespace = {
        "os": os, "json": json, "FP_ORDERS_FILE": str(ledger_path),
        "reservation_assets_are_unique": reservation_assets_are_unique,
    }
    exec(compile(ast.Module(body=[loader], type_ignores=[]), str(bot_path), "exec"), namespace)

    loaded = namespace["load_funpay_orders"]()

    assert loaded["orders"]["order-1"]["manual_recipient_verification"] == evidence
    assert loaded["orders"]["order-1"]["consumed_asset_ids"] == ["1001", "1002"]


def test_fpofferresolve_returned_requires_exact_assets_in_seller_inventory():
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {
        "asset_ids": ["1", "2"],
        "asset_locations": [{"asset_id": "1"}, {"asset_id": "2"}],
    }
    record = {
        "status": "delivery_uncertain",
        "steam_trade_offer_id": "offer-1",
        "reservation": reservation,
    }
    ledger = {"orders": {"order-1": record}}
    before = deepcopy(ledger)
    restore = Mock(return_value=True)
    save = Mock()
    notify = Mock()
    namespace["bot"].send_message = notify
    namespace.update(
        load_funpay_orders=lambda: ledger,
        _reservation_assets_present_on_steam=lambda _reservation: (
            False, "Steam inventory read did not confirm all assets",
        ),
        restore_reservation_to_cache=restore,
        save_json=save,
    )

    namespace["funpay_offer_resolve_cmd"](
        make_admin_message("/fpofferresolve order-1 returned")
    )

    assert ledger == before
    restore.assert_not_called()
    save.assert_not_called()
    assert not audit_logging.messages
    notify.assert_called_once()
    assert "не подтвердил наличие точных карточек" in notify.call_args.args[1]


def test_fpofferresolve_rejection_or_replay_does_not_change_state_or_audit():
    from copy import deepcopy
    from unittest.mock import Mock

    for args, status, replay in (
        ("order-1", "offer_sent", False),
        ("order-1 invalid", "offer_sent", False),
        ("unknown-order returned", "offer_sent", False),
        ("order-1 returned", "reserved", False),
        ("order-1 accepted 123 1", "offer_sent", True),
        ("order-1 returned", "offer_sent", True),
    ):
        namespace, audit_logging = make_funpay_admin_command_namespace()
        ledger = {"orders": {"order-1": {
            "status": status,
            "expected_steam_partner_id": "123" if "accepted" in args else None,
            "steam_trade_offer_id": "987654321" if "accepted" in args else None,
            "reservation": {
                "asset_ids": ["123"],
                "asset_locations": [{"asset_id": "123", "game": "test-game", "card": "test-card"}],
            },
        }}}
        restore = Mock(return_value=True)
        save = Mock()
        namespace.update(
            load_funpay_orders=lambda: ledger,
            restore_reservation_to_cache=restore,
            save_json=save,
        )
        command = namespace["funpay_offer_resolve_cmd"]
        message = make_admin_message(f"/fpofferresolve {args}")
        if replay:
            command(message)
            save.assert_called_once_with("orders.json", ledger)
            assert len(audit_logging.messages) == 1
            restore.reset_mock()
            save.reset_mock()

        before = deepcopy(ledger)
        audit_before = audit_logging.messages.copy()
        command(message)

        restore.assert_not_called()
        save.assert_not_called()
        assert ledger == before
        assert audit_logging.messages == audit_before


def test_fprelease_audits_successful_reservation_release():
    import json

    namespace, audit_logging = make_funpay_admin_command_namespace()
    record = {
        "status": "reserved",
        "reservation": {
            "asset_locations": {"asset-1": "inventory"},
            "trade_url": "https://steamcommunity.com/tradeoffer/new/?token=PRIVATE",
        },
    }
    ledger = {"orders": {"order-1": record}}
    saved = []
    namespace.update(
        {
            "load_funpay_orders": lambda: ledger,
            "restore_reservation_to_cache": lambda reservation: True,
            "save_json": lambda path, data: saved.append((path, data)),
        }
    )

    namespace["funpay_release_cmd"](make_admin_message("/fprelease order-1"))

    assert record["status"] == "cancelled"
    assert record["reservation"] is None
    assert saved
    assert len(audit_logging.messages) == 1
    payload = json.loads(
        audit_logging.messages[0].split("FUNPAY_AUDIT ", 1)[1]
    )
    assert payload["action"] == "fprelease"
    assert payload["state_before"] == "reservation_present"
    assert payload["result"] == "reservation_restored"
    assert "tradeoffer/new" not in audit_logging.messages[0]
    assert "PRIVATE" not in audit_logging.messages[0]


def test_fprelease_repeat_does_not_restore_save_or_audit():
    from unittest.mock import Mock

    for reservation in ({"asset_ids": ["123"]}, None):
        namespace, audit_logging = make_funpay_admin_command_namespace()
        record = {"status": "reserved" if reservation else "new", "reservation": reservation}
        ledger = {"orders": {"order-1": record}}
        restore = Mock(return_value=True)
        save = Mock()
        notify = Mock()
        namespace["bot"].send_message = notify
        namespace.update(
            load_funpay_orders=lambda: ledger,
            restore_reservation_to_cache=restore,
            save_json=save,
        )
        message = make_admin_message("/fprelease order-1")

        namespace["funpay_release_cmd"](message)

        assert record["status"] == "cancelled"
        assert record["reservation"] is None
        save.assert_called_once_with("orders.json", ledger)
        if reservation:
            restore.assert_called_once_with(reservation)
        else:
            restore.assert_not_called()
        assert len(audit_logging.messages) == 1
        restore.reset_mock()
        save.reset_mock()
        notify.reset_mock()

        namespace["funpay_release_cmd"](message)

        restore.assert_not_called()
        save.assert_not_called()
        assert len(audit_logging.messages) == 1
        notify.assert_called_once_with(7, "ℹ️ Заказ уже отменён.")


@pytest.mark.parametrize(
    "status,offer_id",
    (
        ("sending", None),
        ("delivery_uncertain", None),
        ("completion_review", None),
        ("offer_sent", "offer-1"),
        ("offer_pending_confirmation", "offer-1"),
        ("completed", "offer-1"),
        ("delivered", None),
        ("retry_required", "offer-1"),
    ),
)
def test_blocked_fprelease_does_not_emit_success_audit(status, offer_id):
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {"asset_ids": ["asset-1"]}
    record = {"status": status, "reservation": reservation, "steam_trade_offer_id": offer_id}
    ledger = {"orders": {"order-1": record}}
    saved = []
    restore = Mock(return_value=True)
    namespace["bot"].send_message = Mock()
    namespace.update(
        {
            "load_funpay_orders": lambda: ledger,
            "save_json": lambda path, data: saved.append((path, data)),
            "restore_reservation_to_cache": restore,
        }
    )

    namespace["funpay_release_cmd"](make_admin_message("/fprelease order-1"))

    assert record["status"] == status
    assert record["reservation"] == reservation
    assert not saved
    assert not audit_logging.messages
    restore.assert_not_called()


def test_fprelease_allows_admin_release_of_pre_post_recipient_review():
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {"asset_ids": ["asset-1"], "asset_locations": [{"asset_id": "asset-1"}]}
    record = {
        "status": "review",
        "manual_review_reason": "recipient_unverified",
        "reservation": reservation,
    }
    ledger = {"orders": {"order-1": record}}
    restore = Mock(return_value=True)
    saved = []
    namespace.update(
        load_funpay_orders=lambda: ledger,
        restore_reservation_to_cache=restore,
        save_json=lambda path, data: saved.append((path, data.copy())),
    )

    namespace["funpay_release_cmd"](make_admin_message("/fprelease order-1"))

    assert record["status"] == "cancelled"
    assert record["reservation"] is None
    restore.assert_called_once_with(reservation)
    assert saved
    assert len(audit_logging.messages) == 1


def test_fprelease_rejects_recipient_review_when_offer_id_exists():
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {"asset_ids": ["asset-1"]}
    record = {
        "status": "review",
        "manual_review_reason": "recipient_unverified",
        "steam_trade_offer_id": "offer-1",
        "reservation": reservation,
    }
    ledger = {"orders": {"order-1": record}}
    restore = Mock()
    save = Mock()
    notify = Mock()
    namespace["bot"].send_message = notify
    namespace.update(
        load_funpay_orders=lambda: ledger,
        restore_reservation_to_cache=restore,
        save_json=save,
    )

    namespace["funpay_release_cmd"](make_admin_message("/fprelease order-1"))

    assert record["status"] == "review"
    assert record["reservation"] == reservation
    restore.assert_not_called()
    save.assert_not_called()
    assert not audit_logging.messages
    notify.assert_called_once()


def test_fprelease_rejects_ambiguous_wrong_recipient_review_without_offer_id():
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {"asset_ids": ["asset-1"], "asset_locations": [{"asset_id": "asset-1"}]}
    record = {
        "status": "review",
        "manual_review_reason": "wrong_recipient",
        "reservation": reservation,
    }
    ledger = {"orders": {"order-1": record}}
    restore = Mock()
    save = Mock()
    notify = Mock()
    namespace["bot"].send_message = notify
    namespace.update(
        load_funpay_orders=lambda: ledger,
        restore_reservation_to_cache=restore,
        save_json=save,
    )

    namespace["funpay_release_cmd"](make_admin_message("/fprelease order-1"))

    assert record["status"] == "review"
    assert record["reservation"] == reservation
    restore.assert_not_called()
    save.assert_not_called()
    assert not audit_logging.messages
    notify.assert_called_once()
    assert "wrong_recipient" in notify.call_args.args[1]
    assert "историю Steam" in notify.call_args.args[1]


def test_fprelease_keeps_reservation_after_uncertain_delivery_is_refunded():
    from copy import deepcopy
    from unittest.mock import Mock

    from funpay_orders import extract_order_number

    namespace, audit_logging = make_funpay_admin_command_namespace()
    _, register_funpay_refund, refund_namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {
        "asset_ids": ["123"],
        "asset_locations": [{"game": "Game A", "card": "Card A", "asset_id": "123"}],
        "picked_games": ["Game A"],
        "created_at": 1,
    }
    cache = {"games": {"Game A": {"Card A": []}}, "total_cards": 0}
    files = {
        "orders.json": {
            "orders": {key: {"node_id": "node-1", "status": "delivery_uncertain", "reservation": reservation}}
        },
        "cache.json": deepcopy(cache),
    }

    def save_json(path, data):
        files[path] = deepcopy(data)

    save = Mock(side_effect=save_json)

    def restore_to_cache(reservation):
        restored = restore_reserved_assets(files["cache.json"], reservation)
        assert restored is not None
        save("cache.json", restored)
        return True

    restore = Mock(side_effect=restore_to_cache)
    notify = Mock()
    namespace["bot"].send_message = notify
    namespace.update(restore_reservation_to_cache=restore, save_json=save)
    refund_namespace.update(namespace, extract_order_number=extract_order_number)
    refund_namespace["load_funpay_orders"] = lambda: deepcopy(files["orders.json"])

    result, _ = register_funpay_refund("node-1", "Возврат по заказу #ABC123.")

    assert result == "manual_review"
    expected_ledger = deepcopy(files["orders.json"])
    record = expected_ledger["orders"][key]
    assert record["status"] == "refund_review"
    assert record["reservation"] == reservation
    assert "steam_trade_offer_id" not in record
    restore.assert_not_called()
    assert files["cache.json"] == cache
    save.reset_mock()
    audit_before = list(audit_logging.messages)

    for _ in range(2):
        loaded_ledger = deepcopy(files["orders.json"])
        load = Mock(return_value=loaded_ledger)
        namespace["load_funpay_orders"] = load
        notify.reset_mock()

        namespace["funpay_release_cmd"](make_admin_message(f"/fprelease {key}"))

        load.assert_called_once_with()
        assert loaded_ledger == files["orders.json"] == expected_ledger
        assert files["cache.json"] == cache
        restore.assert_not_called()
        save.assert_not_called()
        assert audit_logging.messages == audit_before
        notify.assert_called_once()
        assert "ручная сверка" in notify.call_args.args[1]
        assert "/fpofferresolve" not in notify.call_args.args[1]


def test_fprelease_audit_requires_successful_restore_and_ledger_save():
    import json
    from copy import deepcopy
    from unittest.mock import Mock

    import pytest

    for args, status, outcome in (
        ("", "reserved", "rejected"),
        ("order-1 extra", "reserved", "rejected"),
        ("unknown-order", "reserved", "rejected"),
        ("order-1", "reserved", "restore_refused"),
        ("order-1", "reserved", "restore_error"),
        ("order-1", "reserved", "save_error"),
        ("order-1", "cancelled", "success"),
    ):
        namespace, audit_logging = make_funpay_admin_command_namespace()
        reservation = {"asset_ids": ["123"]}
        record = {"status": status, "reservation": reservation}
        ledger = {"orders": {"order-1": record}}
        before = deepcopy(ledger)
        restore = Mock(return_value=outcome != "restore_refused")
        if outcome == "restore_error":
            restore.side_effect = OSError("test cache write failure")

        def save_ledger(path, data):
            restore.assert_called_once_with(reservation)
            assert not audit_logging.messages
            assert data["orders"]["order-1"]["reservation"] is None
            assert data["orders"]["order-1"]["status"] == "cancelled"
            if outcome == "save_error":
                raise OSError("test ledger write failure")

        save = Mock(side_effect=save_ledger)
        namespace.update(
            load_funpay_orders=lambda: ledger,
            restore_reservation_to_cache=restore,
            save_json=save,
        )
        command = namespace["funpay_release_cmd"]
        message = make_admin_message(f"/fprelease {args}".rstrip())
        if outcome in {"restore_error", "save_error"}:
            target = "cache" if outcome == "restore_error" else "ledger"
            with pytest.raises(OSError, match=f"test {target} write failure"):
                command(message)
        else:
            command(message)

        if outcome == "rejected":
            restore.assert_not_called()
        else:
            restore.assert_called_once_with(reservation)
        if outcome in {"success", "save_error"}:
            save.assert_called_once_with("orders.json", ledger)
        else:
            save.assert_not_called()
            assert ledger == before

        if outcome == "success":
            [entry] = audit_logging.messages
            payload = json.loads(entry.removeprefix("FUNPAY_AUDIT "))
            assert payload["action"] == "fprelease"
            assert payload["result"] == "reservation_restored"
        else:
            assert not audit_logging.messages


def test_fpofferresolve_returned_retry_after_ledger_save_failure_does_not_duplicate_assets():
    from copy import deepcopy

    from funpay_orders import restore_reserved_assets

    namespace, audit_logging = make_funpay_admin_command_namespace()
    key = "order-1"
    reservation = {
        "asset_ids": ["123"],
        "asset_locations": [{"asset_id": "123", "game": "Game", "card": "Card"}],
    }
    persisted = {"orders": {key: {
        "status": "offer_sent",
        "steam_trade_offer_id": "offer-1",
        "reservation": reservation,
    }}}
    cache = {"games": {"Game": {"Card": []}}, "total_cards": 0}
    save_attempts = []

    def save_json(path, data):
        save_attempts.append(path)
        if len(save_attempts) == 1:
            raise OSError("simulated ledger write failure")
        persisted.clear()
        persisted.update(deepcopy(data))

    def restore_to_cache(value):
        updated = restore_reserved_assets(cache, value)
        if updated is None:
            return False
        cache.clear()
        cache.update(updated)
        return True

    namespace.update(
        load_funpay_orders=lambda: deepcopy(persisted),
        save_json=save_json,
        _reservation_assets_present_on_steam=lambda _reservation: (True, "all assets found"),
        restore_reservation_to_cache=restore_to_cache,
    )
    command = namespace["funpay_offer_resolve_cmd"]
    message = make_admin_message(f"/fpofferresolve {key} returned")

    with pytest.raises(OSError, match="simulated ledger write failure"):
        command(message)

    assert cache["games"]["Game"]["Card"] == ["123"]
    assert persisted["orders"][key]["reservation"] == reservation
    assert not audit_logging.messages

    command(message)

    assert cache["games"]["Game"]["Card"] == ["123"]
    assert cache["total_cards"] == 1
    assert persisted["orders"][key]["status"] == "retry_required"
    assert persisted["orders"][key]["reservation"] is None
    assert "steam_trade_offer_id" not in persisted["orders"][key]
    assert save_attempts == ["orders.json", "orders.json"]
    assert len(audit_logging.messages) == 1


def test_fpcoldstart_audits_only_after_archive_and_clear(monkeypatch):
    import json
    from copy import deepcopy
    from unittest.mock import Mock

    import pytest

    for args, status, reservation, outcome in (
        ("", "completed", None, "blocked"),
        ("unknown-order", "completed", None, "blocked"),
        ("CONFIRM unknown-order", "completed", None, "blocked"),
        ("CONFIRM", "offer_sent", None, "blocked"),
        ("CONFIRM", "completed", {"asset_ids": ["123"]}, "blocked"),
        ("CONFIRM", "completed", None, "archive_error"),
        ("CONFIRM", "completed", None, "save_error"),
        ("CONFIRM", "completed", None, "success"),
    ):
        namespace, audit_logging = make_funpay_admin_command_namespace()
        ledger = {"orders": {"order-1": {"status": status, "reservation": reservation}}}
        before = deepcopy(ledger)

        def archive(source, target):
            assert not audit_logging.messages
            assert ledger == before
            if outcome == "archive_error":
                raise OSError("test archive failure")

        copy = Mock(side_effect=lambda source, stamp: archive(source, stamp) or f"{source}.backup_{stamp}.json")

        def save_ledger(path, data):
            copy.assert_called_once()
            assert not audit_logging.messages
            if outcome == "save_error":
                raise OSError("test save failure")
            ledger.update(data)

        save = Mock(side_effect=save_ledger)
        namespace["_archive_funpay_ledger"] = copy
        namespace.update(
            funpay_cold_start_blockers=funpay_cold_start_blockers,
            load_funpay_orders=lambda: ledger,
            save_json=save,
        )
        command = namespace["funpay_cold_start_cmd"]
        message = make_admin_message(f"/fpcoldstart {args}".rstrip())
        if outcome.endswith("_error"):
            operation = outcome.removesuffix("_error")
            with pytest.raises(OSError, match=f"test {operation} failure"):
                command(message)
        else:
            command(message)

        if outcome == "blocked":
            copy.assert_not_called()
        else:
            copy.assert_called_once()
        if outcome in {"success", "save_error"}:
            save.assert_called_once_with(
                "orders.json", {"orders": {}, "terminal_order_keys": {"order-1": status}}
            )
        else:
            save.assert_not_called()
        if outcome != "success":
            assert ledger == before
            assert not audit_logging.messages
            continue

        assert ledger == {"orders": {}, "terminal_order_keys": {"order-1": status}}
        [entry] = audit_logging.messages
        payload = json.loads(entry.removeprefix("FUNPAY_AUDIT "))
        assert payload["event"] == "manual_state_change"
        assert payload["action"] == "fpcoldstart"
        assert payload["state_before"] == "ledger_nonempty"
        assert payload["result"] == "ledger_cleared"
        assert copy.call_args.args[1] not in entry

        command(message)

        copy.assert_called_once()
        save.assert_called_once_with("orders.json", ledger)
        assert audit_logging.messages == [entry]


def test_fpcoldstart_backup_preserves_consumed_asset_tombstones(tmp_path):
    import json
    from pathlib import Path

    namespace, _audit = make_funpay_admin_command_namespace()
    ledger_path = tmp_path / "funpay_orders.json"
    original = {
        "orders": {"order-1": {
            "status": "completed",
            "reservation": None,
            "consumed_asset_ids": ["1001", "1002"],
        }},
        "refunds": {},
        "terminal_order_keys": {},
    }
    ledger_path.write_text(json.dumps(original), encoding="utf-8")
    namespace.update(
        FP_ORDERS_FILE=str(ledger_path),
        load_funpay_orders=lambda: json.loads(ledger_path.read_text(encoding="utf-8")),
        save_json=lambda path, data: Path(path).write_text(json.dumps(data), encoding="utf-8"),
        funpay_cold_start_blockers=funpay_cold_start_blockers,
    )

    namespace["funpay_cold_start_cmd"](make_admin_message("/fpcoldstart CONFIRM"))

    [backup] = list(tmp_path.glob("funpay_orders.json.backup_*.json"))
    archived = json.loads(backup.read_text(encoding="utf-8"))
    assert archived["orders"]["order-1"]["consumed_asset_ids"] == ["1001", "1002"]
    cleared = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert cleared["orders"] == {}
    assert cleared["terminal_order_keys"]["order-1"] == "completed"
    assert cleared["consumed_asset_ids"] == ["1001", "1002"]


def test_fpcoldstart_backup_preserves_owner_scoped_consumed_tombstones(tmp_path):
    import json
    from pathlib import Path

    namespace, _audit = make_funpay_admin_command_namespace()
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps({
        "orders": {"order-1": {
            "status": "completed",
            "reservation": None,
            "consumed_asset_ids": ["1001"],
            "consumed_steamid64": "76561197960265729",
        }},
        "refunds": {},
        "terminal_order_keys": {},
    }), encoding="utf-8")
    namespace.update(
        FP_ORDERS_FILE=str(ledger_path),
        load_funpay_orders=lambda: json.loads(ledger_path.read_text(encoding="utf-8")),
        save_json=lambda path, data: Path(path).write_text(json.dumps(data), encoding="utf-8"),
        funpay_cold_start_blockers=funpay_cold_start_blockers,
    )

    namespace["funpay_cold_start_cmd"](make_admin_message("/fpcoldstart CONFIRM"))

    cleared = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert cleared["consumed_asset_ids"] == ["1001"]
    assert cleared["consumed_asset_ids_by_steamid"] == {"76561197960265729": ["1001"]}


def test_record_consumed_asset_ids_persists_reservation_owner():
    namespace = load_funpay_admin_commands()
    order = {"consumed_asset_ids": ["99"], "consumed_steamid64": "76561197960265729"}

    recorded = namespace["record_consumed_asset_ids"](
        order,
        {"steamid64": "76561197960265729", "asset_ids": ["1001"]},
    )

    assert recorded is True
    assert order["consumed_asset_ids"] == ["99", "1001"]
    assert order["consumed_steamid64"] == "76561197960265729"


def test_fpcoldstart_backup_never_overwrites_existing_archive(tmp_path):
    from pathlib import Path

    source = tmp_path / "funpay_orders.json"
    source.write_bytes(b'{"orders":{"new":true}}')
    existing = tmp_path / "funpay_orders.json.backup_fixed.json"
    existing.write_bytes(b"older archive")
    namespace = load_funpay_admin_commands()

    created = namespace["_archive_funpay_ledger"](str(source), "fixed")

    assert existing.read_bytes() == b"older archive"
    assert Path(created).name == "funpay_orders.json.backup_fixed_1.json"
    assert Path(created).read_bytes() == source.read_bytes()


def test_fpcoldstart_backup_removes_partial_archive_when_source_is_unavailable(tmp_path):
    namespace = load_funpay_admin_commands()
    missing_source = tmp_path / "missing-orders.json"

    with pytest.raises(FileNotFoundError):
        namespace["_archive_funpay_ledger"](str(missing_source), "fixed")

    assert list(tmp_path.glob("*.backup_*.json")) == []


def test_fpcoldstart_refuses_to_drop_malformed_consumed_asset_tombstones(monkeypatch):
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, _audit = make_funpay_admin_command_namespace()
    ledger = {"orders": {"order-1": {
        "status": "completed",
        "reservation": None,
        "consumed_asset_ids": "1001",
    }}, "terminal_order_keys": {}}
    before = deepcopy(ledger)
    archive = Mock()
    save = Mock()
    notify = Mock()
    namespace["bot"].send_message = notify
    namespace.update(
        load_funpay_orders=lambda: ledger,
        save_json=save,
        funpay_cold_start_blockers=funpay_cold_start_blockers,
    )
    namespace["_archive_funpay_ledger"] = archive

    namespace["funpay_cold_start_cmd"](make_admin_message("/fpcoldstart CONFIRM"))

    assert ledger == before
    archive.assert_not_called()
    save.assert_not_called()
    assert "повреждён" in notify.call_args.args[1].lower()


def test_fpcoldstart_preserves_payment_and_refund_dedupe(monkeypatch):
    from copy import deepcopy
    from unittest.mock import Mock

    from funpay_orders import extract_order_number, payment_key

    node_id = "node-1"
    paid = "Покупатель оплатил заказ #ABC123: 1 сет Steam."
    paid_without_number = "Оплата получена: 1 сет Steam."
    completed_key = payment_key(node_id, paid)
    cancelled_key = payment_key(node_id, paid_without_number)
    previous_keys = {"fp-order-OLD123": "refunded"}
    refunds = {"REF123": {"node_id": node_id, "refunded_at": 1}}
    ledger = {
        "orders": {
            completed_key: {"status": "completed", "reservation": None},
            cancelled_key: {"status": "cancelled", "reservation": None},
        },
        "terminal_order_keys": previous_keys,
        "refunds": refunds,
    }
    original = deepcopy(ledger)
    archived = []
    admin, _ = make_funpay_admin_command_namespace()
    _, register_refund, flow = load_reserve_and_refund_functions()

    def save_ledger(path, data):
        nonlocal ledger
        assert path == "orders.json"
        ledger = deepcopy(data)

    def archive(*args):
        archived.append(deepcopy(ledger))
        return f"{args[0]}.backup_test.json"

    copy = Mock(side_effect=archive)
    save = Mock(side_effect=save_ledger)
    reserve = Mock()
    restore = Mock()
    admin["_archive_funpay_ledger"] = copy
    admin.update(
        funpay_cold_start_blockers=funpay_cold_start_blockers,
        load_funpay_orders=lambda: deepcopy(ledger),
        save_json=save,
    )
    flow.update(
        admin,
        register_payment=register_payment,
        extract_order_number=extract_order_number,
        payment_key=payment_key,
        reserve_funpay_order=reserve,
        restore_reservation_to_cache=restore,
    )

    admin["funpay_cold_start_cmd"](make_admin_message("/fpcoldstart CONFIRM"))

    assert archived == [original]
    assert ledger == {
        "orders": {},
        "terminal_order_keys": {**previous_keys, completed_key: "completed", cancelled_key: "cancelled"},
        "refunds": refunds,
    }
    after_clear = deepcopy(ledger)
    save.reset_mock()
    for text in (paid, paid_without_number, "Оплачен заказ #OLD123: 1 сет Steam."):
        assert flow["register_funpay_payment"](node_id, "buyer", text, 1, 1) == (None, False)
    for number in ("REF123", "OLD123"):
        assert register_refund(node_id, f"Возврат по заказу #{number}.") == ("duplicate", None)
    assert ledger == after_clear
    save.assert_not_called()
    reserve.assert_not_called()
    restore.assert_not_called()

    # A refund not previously recorded must not be mistaken for a replay.
    refund = "Возврат по заказу #ABC123."
    assert register_refund(node_id, refund) == ("unmatched", None)
    assert "ABC123" in ledger["refunds"]
    assert register_refund(node_id, refund) == ("duplicate", None)
    assert ledger["orders"] == {}
    restore.assert_not_called()


def test_count_sold_sets_uses_only_completed_orders():
    orders = {
        "completed": {"status": "completed", "sets_total": 3},
        "sent": {"status": "offer_sent", "sets_total": 5},
        "cancelled": {"status": "cancelled", "sets_total": 2},
        "refunded": {"status": "refunded", "sets_total": 4},
        "review": {"status": "refund_review", "sets_total": 6},
    }
    assert count_sold_sets(orders) == 3


@pytest.mark.parametrize("sets_total", [None, 0, -1, True, 1.5])
def test_count_sold_sets_fails_closed_on_malformed_completed_quantity(sets_total):
    with pytest.raises(ValueError, match="Invalid completed FunPay quantity"):
        count_sold_sets({"order-1": {"status": "completed", "sets_total": sets_total}})


def test_count_sold_sets_accepts_full_funpay_ledger():
    ledger = {
        "orders": {
            "a": {"status": "completed", "sets_total": 2},
            "b": {"status": "completed", "sets_total": 1},
        },
        "refunds": {},
    }
    assert count_sold_sets(ledger) == 3


def test_fprefundresolve_restores_only_after_live_asset_proof():
    import json
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    key = "fp-order-refund"
    record = {
        "key": key,
        "status": "refund_review",
        "reservation": {
            "asset_ids": ["123"],
            "asset_locations": [{"asset_id": "123", "game": "g", "card": "c"}],
            "steam_id": "76561198000000000",
        },
    }
    ledger = {"orders": {key: record}}
    saved = []
    restored = []
    proof = Mock(return_value=(True, "all assets found"))
    namespace.update({
        "load_funpay_orders": lambda: ledger,
        "save_json": lambda path, data: saved.append((path, data)),
        "_reservation_assets_present_on_steam": proof,
        "restore_reservation_to_cache": lambda reservation: restored.append(reservation) or True,
    })

    namespace["funpay_refund_resolve_cmd"](make_admin_message(f"/fprefundresolve {key} confirm"))

    assert record["status"] == "refunded"
    assert record["reservation"] is None
    assert restored
    assert saved
    assert json.loads(audit_logging.messages[0].split("FUNPAY_AUDIT ", 1)[1])["action"] == "fprefundresolve"

    state_after_first_resolution = dict(record)
    namespace["funpay_refund_resolve_cmd"](make_admin_message(f"/fprefundresolve {key} confirm"))
    assert record == state_after_first_resolution
    assert len(restored) == 1
    assert len(saved) == 1
    proof.assert_called_once()
    assert len(audit_logging.messages) == 1


def test_fprefundresolve_keeps_review_when_asset_proof_fails():
    namespace, audit_logging = make_funpay_admin_command_namespace()
    key = "fp-order-refund"
    reservation = {
        "asset_ids": ["123"],
        "asset_locations": [{"asset_id": "123", "game": "g", "card": "c"}],
        "steam_id": "76561198000000000",
    }
    record = {"key": key, "status": "refund_review", "reservation": reservation}
    ledger = {"orders": {key: record}}
    saved = []
    namespace.update({
        "load_funpay_orders": lambda: ledger,
        "save_json": lambda path, data: saved.append((path, data)),
        "_reservation_assets_present_on_steam": lambda value: (False, "missing asset"),
        "restore_reservation_to_cache": lambda value: (_ for _ in ()).throw(AssertionError("must not restore")),
    })

    namespace["funpay_refund_resolve_cmd"](make_admin_message(f"/fprefundresolve {key} confirm"))

    assert record["status"] == "refund_review"
    assert record["reservation"] == reservation
    assert not saved
    assert not audit_logging.messages


@pytest.mark.parametrize("failed_path", ("cache.json", "orders.json"))
def test_fprefundresolve_retry_after_cache_or_ledger_write_failure_is_idempotent(failed_path):
    import ast
    from copy import deepcopy
    from pathlib import Path
    from unittest.mock import Mock, call

    from funpay_orders import restore_reserved_assets

    namespace, audit_logging = make_funpay_admin_command_namespace()
    key = "synthetic-refund-order"
    reservation = {
        "asset_ids": ["123"],
        "asset_locations": [{"asset_id": "123", "game": "Game", "card": "Card"}],
    }
    persisted_orders = {"orders": {key: {
        "key": key,
        "status": "refund_review",
        "funpay_refunded": True,
        "reservation": reservation,
    }}, "refunds": {}, "terminal_order_keys": {}}
    persisted_cache = {"games": {"Game": {"Card": []}}, "total_cards": 0}
    initial_orders = deepcopy(persisted_orders)
    save_attempts = []
    failed_once = False

    def load_json(path, _default=None):
        return deepcopy(persisted_cache if path == "cache.json" else {"admin_id": 7})

    def save_json(path, data):
        nonlocal failed_once, persisted_orders, persisted_cache
        save_attempts.append(path)
        if path == failed_path and not failed_once:
            failed_once = True
            raise OSError(f"synthetic {path} write failure")
        if path == "cache.json":
            persisted_cache = deepcopy(data)
        elif path == "orders.json":
            persisted_orders = deepcopy(data)

    bot_source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    restore_function = next(
        node for node in ast.parse(bot_source).body
        if isinstance(node, ast.FunctionDef) and node.name == "restore_reservation_to_cache"
    )
    restore_namespace = {
        "delivery_lock": __import__("contextlib").nullcontext(),
        "CACHE_FILE": "cache.json",
        "load_json": load_json,
        "save_json": save_json,
        "restore_reserved_assets": restore_reserved_assets,
        "logging": Mock(),
    }
    exec(compile(ast.Module(body=[restore_function], type_ignores=[]), "bot.py", "exec"), restore_namespace)
    proof = Mock(return_value=(True, "all reserved assets present"))
    namespace.update(
        load_funpay_orders=lambda: deepcopy(persisted_orders),
        load_json=lambda *_args, **_kwargs: {"admin_id": 7},
        save_json=save_json,
        _reservation_assets_present_on_steam=proof,
        restore_reservation_to_cache=restore_namespace["restore_reservation_to_cache"],
    )
    command = namespace["funpay_refund_resolve_cmd"]
    message = make_admin_message(f"/fprefundresolve {key} confirm")

    with pytest.raises(OSError, match=f"synthetic {failed_path} write failure"):
        command(message)

    assert persisted_orders == initial_orders
    if failed_path == "cache.json":
        assert persisted_cache == {"games": {"Game": {"Card": []}}, "total_cards": 0}
    else:
        assert persisted_cache["games"]["Game"]["Card"] == ["123"]
    assert not audit_logging.messages

    command(message)

    assert persisted_orders["orders"][key]["status"] == "refunded"
    assert persisted_orders["orders"][key]["reservation"] is None
    assert persisted_cache["games"]["Game"]["Card"] == ["123"]
    assert persisted_cache["total_cards"] == 1
    assert persisted_cache["games"]["Game"]["Card"].count("123") == 1
    proof.assert_has_calls([call(reservation), call(reservation)])
    expected_attempts = (
        ["cache.json", "cache.json", "orders.json"]
        if failed_path == "cache.json"
        else ["cache.json", "orders.json", "cache.json", "orders.json"]
    )
    assert save_attempts == expected_attempts
    assert len(audit_logging.messages) == 1


@pytest.mark.parametrize(
    "handler_name,data",
    [
        ("funpay_order_card_callback", "fporder:order-1"),
        ("funpay_order_steam_callback", "fporder_steam:order-1"),
        ("funpay_dashboard_callback", "fpdash_refresh"),
        ("handle_funpay_order_selection", "fporderselect:token:0"),
    ],
)
@pytest.mark.parametrize("invalid_context", ("group", "missing_sender"))
def test_funpay_callbacks_require_admin_in_private_chat(handler_name, data, invalid_context):
    import ast
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == handler_name
    )
    function.decorator_list = []
    answer = Mock()
    namespace = {
        "load_json": lambda *_args, **_kwargs: {"admin_id": 42},
        "DB_FILE": "db.json",
        "bot": SimpleNamespace(answer_callback_query=answer),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    chat_type = "group" if invalid_context == "group" else "private"
    sender = None if invalid_context == "missing_sender" else SimpleNamespace(id=42)
    callback = SimpleNamespace(
        id="callback-id",
        data=data,
        message=SimpleNamespace(
            chat=SimpleNamespace(id=42, type=chat_type),
            message_id=7,
        ),
        from_user=sender,
    )

    namespace[handler_name](callback)

    answer.assert_called_once()


@pytest.mark.parametrize("invalid_context", ("group", "missing_sender"))
def test_steam_account_callback_rejects_non_admin_context(invalid_context):
    import ast
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "steam_account_callback"
    )
    function.decorator_list = []
    load_accounts = Mock(side_effect=AssertionError("Unauthorized callback must not load profiles"))
    save = Mock(side_effect=AssertionError("Unauthorized callback must not change selection"))
    namespace = {
        "load_json": lambda *_args, **_kwargs: {"admin_id": 42},
        "DB_FILE": "db.json",
        "загрузить_аккаунты": load_accounts,
        "выбрать_аккаунт": Mock(),
        "save_json": save,
        "STEAM_ACCOUNTS_FILE": "accounts.json",
        "STEAM_SELECTION_FILE": "selection.json",
        "time": SimpleNamespace(time=Mock()),
        "bot": SimpleNamespace(answer_callback_query=Mock(), send_message=Mock()),
        "logging": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    sender = None if invalid_context == "missing_sender" else SimpleNamespace(id=42)
    chat_type = "group" if invalid_context == "group" else "private"
    callback = SimpleNamespace(
        id="callback-id",
        data="steamaccount:profile",
        from_user=sender,
        message=SimpleNamespace(chat=SimpleNamespace(id=42, type=chat_type)),
    )

    namespace["steam_account_callback"](callback)

    load_accounts.assert_not_called()
    save.assert_not_called()


def test_funpay_order_selection_callback_token_is_consumed_once():
    import ast
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "handle_funpay_order_selection"
    )
    function.decorator_list = []
    token = "single-use-token"
    pending = {
        token: {
            "admin_id": 42,
            "created_at": 1000,
            "node_id": "12345",
            "trade_url": "https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
            "input_kind": "chat_trade_url",
            "order_keys": ["order-1"],
        }
    }
    record_input = Mock(return_value=({"key": "order-1"}, "duplicate", ""))
    namespace = {
        "DB_FILE": "db.json",
        "load_json": lambda *_args, **_kwargs: {"admin_id": 42},
        "pending_funpay_input_selections": pending,
        "time": SimpleNamespace(time=lambda: 1001),
        "extract_steam_trade_url": lambda value: value,
        "record_funpay_buyer_input": record_input,
        "_report_funpay_input_result": Mock(),
        "logging": Mock(),
        "bot": SimpleNamespace(answer_callback_query=Mock(), send_message=Mock()),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    callback = SimpleNamespace(
        id="callback-id",
        data=f"fporderselect:{token}:0",
        from_user=SimpleNamespace(id=42),
        message=SimpleNamespace(chat=SimpleNamespace(id=42, type="private")),
    )

    namespace["handle_funpay_order_selection"](callback)
    namespace["handle_funpay_order_selection"](callback)

    assert token not in pending
    record_input.assert_called_once_with(
        "12345",
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=synthetic",
        "chat_trade_url",
        selected_order_key="order-1",
    )


@pytest.mark.parametrize(
    "invalid_context,data",
    [
        ("group", "fpreply_12345"),
        ("missing_sender", "fpreply_12345"),
        ("malformed_target", "fpreply_not-a-node"),
    ],
)
def test_funpay_reply_callback_rejects_invalid_context_or_target(invalid_context, data):
    import ast
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "callback_fp_reply"
    )
    function.decorator_list = []
    answer = Mock()
    send_message = Mock()
    active_targets = {}
    namespace = {
        "load_json": lambda *_args, **_kwargs: {"admin_id": 42},
        "DB_FILE": "db.json",
        "active_reply_target": active_targets,
        "bot": SimpleNamespace(answer_callback_query=answer, send_message=send_message),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    chat_type = "group" if invalid_context == "group" else "private"
    sender = None if invalid_context == "missing_sender" else SimpleNamespace(id=42)
    callback = SimpleNamespace(
        id="callback-id",
        data=data,
        message=SimpleNamespace(chat=SimpleNamespace(id=42, type=chat_type)),
        from_user=sender,
    )

    namespace["callback_fp_reply"](callback)

    assert active_targets == {}
    send_message.assert_not_called()
    answer.assert_called_once()
