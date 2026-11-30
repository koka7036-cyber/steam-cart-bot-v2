"""Проекции платформенных ledger в read-only контракт торгового ядра."""
import pytest

from services.marketplace_order_adapter import (
    проецировать_funpay_заказ,
    проецировать_playerok_заказ,
)
from services.trading_core import СостояниеЗаказа


def test_funpay_projection_requires_explicit_product_identity():
    record = {
        "key": "fp-order-ABCD1234",
        "funpay_order_number": "ABCD1234",
        "sets_total": 5,
        "status": "reserved",
        "buyer": "Steam Cards 5 sets",
    }

    result = проецировать_funpay_заказ(record)

    assert result.заказ is None
    assert result.причина == "product_identity_missing"


def test_funpay_projection_uses_explicit_product_and_preserves_reservation_state():
    record = {
        "key": "fp-order-ABCD1234",
        "funpay_order_number": "ABCD1234",
        "sets_total": 5,
        "status": "reserved",
    }

    result = проецировать_funpay_заказ(record, товар_id="steam-cards")

    assert result.причина is None
    assert result.заказ.площадка == "FunPay"
    assert result.заказ.идентификатор == "ABCD1234"
    assert result.заказ.товар_id == "steam-cards"
    assert result.заказ.количество == 5
    assert result.заказ.состояние == СостояниеЗаказа.РЕЗЕРВ_СОЗДАН
    assert result.заказ.ключ_идемпотентности == "FunPay:ABCD1234"


def test_funpay_projection_does_not_mutate_the_platform_ledger_record():
    record = {
        "key": "fp-order-ABCD1234",
        "funpay_order_number": "ABCD1234",
        "sets_total": 1,
        "status": "sending",
        "reservation": {"asset_ids": ["12345"]},
    }
    original = {**record, "reservation": {"asset_ids": ["12345"]}}

    проецировать_funpay_заказ(record, товар_id="steam-cards")

    assert record == original


def test_funpay_projection_does_not_infer_product_from_order_text_or_reservation():
    record = {
        "funpay_order_number": "ABCD1234",
        "sets_total": 1,
        "status": "reserved",
        "buyer": "Steam Cards",
        "reservation": {"asset_ids": ["12345"]},
    }

    result = проецировать_funpay_заказ(record)

    assert result.заказ is None
    assert result.причина == "product_identity_missing"


def test_funpay_projection_rejects_unstable_order_identity_and_invalid_quantity():
    no_number = проецировать_funpay_заказ({"key": "fp-chat-node", "sets_total": 1, "status": "reserved"}, товар_id="p1")
    bad_quantity = проецировать_funpay_заказ({"funpay_order_number": "ABCD1234", "sets_total": True, "status": "reserved"}, товар_id="p1")

    assert no_number.причина == "stable_order_id_missing"
    assert bad_quantity.причина == "quantity_invalid"


def test_funpay_unknown_and_review_statuses_fail_closed_to_manual_review():
    record = {"funpay_order_number": "ABCD1234", "sets_total": 1, "status": "new_future_state"}

    result = проецировать_funpay_заказ(record, товар_id="p1")

    assert result.заказ.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА


def test_funpay_malformed_status_fails_closed_without_raising():
    result = проецировать_funpay_заказ({
        "funpay_order_number": "ABCD1234",
        "sets_total": 1,
        "status": ["reserved"],
    }, товар_id="p1")

    assert result.заказ.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА


def test_playerok_projection_maps_explicit_deal_id_and_paid_state():
    record = {
        "deal_id": "deal-9",
        "sets": 1,
        "platform_status": "paid",
        "fulfillment_status": "awaiting_trade_url",
    }

    result = проецировать_playerok_заказ(record, товар_id="steam-cards")

    assert result.причина is None
    assert result.заказ.площадка == "Playerok"
    assert result.заказ.идентификатор == "deal-9"
    assert result.заказ.товар_id == "steam-cards"
    assert result.заказ.количество == 1
    assert result.заказ.состояние == СостояниеЗаказа.ОПЛАЧЕН
    assert result.заказ.ключ_идемпотентности == "Playerok:deal-9"


def test_playerok_projection_preserves_manual_review_over_platform_paid_state():
    record = {
        "deal_id": "deal-10",
        "sets": 5,
        "platform_status": "paid",
        "fulfillment_status": "manual_review",
    }

    result = проецировать_playerok_заказ(record, товар_id="steam-cards")

    assert result.заказ.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА


@pytest.mark.parametrize(
    ("platform_status", "fulfillment_status", "expected"),
    (
        ("pending", "awaiting_trade_url", СостояниеЗаказа.ОЖИДАЕТ_ОПЛАТЫ),
        ("sent", "sent", СостояниеЗаказа.ВЫДАН),
        ("confirmed", "confirmed", СостояниеЗаказа.ЗАВЕРШЁН),
        ("rolled_back", "rolled_back", СостояниеЗаказа.ВОЗВРАТ),
    ),
)
def test_playerok_projection_maps_confirmed_platform_states(platform_status, fulfillment_status, expected):
    result = проецировать_playerok_заказ({
        "deal_id": "deal-10",
        "sets": 1,
        "platform_status": platform_status,
        "fulfillment_status": fulfillment_status,
    }, товар_id="steam-cards")

    assert result.заказ.состояние == expected


def test_playerok_problem_resolved_remains_manual_review_and_missing_mapping_blocks():
    record = {
        "deal_id": "deal-11",
        "sets": 1,
        "platform_status": "problem_resolved",
        "fulfillment_status": "manual_review",
    }

    mapped = проецировать_playerok_заказ(record, товар_id="steam-cards")
    unmapped = проецировать_playerok_заказ(record)

    assert mapped.заказ.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
    assert unmapped.заказ is None
    assert unmapped.причина == "product_identity_missing"


def test_playerok_malformed_status_fails_closed_without_raising():
    result = проецировать_playerok_заказ({
        "deal_id": "deal-12",
        "sets": 1,
        "platform_status": {"paid": True},
        "fulfillment_status": [],
    }, товар_id="p1")

    assert result.заказ.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА


def test_playerok_projection_rejects_invalid_quantity_and_unstable_deal_id():
    no_id = проецировать_playerok_заказ({"sets": 1, "platform_status": "paid"}, товар_id="p1")
    bad_quantity = проецировать_playerok_заказ({"deal_id": "deal-12", "sets": 0, "platform_status": "paid"}, товар_id="p1")

    assert no_id.причина == "stable_order_id_missing"
    assert bad_quantity.причина == "quantity_invalid"
from services.marketplace_order_adapter import проецировать_playerok_заказ
from services.trading_core import СостояниеЗаказа


def test_playerok_unknown_fulfillment_status_fails_closed():
    result = проецировать_playerok_заказ({
        "deal_id": "deal-13",
        "sets": 1,
        "platform_status": "paid",
        "fulfillment_status": "future_state",
    }, товар_id="p1")

    assert result.заказ.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА
