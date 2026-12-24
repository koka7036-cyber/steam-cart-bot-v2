"""Проекции платформенных ledger в read-only контракт торгового ядра."""
import pytest

from services.marketplace_order_adapter import (
    проецировать_funpay_заказ,
    проецировать_playerok_заказ,
    разрешить_и_проецировать_playerok_заказ,
)
from services.trading_core import СостояниеЗаказа
from product_model import Product


def _playerok_product(product_id="cards-one", item_id="listing-one", sets=1):
    return Product(product_id, "cards", "Набор", "local", "source", 1, 2, "RUB", 0,
                   "manual", "low", playerok_item_id=item_id, playerok_sets_per_item=sets)


def _playerok_record(item_id="listing-one", sets=1):
    return {
        "deal_id": "deal-exact-map", "item_id": item_id, "sets": sets,
        "platform_status": "paid", "fulfillment_status": "awaiting_trade_url",
    }


def test_playerok_catalog_resolver_projects_only_exact_listing_binding():
    product = _playerok_product()
    record = _playerok_record()

    result = разрешить_и_проецировать_playerok_заказ(record, (product,))

    assert result.заказ.товар_id == product.product_id
    assert result.заказ.количество == 1
    assert record["item_id"] == "listing-one"


def test_playerok_catalog_resolver_fails_closed_for_unknown_or_missing_item_id():
    products = (_playerok_product(),)

    unknown = разрешить_и_проецировать_playerok_заказ(_playerok_record("other"), products)
    missing = разрешить_и_проецировать_playerok_заказ(_playerok_record().copy() | {"item_id": None}, products)

    assert unknown.заказ is None and unknown.причина == "product_identity_missing"
    assert missing.заказ is None and missing.причина == "product_identity_missing"


def test_playerok_catalog_resolver_rejects_duplicate_mapping_and_quantity_mismatch():
    first = _playerok_product()
    duplicate = _playerok_product("cards-two")
    conflict = разрешить_и_проецировать_playerok_заказ(_playerok_record(), (first, duplicate))
    mismatch = разрешить_и_проецировать_playerok_заказ(
        _playerok_record(sets=5), (_playerok_product(sets=1),),
    )

    assert conflict.причина == "product_mapping_conflict"
    assert mismatch.причина == "product_mapping_quantity_mismatch"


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


@pytest.mark.parametrize("separator", ("\u0085", "\u2028", "\u2029"))
def test_playerok_projection_rejects_controls_and_line_separators_in_deal_id(separator):
    record = _playerok_record()
    record["deal_id"] = f"deal{separator}id"

    result = проецировать_playerok_заказ(record, товар_id="cards-one")

    assert result.заказ is None
    assert result.причина == "stable_order_id_missing"


@pytest.mark.parametrize("separator", ("\u0085", "\u2028", "\u2029"))
def test_playerok_projection_rejects_controls_and_line_separators_in_product_id(separator):
    result = проецировать_playerok_заказ(
        _playerok_record(), товар_id=f"cards{separator}one",
    )

    assert result.заказ is None
    assert result.причина == "product_identity_missing"


def test_playerok_unknown_fulfillment_status_fails_closed():
    result = проецировать_playerok_заказ({
        "deal_id": "deal-13",
        "sets": 1,
        "platform_status": "paid",
        "fulfillment_status": "future_state",
    }, товар_id="p1")

    assert result.заказ.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА


def test_playerok_paid_platform_status_conflicting_with_sent_fulfillment_requires_review():
    result = проецировать_playerok_заказ({
        "deal_id": "deal-conflict",
        "sets": 1,
        "platform_status": "paid",
        "fulfillment_status": "sent",
    }, товар_id="p1")

    assert result.заказ.состояние == СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА


@pytest.mark.parametrize("surrogate", ("\ud800", "\udfff"))
def test_playerok_projection_rejects_surrogate_in_deal_id(surrogate):
    record = _playerok_record()
    record["deal_id"] = f"deal{surrogate}id"

    result = проецировать_playerok_заказ(record, товар_id="cards-one")

    assert result.заказ is None
    assert result.причина == "stable_order_id_missing"


@pytest.mark.parametrize("surrogate", ("\ud800", "\udfff"))
def test_playerok_projection_rejects_surrogate_in_product_id(surrogate):
    result = проецировать_playerok_заказ(
        _playerok_record(), товар_id=f"cards{surrogate}one",
    )

    assert result.заказ is None
    assert result.причина == "product_identity_missing"


@pytest.mark.parametrize("surrogate", ("\ud800", "\udfff"))
def test_funpay_projection_rejects_surrogate_in_order_id(surrogate):
    record = {
        "funpay_order_number": f"ABCD{surrogate}",
        "sets_total": 1,
        "status": "reserved",
    }

    result = проецировать_funpay_заказ(record, товар_id="cards-one")

    assert result.заказ is None
    assert result.причина == "stable_order_id_missing"

def _funpay_product(product_id="cards-one", lot_id="12345", sets=5):
    return Product(product_id, "cards", "Набор", "local", "source", 1, 2, "RUB", 0,
                   "manual", "low", funpay_lot_id=lot_id, funpay_sets_per_item=sets)


def _funpay_record():
    return {
        "key": "fp-order-ABCD1234", "funpay_order_number": "ABCD1234",
        "status": "awaiting_input", "sets_per_item": 5, "quantity": 2, "sets_total": 10,
    }


def test_funpay_catalog_resolver_projects_confirmed_lot_and_total_units():
    from services.marketplace_order_adapter import разрешить_и_проецировать_funpay_заказ

    record = _funpay_record()
    result = разрешить_и_проецировать_funpay_заказ(
        record, (_funpay_product(),), подтверждённый_lot_id="12345",
    )
    assert result.заказ.товар_id == "cards-one"
    assert result.заказ.количество == 10
    assert result.заказ.состояние == СостояниеЗаказа.ОПЛАЧЕН
    assert record == _funpay_record()


@pytest.mark.parametrize("lot_id", (None, "", "0", "１２３４５", 12345, "12x", "1" * 33))
def test_funpay_catalog_resolver_never_uses_unverified_record_or_description(lot_id):
    from services.marketplace_order_adapter import разрешить_и_проецировать_funpay_заказ

    record = _funpay_record() | {"lot_id": "12345", "buyer": "Набор 5"}
    result = разрешить_и_проецировать_funpay_заказ(
        record, (_funpay_product(),), подтверждённый_lot_id=lot_id,
    )
    assert result.заказ is None
    assert result.причина == "product_identity_missing"


def test_funpay_catalog_resolver_rejects_unknown_conflicting_and_mismatched_bindings():
    from services.marketplace_order_adapter import разрешить_и_проецировать_funpay_заказ

    record = _funpay_record()
    resolve = разрешить_и_проецировать_funpay_заказ
    unknown = resolve(record, (_funpay_product(),), подтверждённый_lot_id="456")
    conflict = resolve(record, (_funpay_product(), _funpay_product("cards-two")),
                       подтверждённый_lot_id="12345")
    mismatch = resolve(record, (_funpay_product(sets=1),), подтверждённый_lot_id="12345")
    assert unknown.причина == "product_identity_missing"
    assert conflict.причина == "product_mapping_conflict"
    assert mismatch.причина == "product_mapping_quantity_mismatch"


@pytest.mark.parametrize("changes", (
    {"sets_per_item": True}, {"sets_per_item": None}, {"quantity": True},
    {"quantity": 0}, {"quantity": 101}, {"sets_total": True}, {"sets_total": 5},
    {"payment_terms_mismatch": True},
))
def test_funpay_catalog_resolver_rejects_inconsistent_payment_terms(changes):
    from services.marketplace_order_adapter import разрешить_и_проецировать_funpay_заказ

    result = разрешить_и_проецировать_funpay_заказ(
        _funpay_record() | changes, (_funpay_product(),), подтверждённый_lot_id="12345",
    )
    assert result.заказ is None
    assert result.причина in {"product_mapping_quantity_mismatch", "quantity_invalid", "payment_terms_mismatch"}


def test_funpay_catalog_resolver_canonicalizes_numeric_lot_and_rejects_invalid_catalog():
    from services.marketplace_order_adapter import разрешить_и_проецировать_funpay_заказ

    resolve = разрешить_и_проецировать_funpay_заказ
    assert resolve(_funpay_record(), (_funpay_product(),), подтверждённый_lot_id="0012345").заказ
    assert resolve(_funpay_record(), None, подтверждённый_lot_id="12345").причина == "catalog_invalid"
