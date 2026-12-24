"""Focused tests for the universal Product domain model."""
from decimal import Decimal

import pytest

from product_model import Product


def make_product(**overrides):
    values = {
        "product_id": "steam-card-1",
        "category": "Steam Cards",
        "name": "1 set",
        "source": "steam",
        "source_product_id": "12345",
        "purchase_price": "10.50",
        "sale_price": "15.00",
        "currency": "rub",
        "quantity": 3,
        "delivery_method": "steam_trade",
        "risk_level": "low",
    }
    values.update(overrides)
    return Product(**values)


def test_product_keeps_universal_fields_and_normalizes_money():
    product = make_product()

    assert product.product_id == "steam-card-1"
    assert product.category == "Steam Cards"
    assert product.source_product_id == "12345"
    assert product.purchase_price == Decimal("10.50")
    assert product.sale_price == Decimal("15.00")
    assert product.currency == "RUB"
    assert product.quantity == 3
    assert product.delivery_method == "steam_trade"
    assert product.risk_level == "low"


def test_profit_is_derived_from_sale_and_purchase_price():
    product = make_product(purchase_price="11.25", sale_price="15.00")

    assert product.profit == Decimal("3.75")


def test_profit_rejects_exact_result_beyond_supported_precision():
    product = make_product(purchase_price="1e-27", sale_price="1e27")

    with pytest.raises(ValueError, match="gross profit is outside the supported monetary range"):
        _ = product.profit


@pytest.mark.parametrize(
    "field, value",
    [
        ("product_id", ""),
        ("category", " "),
        ("name", ""),
        ("source", ""),
        ("source_product_id", ""),
        ("delivery_method", ""),
        ("risk_level", ""),
    ],
)
def test_required_text_fields_must_not_be_empty(field, value):
    with pytest.raises(ValueError):
        make_product(**{field: value})


def test_product_id_rejects_surrounding_whitespace():
    with pytest.raises(ValueError, match="product_id must not have surrounding whitespace"):
        make_product(product_id=" steam-card-1 ")


@pytest.mark.parametrize(
    "field, value",
    [
        ("purchase_price", "-1"),
        ("sale_price", "-0.01"),
        ("quantity", -1),
    ],
)
def test_prices_and_quantity_cannot_be_negative(field, value):
    with pytest.raises(ValueError):
        make_product(**{field: value})


def test_invalid_price_is_rejected():
    with pytest.raises(ValueError):
        make_product(purchase_price="not-a-price")


@pytest.mark.parametrize("field", ("purchase_price", "sale_price"))
def test_price_outside_supported_monetary_range_is_rejected(field):
    with pytest.raises(ValueError, match="supported monetary range"):
        make_product(**{field: "1e1001"})


def test_price_with_more_digits_than_calculation_context_is_rejected():
    with pytest.raises(ValueError, match="supported monetary range"):
        make_product(purchase_price="12345678901234567890123456789")


def test_product_is_immutable():
    product = make_product()

    with pytest.raises(Exception):
        product.quantity = 10


def test_product_accepts_explicit_funpay_lot_binding():
    product = make_product(funpay_lot_id="123456", funpay_sets_per_item=5)
    assert product.funpay_lot_id == "123456"
    assert product.funpay_sets_per_item == 5


@pytest.mark.parametrize(
    ("funpay_lot_id", "funpay_sets_per_item"),
    [("123456", None), (None, 1), ("lot-x", 1), ("123456", 3), ("", 1), ("١٢٣", 1), ("0", 1)],
)
def test_product_rejects_invalid_or_incomplete_funpay_binding(funpay_lot_id, funpay_sets_per_item):
    with pytest.raises(ValueError, match="FunPay"):
        make_product(funpay_lot_id=funpay_lot_id, funpay_sets_per_item=funpay_sets_per_item)


def test_product_normalizes_numeric_funpay_lot_id():
    product = make_product(funpay_lot_id="000123", funpay_sets_per_item=1)
    assert product.funpay_lot_id == "123"


def test_product_accepts_explicit_playerok_item_binding():
    product = make_product(playerok_item_id="item-123", playerok_sets_per_item=5)
    assert product.playerok_item_id == "item-123"
    assert product.playerok_sets_per_item == 5


@pytest.mark.parametrize("values", [("item", None), (None, 1), (" ", 1), ("item", 2)])
def test_product_rejects_invalid_playerok_binding(values):
    with pytest.raises(ValueError, match="Playerok"):
        make_product(playerok_item_id=values[0], playerok_sets_per_item=values[1])

@pytest.mark.parametrize(("id_field", "sets_field", "units_field", "listing_id"), (
    ("funpay_lot_id", "funpay_sets_per_item", "funpay_units_per_item", "000123"),
    ("playerok_item_id", "playerok_sets_per_item", "playerok_units_per_item", "listing-123"),
))
@pytest.mark.parametrize("units", (1, 7, 100000))
def test_product_accepts_explicit_digital_units(id_field, sets_field, units_field, listing_id, units):
    product = make_product(**{id_field: listing_id, units_field: units, "delivery_method": "key"})
    assert getattr(product, units_field) == units
    assert getattr(product, sets_field) is None
    assert getattr(product, id_field) == ("123" if id_field == "funpay_lot_id" else listing_id)


@pytest.mark.parametrize(("id_field", "sets_field", "units_field", "listing_id"), (
    ("funpay_lot_id", "funpay_sets_per_item", "funpay_units_per_item", "123"),
    ("playerok_item_id", "playerok_sets_per_item", "playerok_units_per_item", "listing-123"),
))
def test_product_rejects_mixed_incomplete_and_invalid_digital_bindings(
    id_field, sets_field, units_field, listing_id,
):
    for fields in (
        {id_field: listing_id},
        {units_field: 2},
        {id_field: listing_id, sets_field: 5, units_field: 2},
        {id_field: listing_id, sets_field: 2},
        *({id_field: listing_id, units_field: value}
          for value in (True, False, 0, -1, 100001, 1.0, "2")),
    ):
        with pytest.raises(ValueError):
            make_product(**fields)
