"""Проверка цифровых заказов Playerok без сети и торговых операций."""
from dataclasses import replace

import pytest

from services.playerok_event_adapter import нормализовать_playerok_событие
from services.playerok_verified_digital import (
    ПодтверждённоеКоличествоPlayerok,
    проверить_цифровой_заказ_playerok,
)


def record(**changes):
    return {
        "deal_id": "deal-17", "item_id": "item-42", "platform_status": "paid",
        "fulfillment_status": "needs_review", "sets": None,
    } | changes


def event(**changes):
    payload = {
        "deal_id": "deal-17", "item_id": "item-42", "event_type": "ITEM_PAID",
        "status": "paid", "sets": None,
    } | changes
    return нормализовать_playerok_событие(payload)


def quantity(**changes):
    return replace(ПодтверждённоеКоличествоPlayerok("deal-17", "item-42", 3), **changes)


def test_confirmed_quantity_is_bound_to_paid_deal_and_listing():
    result = проверить_цифровой_заказ_playerok(record(), event(), количество=quantity())
    assert result.причина is None
    assert (result.покупка.площадка, result.покупка.заказ_id,
            result.покупка.лот_id, result.покупка.продаж) == ("Playerok", "deal-17", "item-42", 3)
    assert result.покупка.оплата_подтверждена is True


@pytest.mark.parametrize("sets", [None, 1, 5])
def test_legacy_sets_are_never_sales_quantity(sets):
    row = record(sets=sets, fulfillment_status="needs_review" if sets is None else "awaiting_trade_url")
    result = проверить_цифровой_заказ_playerok(row, event(sets=sets))
    assert result.покупка is None
    assert result.причина == "sales_quantity_unconfirmed"


@pytest.mark.parametrize(("changes", "reason"), [
    ({"deal_id": ""}, "deal_identity_missing"),
    ({"item_id": "https://example.test"}, "listing_identity_missing"),
    ({"platform_status": "pending"}, "payment_unconfirmed"),
    ({"platform_status": "rolled_back"}, "payment_unconfirmed"),
    ({"mapping_conflict": True}, "mapping_conflict"),
    ({"sets": True}, "legacy_sets_invalid"),
    ({"fulfillment_status": "sent"}, "fulfillment_requires_review"),
    ({"fulfillment_status": "manual_review"}, "fulfillment_requires_review"),
])
def test_unconfirmed_record_is_rejected(changes, reason):
    result = проверить_цифровой_заказ_playerok(record(**changes), event(), количество=quantity())
    assert result.покупка is None
    assert result.причина == reason


@pytest.mark.parametrize("paid_event", [
    None, event(deal_id="other"), event(item_id="other"), event(status="pending"),
    event(event_type="NEW_DEAL"), event(sets=1),
    replace(event(), источник="FunPay"), replace(event(), ключ_идемпотентности="forged"),
])
def test_event_must_bind_exact_deal_listing_and_legacy_fields(paid_event):
    result = проверить_цифровой_заказ_playerok(record(), paid_event, количество=quantity())
    assert result.покупка is None
    assert result.причина in {"paid_event_missing", "paid_event_mismatch"}


@pytest.mark.parametrize("proof", [
    quantity(заказ_id="other"), quantity(лот_id="other"),
])
def test_quantity_must_match_deal_and_listing(proof):
    result = проверить_цифровой_заказ_playerok(record(), event(), количество=proof)
    assert result.причина == "sales_identity_mismatch"


@pytest.mark.parametrize("sales", [True, 0, -1, 10_001, "3", 3.0])
def test_invalid_quantity_is_rejected(sales):
    result = проверить_цифровой_заказ_playerok(record(), event(), количество=quantity(продаж=sales))
    assert result.причина == "sales_quantity_invalid"


def test_plain_mapping_is_not_quantity_proof():
    result = проверить_цифровой_заказ_playerok(
        record(), event(), количество={"заказ_id": "deal-17", "лот_id": "item-42", "продаж": 3},
    )
    assert result.причина == "sales_quantity_unconfirmed"
