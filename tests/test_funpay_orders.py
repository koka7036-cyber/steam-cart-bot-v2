"""Regression tests for safe FunPay order matching."""
import pytest

from funpay_orders import (decode_text_attachment, download_text_attachment, extract_chat_message_fragments, extract_last_chat_message_fragment, extract_last_customer_message_fragment, extract_steam_trade_url, extract_text_attachment_href, filter_reserved_assets, count_sold_sets, find_open_order_for_chat, funpay_cold_start_blockers, funpay_input_signature, inventory_cache_freshness_error, is_funpay_system_message, mark_input_received, register_payment, voucher_redemption_block_reason, voucher_reset_block_reason)
from order_parser import detect_order_sets_and_quantity, is_funpay_refund_notification, is_paid_order_notification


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


@pytest.mark.parametrize("damaged", [None, [], "invalid"])
def test_payment_registration_rejects_damaged_existing_record(damaged):
    orders = {"fp-order-123456": damaged}

    with pytest.raises(ValueError, match="order record"):
        register_payment(
            orders, node_id="123", buyer="Buyer", text="Заказ #123456 оплачен",
            sets_per_item=1, quantity=1,
        )

    assert orders == {"fp-order-123456": damaged}


def test_payment_registration_rejects_empty_existing_record():
    orders = {"fp-order-123456": {}}

    with pytest.raises(ValueError, match="order record"):
        register_payment(
            orders, node_id="123", buyer="Buyer", text="Заказ #123456 оплачен",
            sets_per_item=1, quantity=1,
        )

    assert orders == {"fp-order-123456": {}}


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


def test_filter_reserved_assets_excludes_pending_and_uncertain_offers():
    cache = {
        "total_cards": 4,
        "games": {
            "Game": {
                "Card A": ["1", "2"],
                "Card B": ["3", "4"],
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
    }
    filtered = filter_reserved_assets(cache, orders, {})
    assert filtered["games"]["Game"]["Card A"] == ["2"]
    assert filtered["games"]["Game"]["Card B"] == ["4"]
    assert filtered["total_cards"] == 2
    assert cache["games"]["Game"]["Card A"] == ["1", "2"]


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
        def get(self, request_url, timeout, stream):
            assert request_url == "https://funpay.com/file/12345"
            assert timeout == 10 and stream is True
            return Response()

    text = download_text_attachment(Session(), "https://funpay.com/file/12345")
    assert extract_steam_trade_url(text) == url


def test_download_text_attachment_rejects_redirect_to_external_host():
    import pytest
    from funpay_orders import download_text_attachment

    class Response:
        url = "https://example.com/steal.txt"
        headers = {"Content-Type": "text/plain"}

        def raise_for_status(self):
            pass

        def close(self):
            pass

    class Session:
        def get(self, *args, **kwargs):
            return Response()

    with pytest.raises(ValueError, match="недоверенный"):
        download_text_attachment(Session(), "https://funpay.com/file/12345")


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
    assert "OLD_SECRET" not in repr(result)



def load_send_trade_offer_function():
    import ast
    import json
    import random
    import time
    import urllib.parse
    from pathlib import Path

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
        "random": random,
        "time": time,
        "urllib": urllib,
        "requests": FakeRequests,
        "STEAM_LOGIN": "test-login",
        "extract_steam_trade_url": lambda value: value,
        "get_steam_session": lambda: ("test-session", None),
        "проверить_доступность_asf": lambda: (True, "ok"),
        "получить_код_2фа_asf": lambda имя: (True, "A1B2C"),
        "подтвердить_2фа_asf": lambda имя: (True, "ok"),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    return namespace["send_trade_offer"], namespace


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


def test_send_trade_offer_with_explicit_steam_error_is_definite_failure(monkeypatch):
    send_trade_offer, namespace = load_send_trade_offer_function()

    class Response:
        status_code = 200

        def json(self):
            return {"strError": "Trade URL is invalid"}

    monkeypatch.setattr(namespace["requests"], "post", lambda *args, **kwargs: Response())

    outcome, message, offer_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=12345678&token=ABCDEF12",
        ["12345"],
        "FunPay-123",
    )

    assert outcome == "failed"
    assert "Trade URL is invalid" in message
    assert offer_id is None


@pytest.mark.parametrize(
    "payload",
    [None, [], {"success": True}, {"tradeofferid": None}, {"tradeofferid": ""},
     {"tradeofferid": "  "}, {"tradeofferid": []}, {"tradeofferid": {}},
     {"tradeofferid": True}, {"strError": ["unexpected"]}],
)
def test_send_trade_offer_ambiguous_success_is_unknown(monkeypatch, payload):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    response = Mock(status_code=200)
    response.json.return_value = payload
    post = Mock(return_value=response)
    confirmation = Mock()
    monkeypatch.setattr(namespace["requests"], "post", post)
    namespace["подтвердить_2фа_asf"] = confirmation

    result = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test",
        ["12345"], "test",
    )

    assert result[0] == "unknown"
    assert result[2] is None
    post.assert_called_once()
    confirmation.assert_not_called()


@pytest.mark.parametrize("failure", ["invalid_json", "timeout"])
def test_send_trade_offer_ambiguous_exception_is_unknown(monkeypatch, failure):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    response = Mock(status_code=200)
    response.json.side_effect = ValueError("invalid JSON")
    post = Mock(return_value=response)
    if failure == "timeout":
        post.side_effect = namespace["requests"].RequestException("timeout")
    monkeypatch.setattr(namespace["requests"], "post", post)

    result = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test",
        ["12345"], "test",
    )

    assert result[0] == "unknown"
    assert result[2] is None
    post.assert_called_once()


@pytest.mark.parametrize("offer_id", ["12345", 12345, 1, "1", "0001"])
def test_send_trade_offer_valid_id_still_succeeds(monkeypatch, offer_id):
    from types import SimpleNamespace
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    response = Mock(status_code=200)
    response.json.return_value = {"tradeofferid": offer_id}
    post = Mock(return_value=response)
    confirmation = Mock(return_value=(True, "ok"))
    monkeypatch.setattr(namespace["requests"], "post", post)
    namespace.update(time=SimpleNamespace(sleep=Mock()), подтвердить_2фа_asf=confirmation)

    outcome, _message, actual_id = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test",
        ["12345"], "test",
    )

    assert (outcome, actual_id) == ("sent", str(offer_id))
    post.assert_called_once()
    confirmation.assert_called_once()


@pytest.mark.parametrize(
    "offer_id",
    [0, -1, 1.0, -1.0, True, False, None, "", " ", " 1", "1 ",
     "1 2", "0", "000", "٠", "١٢", "²", "1٢", "-1", "+1", "1.0", "abc", [], {}],
)
def test_send_trade_offer_invalid_id_is_unknown(monkeypatch, offer_id):
    from unittest.mock import Mock

    send_trade_offer, namespace = load_send_trade_offer_function()
    response = Mock(status_code=200)
    response.json.return_value = {"tradeofferid": offer_id}
    post = Mock(return_value=response)
    confirmation = Mock()
    monkeypatch.setattr(namespace["requests"], "post", post)
    namespace["подтвердить_2фа_asf"] = confirmation

    result = send_trade_offer(
        "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test",
        ["12345"], "test",
    )

    assert result[0] == "unknown"
    assert result[2] is None
    post.assert_called_once()
    confirmation.assert_not_called()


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
            "record_funpay_buyer_input",
        }
    }
    namespace = {
        "time": __import__("time"),
        "delivery_lock": __import__("contextlib").nullcontext(),
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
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


@pytest.mark.parametrize(
    "unexpected,payload",
    [(False, None), (True, None)]
    + [(False, {"tradeofferid": value}) for value in
       (0, -1, 1.0, True, False, None, "", " ", " 1", "0", "-1", "abc", "١٢", "²", [], {})],
)
def test_funpay_ambiguous_response_blocks_repeat_post(monkeypatch, unexpected, payload):
    import logging
    from copy import deepcopy
    from threading import Lock
    from unittest.mock import Mock

    send_trade_offer, steam = load_send_trade_offer_function()
    response = Mock(status_code=200)
    response.json.return_value = payload
    post = Mock(return_value=response)
    monkeypatch.setattr(steam["requests"], "post", post)
    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["123"], "asset_locations": [{"asset_id": "123"}]}
    files = {"orders.json": {"orders": {key: {
        "key": key, "node_id": "node-1", "status": "reserved", "reservation": reservation,
    }}}}
    audit = Mock()

    def send(*args):
        result = send_trade_offer(*args)
        if unexpected:
            return "unexpected", result[1], result[2]
        return result

    namespace.update(
        funpay_orders_lock=Lock(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(files["orders.json"]),
        save_json=lambda path, data: files.update({path: deepcopy(data)}),
        log_funpay_audit=audit,
        logging=logging,
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
    )
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test"
    process = namespace["record_funpay_buyer_input"]

    record, outcome, _ = process("node-1", url, "chat", selected_order_key=key)
    assert outcome == "delivery_uncertain"
    assert record["reservation"] == reservation
    assert files["orders.json"]["orders"][key]["reservation"] == reservation
    assert audit.call_args.args[5] == "steam_result_uncertain"

    record, outcome, _ = process("node-1", url, "chat", selected_order_key=key)
    assert outcome == "uncertain"
    assert record["reservation"] == reservation
    post.assert_called_once()


@pytest.mark.parametrize(
    "payload, confirmation, expected",
    [({"strError": "rejected"}, True, "retry_required"),
     ({"tradeofferid": "456"}, True, "offer_sent"),
     ({"tradeofferid": "456"}, False, "offer_pending_confirmation")],
)
def test_funpay_definite_steam_results_keep_existing_states(monkeypatch, payload, confirmation, expected):
    from copy import deepcopy
    from threading import Lock
    from types import SimpleNamespace
    from unittest.mock import Mock

    send_trade_offer, steam = load_send_trade_offer_function()
    response = Mock(status_code=200)
    response.json.return_value = payload
    post = Mock(return_value=response)
    monkeypatch.setattr(steam["requests"], "post", post)
    steam.update(
        time=SimpleNamespace(sleep=Mock()),
        подтвердить_2фа_asf=Mock(return_value=(confirmation, "test")),
    )
    _, _, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["123"]}
    files = {"orders.json": {"orders": {key: {
        "key": key, "node_id": "node-1", "status": "reserved", "reservation": reservation,
    }}}}
    namespace.update(
        funpay_orders_lock=Lock(),
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(files["orders.json"]),
        save_json=lambda path, data: files.update({path: deepcopy(data)}),
        log_funpay_audit=Mock(),
        extract_steam_trade_url=extract_steam_trade_url,
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send_trade_offer,
    )

    record, outcome, _ = namespace["record_funpay_buyer_input"](
        "node-1", "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test",
        "chat", selected_order_key=key,
    )

    assert outcome == expected
    assert record["reservation"] == reservation
    assert record.get("steam_trade_offer_id") == ("456" if expected != "retry_required" else None)
    post.assert_called_once()


def test_funpay_recovers_after_offer_id_save_fails_before_replace(tmp_path, monkeypatch):
    import ast
    import json
    import logging
    import os
    import tempfile
    from pathlib import Path
    from threading import Lock
    from types import SimpleNamespace
    from unittest.mock import Mock

    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["123"], "asset_locations": [{"asset_id": "123"}]}
    ledger_path = tmp_path / "funpay_orders.json"
    ledger_path.write_text(json.dumps({"orders": {key: {
        "key": key, "node_id": "node-1", "status": "reserved", "reservation": reservation,
    }}}), encoding="utf-8")
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test"
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    functions = [
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"save_json", "load_funpay_orders", "recover_interrupted_funpay_deliveries"}
    ]

    def post_offer(*_args, **_kwargs):
        stored = json.loads(ledger_path.read_text(encoding="utf-8"))["orders"][key]
        assert stored["status"] == "sending"
        assert stored["reservation"] == reservation
        assert "steam_trade_offer_id" not in stored
        response = Mock(status_code=200)
        response.json.return_value = {"tradeofferid": "456"}
        return response

    send_trade_offer, steam = load_send_trade_offer_function()
    post = Mock(side_effect=post_offer)
    confirmation = Mock(return_value=(True, "ok"))
    monkeypatch.setattr(steam["requests"], "post", post)
    steam.update(time=SimpleNamespace(sleep=Mock()), подтвердить_2фа_asf=confirmation)

    def replace_before_failure(source_path, target_path):
        candidate = json.loads(Path(source_path).read_text(encoding="utf-8"))["orders"][key]
        if candidate.get("steam_trade_offer_id") == "456":
            assert candidate["status"] == "offer_sent"
            raise OSError("synthetic failure before atomic replace")
        os.replace(source_path, target_path)

    replace = Mock(side_effect=replace_before_failure)

    def make_process(replace_file):
        _, _, namespace = load_reserve_and_refund_functions()
        namespace.update(
            os=SimpleNamespace(
                path=os.path, fdopen=os.fdopen, fsync=os.fsync, unlink=os.unlink, replace=replace_file,
            ),
            json=json,
            tempfile=tempfile,
            logging=logging,
            funpay_orders_lock=Lock(),
            FP_ORDERS_FILE=str(ledger_path),
            DB_FILE="synthetic-vouchers",
            load_json=Mock(return_value={"vouchers": {}}),
            bot=Mock(),
            log_funpay_audit=Mock(),
            extract_steam_trade_url=extract_steam_trade_url,
            get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
            оценить_реальную_выдачу=Mock(return_value=(
                SimpleNamespace(решение=SimpleNamespace(value="разрешить")), None,
            )),
            send_trade_offer=send_trade_offer,
        )
        exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)
        return namespace

    process = make_process(replace)
    with pytest.raises(OSError, match="synthetic failure before atomic replace"):
        process["record_funpay_buyer_input"]("node-1", url, "chat", selected_order_key=key)

    assert replace.call_count == 2
    confirmation.assert_called_once()
    stored = json.loads(ledger_path.read_text(encoding="utf-8"))["orders"][key]
    assert stored["status"] == "sending"
    assert stored["reservation"] == reservation
    assert "steam_trade_offer_id" not in stored

    restarted = make_process(os.replace)
    assert restarted["load_funpay_orders"]()["orders"][key] == stored
    restarted["recover_interrupted_funpay_deliveries"]()
    stored = restarted["load_funpay_orders"]()["orders"][key]
    assert stored["status"] == "delivery_uncertain"
    assert stored["reservation"] == reservation
    assert "steam_trade_offer_id" not in stored

    record, outcome, _ = restarted["record_funpay_buyer_input"](
        "node-1", url, "chat", selected_order_key=key,
    )
    assert outcome == "uncertain"
    assert record["status"] == "delivery_uncertain"
    assert restarted["load_funpay_orders"]()["orders"][key] == stored
    post.assert_called_once()
    restarted["оценить_реальную_выдачу"].assert_not_called()


@pytest.mark.parametrize("payload", [[], {"tradeofferid": 0}, {"tradeofferid": 1.0}])
def test_pin_ambiguous_response_preserves_reservation_and_blocks_repeat(monkeypatch, payload):
    import ast
    from copy import deepcopy
    from pathlib import Path
    from threading import Lock
    from unittest.mock import Mock

    send_trade_offer, steam = load_send_trade_offer_function()
    response = Mock(status_code=200)
    response.json.return_value = payload
    post = Mock(return_value=response)
    monkeypatch.setattr(steam["requests"], "post", post)
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    functions = [
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"execute_delivery", "_execute_delivery_locked"}
    ]
    files = {"db.json": {"vouchers": {"PIN": {"sets": 1}}}}
    namespace = {
        "delivery_lock": Lock(),
        "DB_FILE": "db.json",
        "load_json": lambda path, _default: deepcopy(files[path]),
        "save_json": lambda path, data: files.update({path: deepcopy(data)}),
        "voucher_redemption_block_reason": voucher_redemption_block_reason,
        "bot": Mock(),
        "pick_cards_for_sets": Mock(return_value=(["123"], ({}, [], {}), None)),
        "pending_customer_codes": {},
        "send_trade_offer": send_trade_offer,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)
    url = "https://steamcommunity.com/tradeoffer/new/?partner=123&token=test"
    execute = namespace["execute_delivery"]

    assert execute(1, "PIN", url, {}) is False
    voucher = files["db.json"]["vouchers"]["PIN"]
    assert voucher["delivery_state"] == "uncertain"
    assert voucher["reserved_asset_ids"] == ["123"]
    assert not voucher.get("used")
    assert execute(1, "PIN", url, {}) is False
    assert files["db.json"]["vouchers"]["PIN"] == voucher
    post.assert_called_once()
    namespace["pick_cards_for_sets"].assert_called_once()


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
    assert len(restored) == 1
    restored_reservation = restored[0]
    assert restored_reservation["asset_ids"] == ["asset-1"]
    assert restored_reservation["asset_locations"] == {"asset-1": "cache"}
    assert restored_reservation["picked_games"] == [{"game": "Game A"}]
    assert isinstance(restored_reservation["created_at"], int)
    assert any(path == "orders.json" for path, _data in saved)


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

    def send_trade_offer(*_args):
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
    assert "last_delivery_message" not in record
    assert files["cache.json"] == cache_before
    restore.assert_not_called()
    audit.assert_called_once_with(
        key, "refund", "sending", "register_refund", "manual_review", "unsafe_refund_state",
    )


@pytest.mark.parametrize("change", ["refund", "refunded", "missing", "newer", "flag", "unchanged"])
def test_funpay_risk_rejection_preserves_concurrent_order_state(change):
    import logging
    from copy import deepcopy
    from threading import Lock
    from types import SimpleNamespace
    from unittest.mock import Mock

    _, register_refund, namespace = load_reserve_and_refund_functions()
    key = "fp-order-ABC123"
    reservation = {"asset_ids": ["123"], "asset_locations": [{"asset_id": "123"}]}
    files = {"orders.json": {"orders": {key: {
        "key": key, "node_id": "node-1", "status": "reserved", "reservation": reservation,
    }}}}
    lock = Lock()
    send = Mock()
    restore = Mock()
    risk_snapshot = None

    def save_json(path, data):
        assert lock.locked()
        files[path] = deepcopy(data)

    def reject_risk(*_args, **_kwargs):
        nonlocal risk_snapshot
        assert not lock.locked()
        assert files["orders.json"]["orders"][key]["status"] == "sending"
        if change == "refund":
            result, _ = register_refund("node-1", "Возврат по заказу #ABC123.")
            assert result == "manual_review"
        else:
            with lock:
                if change == "missing":
                    del files["orders.json"]["orders"][key]
                elif change == "newer":
                    files["orders.json"]["orders"][key]["status"] = "delivery_uncertain"
                elif change == "flag":
                    files["orders.json"]["orders"][key]["funpay_refunded"] = True
                elif change == "refunded":
                    files["orders.json"]["orders"][key]["status"] = "refunded"
        risk_snapshot = deepcopy(files["orders.json"])
        return SimpleNamespace(
            решение=SimpleNamespace(value="остановить"), причина="test",
        ), None

    namespace.update(
        funpay_orders_lock=lock,
        FP_ORDERS_FILE="orders.json",
        load_funpay_orders=lambda: deepcopy(files["orders.json"]),
        save_json=save_json,
        restore_reservation_to_cache=restore,
        log_funpay_audit=Mock(),
        logging=logging,
        extract_order_number=lambda _text: "ABC123",
        extract_steam_trade_url=lambda _text: "synthetic-url",
        get_funpay_delivery_policy=lambda: {"allow_chat_trade_url": True, "auto_delivery": True},
        send_trade_offer=send,
        оценить_реальную_выдачу=reject_risk,
    )

    record, result, detail = namespace["record_funpay_buyer_input"](
        "node-1", "synthetic-url", "chat_trade_url", selected_order_key=key,
    )

    send.assert_not_called()
    restore.assert_not_called()
    if change == "unchanged":
        assert result == "blocked_risk"
        assert record["status"] == "reserved"
        assert record["reservation"] == reservation
    else:
        assert files["orders.json"] == risk_snapshot
        if change == "missing":
            assert record is None
            assert result == "uncertain"
        else:
            assert record == files["orders.json"]["orders"][key]
            assert record["reservation"] == reservation
            if change == "refund":
                assert result == "refunded"
                assert record["status"] == "refund_review"
                assert record["funpay_refunded"] is True
            elif change == "flag":
                assert result == "uncertain"
                assert "ручн" in detail
                assert record["status"] == "sending"
                assert record["funpay_refunded"] is True
            elif change == "refunded":
                assert result == "refunded"
                assert record["status"] == "refunded"
            else:
                assert result == "uncertain"
                assert record["status"] == "delivery_uncertain"


def test_funpay_uncertain_input_result_reports_manual_check():
    import ast
    import pathlib
    from types import SimpleNamespace
    from unittest.mock import Mock

    source = (pathlib.Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_report_funpay_input_result"
    )
    send_message = Mock()
    namespace = {"bot": SimpleNamespace(send_message=send_message)}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    namespace["_report_funpay_input_result"](
        7, "node-1", {"key": "fp-order-ABC123"}, "uncertain",
        "Требуется ручная проверка.", "chat_trade_url",
    )

    send_message.assert_called_once()
    assert "ручная проверка" in send_message.call_args.args[1]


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
        "funpay_cold_start_cmd",
        "funpay_offer_resolve_cmd",
        "funpay_release_cmd",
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

    log_funpay_audit, audit_logging = load_funpay_audit_function()
    namespace = load_funpay_admin_commands()
    namespace.update(
        {
            "DB_FILE": "db.json",
            "FP_ORDERS_FILE": "orders.json",
            "bot": SimpleNamespace(send_message=lambda *args, **kwargs: None),
            "funpay_orders_lock": contextlib.nullcontext(),
            "html": html,
            "load_json": lambda *args, **kwargs: {"admin_id": 7},
            "load_funpay_orders": lambda: {"orders": {}},
            "log_funpay_audit": log_funpay_audit,
            "logging": SimpleNamespace(warning=lambda *args, **kwargs: None),
            "save_json": lambda *args, **kwargs: None,
            "time": time,
        }
    )
    return namespace, audit_logging


def make_admin_message(text):
    from types import SimpleNamespace

    return SimpleNamespace(
        chat=SimpleNamespace(id=7),
        from_user=SimpleNamespace(id=7),
        text=text,
    )


def test_fpofferresolve_audits_success_without_logging_user_input_or_secrets():
    import json

    namespace, audit_logging = make_funpay_admin_command_namespace()
    trade_url = (
        "https://steamcommunity.com/tradeoffer/new/"
        "?partner=123456&token=TRADE_SECRET"
    )
    record = {
        "status": "delivery_uncertain",
        "reservation": None,
        "golden_key": "GOLDEN_SECRET",
        "telegram_token": "TELEGRAM_SECRET",
        "steam_session": "STEAM_SESSION_SECRET",
        "steam_trade_offer_id": "STEAM_CREDENTIAL",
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
        make_admin_message(f"/fpofferresolve {trade_url} STEAM_CREDENTIAL accepted")
    )

    assert record["status"] == "completed"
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
        "STEAM_CREDENTIAL",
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
        message = make_admin_message(f"/fpofferresolve {key} test-offer-id returned")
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

    namespace["funpay_offer_resolve_cmd"](
        make_admin_message(f"/fpofferresolve order-1 123 {resolution}")
    )

    assert ledger == before
    restore.assert_not_called()
    save.assert_not_called()
    assert not audit_logging.messages
    send_offer.assert_not_called()
    reply.assert_called_once()
    assert reply.call_args.args[0] == 7
    assert "отправка Steam ещё не завершена" in reply.call_args.args[1]


def test_fpofferresolve_rejection_or_replay_does_not_change_state_or_audit():
    from copy import deepcopy
    from unittest.mock import Mock

    for args, status, replay in (
        ("order-1", "offer_sent", False),
        ("order-1 invalid", "offer_sent", False),
        ("order-1 accepted", "offer_sent", False),
        ("order-1 returned", "offer_sent", False),
        ("order-1 123 invalid", "offer_sent", False),
        ("unknown-order 123 returned", "offer_sent", False),
        ("order-1 123 returned", "reserved", False),
        ("order-1 123 accepted", "offer_sent", True),
        ("order-1 123 returned", "offer_sent", True),
    ):
        namespace, audit_logging = make_funpay_admin_command_namespace()
        ledger = {"orders": {"order-1": {
            "status": status,
            "steam_trade_offer_id": "123",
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


@pytest.mark.parametrize("old_resolution", ("accepted", "returned"))
def test_fpofferresolve_rejects_old_offer_after_new_offer(old_resolution):
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    reservation = {
        "asset_ids": ["123"],
        "asset_locations": [{"asset_id": "123", "game": "test-game", "card": "test-card"}],
    }
    record = {"status": "offer_sent", "reservation": reservation, "steam_trade_offer_id": "111"}
    ledger = {"orders": {"order-1": record}}
    restore, save, notify = Mock(return_value=True), Mock(), Mock()
    namespace["bot"].send_message = notify
    namespace.update(load_funpay_orders=lambda: ledger, restore_reservation_to_cache=restore, save_json=save)
    command = namespace["funpay_offer_resolve_cmd"]
    command(make_admin_message("/fpofferresolve order-1 111 returned"))
    assert record["status"] == "retry_required"
    restore.assert_called_once_with(reservation)

    new_reservation = {
        "asset_ids": ["456"],
        "asset_locations": [{"asset_id": "456", "game": "test-game", "card": "test-card"}],
    }
    record.update(status="offer_sent", reservation=new_reservation, steam_trade_offer_id="222")
    before = deepcopy(ledger)
    audit_before = audit_logging.messages.copy()
    restore.reset_mock()
    save.reset_mock()
    notify.reset_mock()

    command(make_admin_message(f"/fpofferresolve order-1 111 {old_resolution}"))

    assert ledger == before
    restore.assert_not_called()
    save.assert_not_called()
    assert audit_logging.messages == audit_before
    assert "не совпадает" in notify.call_args.args[1]


@pytest.mark.parametrize("stored_offer_id", (None, ""))
@pytest.mark.parametrize("resolution", ("accepted", "returned"))
def test_fpofferresolve_rejects_order_without_saved_offer_id(stored_offer_id, resolution):
    from copy import deepcopy
    from unittest.mock import Mock

    namespace, audit_logging = make_funpay_admin_command_namespace()
    record = {
        "status": "delivery_uncertain", "steam_trade_offer_id": stored_offer_id,
        "reservation": {"asset_ids": ["123"], "asset_locations": [{"asset_id": "123"}]},
    }
    ledger = {"orders": {"order-1": record}}
    before = deepcopy(ledger)
    restore, save, notify = Mock(), Mock(), Mock()
    namespace["bot"].send_message = notify
    namespace.update(load_funpay_orders=lambda: ledger, restore_reservation_to_cache=restore, save_json=save)

    namespace["funpay_offer_resolve_cmd"](make_admin_message(f"/fpofferresolve order-1 111 {resolution}"))

    assert ledger == before
    restore.assert_not_called()
    save.assert_not_called()
    assert not audit_logging.messages
    assert "не сохранён" in notify.call_args.args[1]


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


def test_blocked_fprelease_does_not_emit_success_audit():
    namespace, audit_logging = make_funpay_admin_command_namespace()
    record = {"status": "delivery_uncertain", "reservation": None}
    ledger = {"orders": {"order-1": record}}
    saved = []
    namespace.update(
        {
            "load_funpay_orders": lambda: ledger,
            "save_json": lambda path, data: saved.append((path, data)),
        }
    )

    namespace["funpay_release_cmd"](make_admin_message("/fprelease order-1"))

    assert record["status"] == "delivery_uncertain"
    assert not saved
    assert not audit_logging.messages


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
            "orders": {key: {"status": "delivery_uncertain", "reservation": reservation}}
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


def test_fpcoldstart_audits_only_after_archive_and_clear(monkeypatch):
    import json
    import shutil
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

        copy = Mock(side_effect=archive)

        def save_ledger(path, data):
            copy.assert_called_once()
            assert not audit_logging.messages
            if outcome == "save_error":
                raise OSError("test save failure")
            ledger.update(data)

        save = Mock(side_effect=save_ledger)
        monkeypatch.setattr(shutil, "copy2", copy)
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


def test_fpcoldstart_preserves_payment_and_refund_dedupe(monkeypatch):
    import shutil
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

    copy = Mock(side_effect=lambda *_args: archived.append(deepcopy(ledger)))
    save = Mock(side_effect=save_ledger)
    reserve = Mock()
    restore = Mock()
    monkeypatch.setattr(shutil, "copy2", copy)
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
        "bad": {"status": "completed", "sets_total": -1},
        "bool": {"status": "completed", "sets_total": True},
    }
    assert count_sold_sets(orders) == 3


def test_count_sold_sets_accepts_full_funpay_ledger():
    ledger = {
        "orders": {
            "a": {"status": "completed", "sets_total": 2},
            "b": {"status": "completed", "sets_total": 1},
        },
        "refunds": {},
    }
    assert count_sold_sets(ledger) == 3
