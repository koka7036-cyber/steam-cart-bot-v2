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


def test_product_is_immutable():
    product = make_product()

    with pytest.raises(Exception):
        product.quantity = 10
