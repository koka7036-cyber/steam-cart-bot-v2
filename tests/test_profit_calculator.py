from decimal import Decimal, localcontext

import pytest

from profit_calculator import calculate_profit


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
