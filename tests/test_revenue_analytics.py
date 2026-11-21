from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext

import pytest

from revenue_analytics import (
    calculate_actual_commissions,
    calculate_actual_margin,
    calculate_actual_profit,
    calculate_average_order_value,
    calculate_cost_of_sold_goods,
    calculate_gross_revenue,
    count_confirmed_orders,
)


def test_gross_revenue_sums_confirmed_totals_in_one_currency():
    sales = [(Decimal("12.35"), "rub"), (Decimal("100.01"), " RUB ")]

    assert calculate_gross_revenue(iter(sales), currency="RUB") == Decimal("112.36")
    assert calculate_gross_revenue([], currency="RUB") == Decimal("0")


def test_gross_revenue_is_independent_of_caller_precision():
    with localcontext() as context:
        context.prec = 3
        result = calculate_gross_revenue(
            [(Decimal("1000.01"), "USD"), (Decimal("0.02"), "USD")],
            currency="USD",
        )

    assert result == Decimal("1000.03")


@pytest.mark.parametrize(
    ("sales", "currency"),
    [
        (None, "RUB"),
        ([], ""),
        ([(Decimal("1"), "USD")], "RUB"),
        ([(Decimal("1"), None)], "RUB"),
        ([(Decimal("-1"), "RUB")], "RUB"),
        ([(Decimal("NaN"), "RUB")], "RUB"),
        ([(Decimal("Infinity"), "RUB")], "RUB"),
        ([(1.0, "RUB")], "RUB"),
        ([(Decimal("1"),)], "RUB"),
    ],
)
def test_gross_revenue_rejects_unknown_or_invalid_inputs(sales, currency):
    with pytest.raises(ValueError):
        calculate_gross_revenue(sales, currency=currency)


def test_cost_of_sold_goods_sums_actual_costs_in_one_currency():
    costs = [(Decimal("1000.01"), "rub"), (Decimal("0.02"), " RUB ")]
    with localcontext() as context:
        context.prec = 3
        result = calculate_cost_of_sold_goods(iter(costs), currency="RUB")

    assert result == Decimal("1000.03")
    assert calculate_cost_of_sold_goods([], currency="RUB") == Decimal("0")


@pytest.mark.parametrize(
    ("costs", "currency"),
    [
        (None, "RUB"),
        ([], ""),
        ([(Decimal("1"), "USD")], "RUB"),
        ([(Decimal("1"), None)], "RUB"),
        ([(Decimal("-1"), "RUB")], "RUB"),
        ([(Decimal("NaN"), "RUB")], "RUB"),
        ([(Decimal("Infinity"), "RUB")], "RUB"),
        ([(1.0, "RUB")], "RUB"),
        ([(Decimal("1"),)], "RUB"),
    ],
)
def test_cost_of_sold_goods_rejects_unknown_or_invalid_inputs(costs, currency):
    with pytest.raises(ValueError):
        calculate_cost_of_sold_goods(costs, currency=currency)


def test_actual_commissions_sum_in_one_currency_independent_of_precision():
    commissions = [(Decimal("1000.01"), "rub"), (Decimal("0.02"), " RUB ")]
    with localcontext() as context:
        context.prec = 3
        result = calculate_actual_commissions(iter(commissions), currency="RUB")

    assert result == Decimal("1000.03")
    assert calculate_actual_commissions([], currency="RUB") == Decimal("0")


@pytest.mark.parametrize(
    ("commissions", "currency"),
    [
        (None, "RUB"),
        ([], ""),
        ([(Decimal("1"), "USD")], "RUB"),
        ([(Decimal("1"), None)], "RUB"),
        ([(Decimal("-1"), "RUB")], "RUB"),
        ([(Decimal("NaN"), "RUB")], "RUB"),
        ([(Decimal("Infinity"), "RUB")], "RUB"),
        ([(1.0, "RUB")], "RUB"),
        ([(Decimal("1"),)], "RUB"),
    ],
)
def test_actual_commissions_reject_unknown_or_invalid_inputs(commissions, currency):
    with pytest.raises(ValueError):
        calculate_actual_commissions(commissions, currency=currency)


def test_actual_profit_uses_separate_costs_and_commissions():
    sales = [
        (Decimal("1000.01"), Decimal("800"), Decimal("10.02"), "RUB"),
        (Decimal("20"), Decimal("5"), Decimal("1"), "rub"),
    ]
    with localcontext() as context:
        context.prec = 3
        result = calculate_actual_profit(iter(sales), currency="RUB")

    assert result == Decimal("203.99")
    assert calculate_actual_profit([], currency="RUB") == Decimal("0")


def test_actual_profit_can_be_negative():
    assert calculate_actual_profit(
        [(Decimal("10"), Decimal("9"), Decimal("2"), "RUB")], currency="RUB"
    ) == Decimal("-1")


@pytest.mark.parametrize(
    ("sales", "currency"),
    [
        (None, "RUB"),
        ([], ""),
        ([(Decimal("10"), None, Decimal("1"), "RUB")], "RUB"),
        ([(Decimal("10"), Decimal("5"), None, "RUB")], "RUB"),
        ([(Decimal("NaN"), Decimal("5"), Decimal("1"), "RUB")], "RUB"),
        ([(Decimal("10"), Decimal("5"), Decimal("1"), "USD")], "RUB"),
        ([(Decimal("10"), Decimal("5"), Decimal("1"))], "RUB"),
    ],
)
def test_actual_profit_rejects_missing_or_invalid_inputs(sales, currency):
    with pytest.raises(ValueError):
        calculate_actual_profit(sales, currency=currency)


@pytest.mark.parametrize(
    ("sales", "expected"),
    [
        ([(Decimal("100"), Decimal("60"), Decimal("10"), "RUB")], Decimal("0.3")),
        ([(Decimal("10"), Decimal("9"), Decimal("2"), "RUB")], Decimal("-0.1")),
        ([], None),
        ([(Decimal("0"), Decimal("1"), Decimal("0"), "RUB")], None),
    ],
)
def test_actual_margin_uses_profit_and_gross_revenue(sales, expected):
    assert calculate_actual_margin(iter(sales), currency="RUB") == expected


def test_actual_margin_is_independent_of_caller_precision():
    sales = [(Decimal("3"), Decimal("2"), Decimal("0"), "RUB")]
    with localcontext() as context:
        context.prec = 3
        result = calculate_actual_margin(sales, currency="RUB")
    with localcontext() as context:
        context.prec = 6
        assert calculate_actual_margin(sales, currency="RUB") == result
    assert result == Decimal("0.3333333333333333333333333333")


@pytest.mark.parametrize(
    "sales",
    [
        None,
        [(Decimal("0"), None, Decimal("0"), "RUB")],
        [(Decimal("10"), Decimal("2"), Decimal("1"), "USD")],
        [(Decimal("10"), Decimal("2"), Decimal("1"))],
    ],
)
def test_actual_margin_rejects_invalid_or_incomplete_sales(sales):
    with pytest.raises(ValueError):
        calculate_actual_margin(sales, currency="RUB")


def test_count_confirmed_orders_counts_records_within_period():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    sales = [
        (start - timedelta(microseconds=1), 2),
        (start, 10),
        (datetime(2026, 1, 2, 1, tzinfo=timezone(timedelta(hours=2))), 3),
        (end, 1),
    ]

    assert count_confirmed_orders(iter(sales), start=start, end=end) == 2
    assert count_confirmed_orders([], start=start, end=end) == 0


@pytest.mark.parametrize(
    "sales",
    [None, [(datetime(2026, 1, 1), 1)],
     [(datetime(2025, 1, 1, tzinfo=timezone.utc), 0)],
     [(datetime(2026, 1, 1, tzinfo=timezone.utc), True)], [("bad",)]],
)
def test_count_confirmed_orders_rejects_invalid_sales(sales):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        count_confirmed_orders(sales, start=start, end=start + timedelta(days=1))


def test_count_confirmed_orders_rejects_invalid_period():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for end in (start, start - timedelta(days=1), start.replace(tzinfo=None)):
        with pytest.raises(ValueError):
            count_confirmed_orders([], start=start, end=end)


def test_average_order_value_uses_same_period_for_orders_and_revenue():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    sales = [
        (start - timedelta(seconds=1), 1, Decimal("1000"), "RUB"),
        (start, 10, Decimal("10"), "RUB"),
        (datetime(2026, 1, 2, 1, tzinfo=timezone(timedelta(hours=2))),
         2, Decimal("20"), "rub"),
        (end, 1, Decimal("1000"), "RUB"),
    ]

    assert calculate_average_order_value(
        iter(sales), start=start, end=end, currency="RUB"
    ) == Decimal("15")
    assert calculate_average_order_value([], start=start, end=end, currency="RUB") is None


def test_average_order_value_handles_zero_and_repeating_values():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    zero = [(start, 1, Decimal("0"), "RUB")]
    sales = zero + [(start, 1, Decimal("1"), "RUB")] + zero

    assert calculate_average_order_value(zero, start=start, end=end, currency="RUB") == 0
    with localcontext() as context:
        context.prec = 3
        result = calculate_average_order_value(sales, start=start, end=end, currency="RUB")
    assert result == Decimal("0.3333333333333333333333333333")


@pytest.mark.parametrize(
    "sales",
    [
        None,
        [(datetime(2026, 1, 1, tzinfo=timezone.utc), 1, None, "RUB")],
        [(datetime(2026, 1, 1, tzinfo=timezone.utc), 0, Decimal("1"), "RUB")],
        [(datetime(2026, 1, 1, tzinfo=timezone.utc), 1, Decimal("1"), "USD")],
        [(datetime(2026, 1, 1, tzinfo=timezone.utc), 1, Decimal("1"))],
    ],
)
def test_average_order_value_rejects_invalid_sales(sales):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        calculate_average_order_value(
            sales, start=start, end=start + timedelta(days=1), currency="RUB"
        )


def test_average_order_value_rejects_invalid_period_and_currency_with_no_orders():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        calculate_average_order_value([], start=start, end=start, currency="RUB")
    with pytest.raises(ValueError):
        calculate_average_order_value(
            [], start=start, end=start + timedelta(days=1), currency=""
        )
