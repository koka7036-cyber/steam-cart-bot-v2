"""Offline financial totals from supplied confirmed sales."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext

from sales_analytics import sales_quantity_for_period


def count_confirmed_orders(
    sales: Iterable[tuple[datetime, int]], *, start: datetime, end: datetime
) -> int:
    """Count confirmed orders in [start, end), one per sale record.

    The caller supplies complete, deduplicated confirmed sales for one product;
    an unconfirmed operation or a sent trade offer is not a confirmed sale.
    """
    if not isinstance(sales, Iterable):
        raise ValueError("sales must be an iterable of confirmed sales")
    records = tuple(sales)
    sales_quantity_for_period(records, start=start, end=end)
    return sales_quantity_for_period(
        ((timestamp, 1) for timestamp, _ in records), start=start, end=end
    )


def calculate_gross_revenue(
    sales: Iterable[tuple[Decimal, str]], *, currency: str
) -> Decimal:
    """Sum confirmed sale totals in one currency, before fees and expenses.

    The caller supplies complete, deduplicated sale totals (not unit prices).
    No currency conversion, refunds or verification of sales is performed.
    """
    return _sum_amounts(sales, currency=currency, label="sale")


def calculate_average_order_value(
    sales: Iterable[tuple[datetime, int, Decimal, str]],
    *,
    start: datetime,
    end: datetime,
    currency: str,
) -> Decimal | None:
    """Return gross revenue per confirmed order in [start, end), or None.

    Each tuple contains (timestamp, units, gross order total, currency). The
    caller supplies complete, deduplicated confirmed sales for one product;
    no sales are fetched or verified. Non-terminating results are rounded
    half-even to at least 28 significant digits.
    """
    if not isinstance(sales, Iterable):
        raise ValueError("sales must be an iterable of confirmed sales")
    records = tuple(sales)
    if any(not isinstance(sale, tuple) or len(sale) != 4 for sale in records):
        raise ValueError("each sale must contain timestamp, units, total and currency")

    count = count_confirmed_orders(
        ((sale[0], sale[1]) for sale in records), start=start, end=end
    )
    calculate_gross_revenue(((sale[2], sale[3]) for sale in records), currency=currency)
    if count == 0:
        return None

    start_utc = start.astimezone(timezone.utc)
    end_utc = end.astimezone(timezone.utc)
    revenue = calculate_gross_revenue(
        ((timestamp_total, sale_currency)
         for timestamp, _, timestamp_total, sale_currency in records
         if start_utc <= timestamp.astimezone(timezone.utc) < end_utc),
        currency=currency,
    )
    precision = max(
        28,
        10 + 4 * (
            len(revenue.as_tuple().digits)
            + abs(revenue.as_tuple().exponent)
            + len(str(count))
        ),
    )
    with localcontext(Context(prec=precision, rounding=ROUND_HALF_EVEN)):
        return revenue / Decimal(count)


def calculate_cost_of_sold_goods(
    costs: Iterable[tuple[Decimal, str]], *, currency: str
) -> Decimal:
    """Sum actual costs allocated to confirmed sold goods in one currency.

    The caller supplies complete, deduplicated total costs, not unit prices or
    estimates. No currency conversion, refunds or verification is performed.
    """
    return _sum_amounts(costs, currency=currency, label="cost")


def calculate_actual_commissions(
    commissions: Iterable[tuple[Decimal, str]], *, currency: str
) -> Decimal:
    """Sum actual commissions on confirmed sales separately from goods costs.

    The caller supplies complete, deduplicated commission amounts. No estimates,
    currency conversion, refunds or verification are performed.
    """
    return _sum_amounts(commissions, currency=currency, label="commission")


def calculate_actual_profit(
    sales: Iterable[tuple[Decimal, Decimal, Decimal, str]], *, currency: str
) -> Decimal:
    """Return revenue minus actual goods costs and commissions for confirmed sales.

    Each tuple contains (gross revenue, allocated cost, commissions, currency).
    The caller supplies complete, deduplicated records for the same sales; no
    conversion, refunds, other expenses or verification are performed.
    """
    if not isinstance(sales, Iterable):
        raise ValueError("sales must be an iterable of confirmed sales")
    records = tuple(sales)
    if any(not isinstance(sale, tuple) or len(sale) != 4 for sale in records):
        raise ValueError("each sale must contain revenue, cost, commissions and currency")

    revenue = calculate_gross_revenue(
        ((sale[0], sale[3]) for sale in records), currency=currency
    )
    costs = calculate_cost_of_sold_goods(
        ((sale[1], sale[3]) for sale in records), currency=currency
    )
    commissions = calculate_actual_commissions(
        ((sale[2], sale[3]) for sale in records), currency=currency
    )
    with localcontext() as context:
        context.prec = 10 + sum(
            len(value.as_tuple().digits) + abs(value.as_tuple().exponent)
            for value in (revenue, costs, commissions)
        )
        return revenue - costs - commissions


def calculate_actual_margin(
    sales: Iterable[tuple[Decimal, Decimal, Decimal, str]], *, currency: str
) -> Decimal | None:
    """Return actual profit / gross revenue, or None when revenue is zero.

    Records have the same requirements and exclusions as calculate_actual_profit.
    Non-terminating ratios are rounded half-even to at least 28 significant digits.
    """
    if not isinstance(sales, Iterable):
        raise ValueError("sales must be an iterable of confirmed sales")
    records = tuple(sales)
    profit = calculate_actual_profit(records, currency=currency)
    revenue = calculate_gross_revenue(
        ((sale[0], sale[3]) for sale in records), currency=currency
    )
    if revenue == 0:
        return None

    precision = max(
        28,
        10 + 4 * sum(
            len(value.as_tuple().digits) + abs(value.as_tuple().exponent)
            for value in (profit, revenue)
        ),
    )
    with localcontext(Context(prec=precision, rounding=ROUND_HALF_EVEN)):
        return profit / revenue


def _sum_amounts(
    entries: Iterable[tuple[Decimal, str]], *, currency: str, label: str
) -> Decimal:
    if not isinstance(currency, str) or not currency.strip():
        raise ValueError("currency must be a non-empty string")
    if not isinstance(entries, Iterable):
        raise ValueError(f"{label}s must be an iterable of confirmed {label} totals")
    currency = currency.strip().upper()
    amounts = []
    for entry in entries:
        if not isinstance(entry, tuple) or len(entry) != 2:
            raise ValueError(f"each {label} must be an (amount, currency) tuple")
        amount, entry_currency = entry
        if not isinstance(amount, Decimal) or not amount.is_finite() or amount < 0:
            raise ValueError(f"{label} amount must be a finite non-negative Decimal")
        if not isinstance(entry_currency, str) or entry_currency.strip().upper() != currency:
            raise ValueError(f"{label} currency must match currency")
        amounts.append(amount)

    with localcontext() as context:
        context.prec = 10 + sum(
            len(amount.as_tuple().digits) + abs(amount.as_tuple().exponent)
            for amount in amounts
        )
        return sum(amounts, Decimal(0))
