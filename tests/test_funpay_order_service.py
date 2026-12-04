import services.funpay_order_service as order_service
from services.funpay_order_service import карточка_заказа


def test_order_card_escapes_user_controlled_fields():
    text = карточка_заказа({"key": "x", "buyer": "<buyer>", "sets_total": 1, "reservation": {"asset_ids": ["1"]}, "notes": ["<note>"]})
    assert "&lt;buyer&gt;" in text
    assert "&lt;note&gt;" in text
    assert "Steam partner из Trade URL" in text
    assert "Независимо подтверждённый Steam ID: <b>не задан</b>" in text


def test_order_card_displays_independent_expected_steam_id_separately():
    text = карточка_заказа({"steam_trade_partner_id": "123", "expected_steam_partner_id": "456"})
    assert "Steam partner из Trade URL: <b>123</b>" in text
    assert "Независимо подтверждённый Steam ID: <b>456</b>" in text


def test_order_card_bounds_long_untrusted_fields_and_rejects_invalid_count():
    text = карточка_заказа({
        "funpay_order_number": "<order>" * 2000,
        "buyer": "<buyer>" * 2000,
        "sets_total": True,
        "status": "<status>" * 2000,
        "steam_trade_offer_id": "<offer>" * 2000,
        "steam_trade_partner_id": "<partner>" * 2000,
        "expected_steam_partner_id": "<expected>" * 2000,
        "manual_review_reason": "<reason>" * 2000,
        "reservation": {"asset_ids": ["1"]},
        "notes": ["<note>" * 2000],
    })

    assert len(text) <= 3500
    assert "<buyer>" not in text
    assert "&lt;buyer&gt;" in text
    assert "Наборов: <b>?</b>" in text


def test_funpay_dashboard_renderer_escapes_fields_and_distinguishes_unknown_stock():
    renderer = getattr(order_service, "панель_funpay", None)
    assert callable(renderer)

    text = renderer({
        "online": True,
        "last_ping": "<time>",
        "available_sets": None,
        "freshness_error": "<stale>",
        "orders": 7,
        "pending": 2,
        "reserved": 1,
        "review": 1,
        "offers_sent": 3,
        "offers_pending_confirmation": 1,
        "completed": 2,
        "cancelled": 0,
        "input_mode": "<chat>",
        "auto_delivery": True,
        "last_error": "<secret-free error>",
    })

    assert "&lt;time&gt;" in text
    assert "&lt;stale&gt;" in text
    assert "Доступно полных сетов в кэше: <b>неизвестно</b>" in text
    assert "&lt;chat&gt;" in text
    assert "&lt;secret-free error&gt;" in text


def test_funpay_dashboard_renderer_does_not_interpolate_untrusted_counters():
    renderer = getattr(order_service, "панель_funpay", None)
    text = renderer({
        "online": True,
        "orders": "<b>999</b>",
        "pending": True,
        "reserved": -1,
        "review": 1.5,
        "offers_sent": "0",
        "offers_pending_confirmation": 2,
        "completed": 3,
        "cancelled": 4,
    })

    assert "<b>999</b>" not in text
    assert "<b>неизвестно</b>" in text
    assert "<b>2</b>" in text
