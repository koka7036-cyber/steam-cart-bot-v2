from decimal import Decimal

import pytest

from profit_model import calculate_profit, minimum_sale_price


def test_profit_includes_conversion_fees_expenses_and_risk_reserve():
    result = calculate_profit(100, 50, purchase_to_sale_rate="2",
                              marketplace_fee_rate=".1", extra_expenses="5",
                              risk_reserve_rate=".05")
    assert result.purchase_cost == Decimal("100")
    assert result.marketplace_fee == Decimal("10")
    assert result.risk_reserve == Decimal("5")
    assert result.net_profit == Decimal("-20")


def test_minimum_sale_price_reaches_target_profit():
    price = minimum_sale_price(50, purchase_to_sale_rate=2,
                               marketplace_fee_rate=".1", risk_reserve_rate=".1",
                               extra_expenses=5, target_profit=20)
    assert calculate_profit(price, 50, purchase_to_sale_rate=2,
                            marketplace_fee_rate=".1", risk_reserve_rate=".1",
                            extra_expenses=5).net_profit == Decimal("20.0")


def test_zero_sale_has_unknown_margin():
    assert calculate_profit(0, 0).margin is None


@pytest.mark.parametrize("kwargs", [
    {"marketplace_fee_rate": "1.01"},
    {"risk_reserve_rate": "-0.1"},
    {"purchase_to_sale_rate": 0},
    {"target_profit": -1},
])
def test_invalid_rates_and_target_are_rejected(kwargs):
    with pytest.raises(ValueError):
        if "target_profit" in kwargs:
            minimum_sale_price(1, **kwargs)
        else:
            calculate_profit(1, 1, **kwargs)


def test_fees_cannot_consume_all_sale_price():
    with pytest.raises(ValueError):
        minimum_sale_price(1, marketplace_fee_rate=".5", risk_reserve_rate=".5")
