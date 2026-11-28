from services.funpay_order_service import карточка_заказа


def test_order_card_escapes_user_controlled_fields():
    text = карточка_заказа({"key": "x", "buyer": "<buyer>", "sets_total": 1, "reservation": {"asset_ids": ["1"]}, "notes": ["<note>"]})
    assert "&lt;buyer&gt;" in text
    assert "&lt;note&gt;" in text
