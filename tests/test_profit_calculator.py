from decimal import Decimal, localcontext

import pytest

from profit_calculator import calculate_minimum_profitable_price, calculate_profit


def _calculate(**changes):
    values = {
        "purchase_price": Decimal("10"),
        "purchase_currency": "usd",
        "sale_price": Decimal("1200"),
        "sale_currency": "rub",
        "exchange_rate": Decimal("90"),
        "other_costs": Decimal("30"),
        "risk_reserve": Decimal("20"),
        "commission_rate": Decimal("0.10"),
        "marketplace_commission_rate": Decimal("0.05"),
        "price_step": Decimal("0.01"),
    }
    values.update(changes)
    return calculate_profit(**values)


def test_full_per_unit_cost_profit_and_break_even():
    result = _calculate()

    assert result.currency == "RUB"
    assert result.cost_before_sale_fees == Decimal("950")
    assert result.sale_fees == Decimal("180")
    assert result.total_cost == Decimal("1130")
    assert result.profit == Decimal("70")
    assert result.break_even_price == Decimal("1117.65")
    assert _calculate(sale_price=result.break_even_price).profit >= 0
    assert _calculate(sale_price=result.break_even_price - Decimal("0.01")).profit < 0


def test_break_even_uses_price_step_and_reports_loss():
    result = _calculate(sale_price=Decimal("900"), price_step=Decimal("0.1"))

    assert result.profit == Decimal("-185")
    assert result.break_even_price == Decimal("1117.7")


def test_calculation_does_not_depend_on_caller_decimal_precision():
    with localcontext() as context:
        context.prec = 3
        result = _calculate()

    assert result.profit == Decimal("70")
    assert result.break_even_price == Decimal("1117.65")


def test_break_even_remains_exact_with_commission_near_one():
    result = _calculate(
        purchase_price=Decimal("1"),
        exchange_rate=Decimal("1"),
        other_costs=Decimal("0"),
        risk_reserve=Decimal("0"),
        commission_rate=Decimal("0.9999999999999999999999999999"),
        marketplace_commission_rate=Decimal("0"),
    )
    assert result.break_even_price == Decimal("10000000000000000000000000000")


@pytest.mark.parametrize(
    "changes",
    [
        {"purchase_price": Decimal("-1")},
        {"sale_price": Decimal("NaN")},
        {"risk_reserve": Decimal("Infinity")},
        {"other_costs": 1.5},
        {"exchange_rate": Decimal("0")},
        {"price_step": Decimal("0")},
        {"commission_rate": Decimal("-0.01")},
        {"commission_rate": Decimal("0.95")},
        {"purchase_currency": " "},
        {"sale_currency": ""},
        {"purchase_currency": "rub", "exchange_rate": Decimal("90")},
    ],
)
def test_invalid_or_inconsistent_inputs_are_rejected(changes):
    with pytest.raises(ValueError):
        _calculate(**changes)


def test_same_currency_requires_unit_rate():
    result = _calculate(purchase_currency=" rub ", exchange_rate=Decimal("1"))
    assert result.cost_before_sale_fees == Decimal("60")


def _minimum_price(**changes):
    values = {
        "purchase_price": Decimal("10"),
        "purchase_currency": "usd",
        "sale_currency": "rub",
        "exchange_rate": Decimal("90"),
        "other_costs": Decimal("30"),
        "risk_reserve": Decimal("20"),
        "commission_rate": Decimal("0.10"),
        "marketplace_commission_rate": Decimal("0.05"),
        "price_step": Decimal("0.01"),
        "minimum_profit": Decimal("70"),
    }
    values.update(changes)
    return calculate_minimum_profitable_price(**values)


def test_minimum_price_meets_profit_target_at_smallest_price_step():
    price = _minimum_price()

    assert price == Decimal("1200")
    assert _calculate(sale_price=price).profit >= Decimal("70")
    assert _calculate(sale_price=price - Decimal("0.01")).profit < Decimal("70")


def test_minimum_price_with_zero_target_is_break_even():
    assert _minimum_price(minimum_profit=Decimal("0")) == _calculate().break_even_price


def test_minimum_price_does_not_depend_on_caller_decimal_precision():
    with localcontext() as context:
        context.prec = 3
        price = _minimum_price(risk_reserve=Decimal("20.001"), minimum_profit=Decimal("70.001"))

    assert price == Decimal("1200.01")


@pytest.mark.parametrize(
    "changes",
    [
        {"minimum_profit": Decimal("-1")},
        {"minimum_profit": Decimal("NaN")},
        {"minimum_profit": 1.5},
        {"risk_reserve": Decimal("Infinity")},
        {"price_step": Decimal("0")},
        {"commission_rate": Decimal("0.95")},
    ],
)
def test_minimum_price_rejects_invalid_inputs(changes):
    with pytest.raises(ValueError):
        _minimum_price(**changes)
