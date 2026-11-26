"""Pure profit and minimum-price calculations for digital products.

No network, purchase, pricing, or marketplace mutation is performed here.
All inputs are explicit Decimal values so callers cannot silently mix units.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


def _decimal(value: object, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{field} must be a valid decimal") from None
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


def _non_negative(value: object, field: str) -> Decimal:
    result = _decimal(value, field)
    if result < 0:
        raise ValueError(f"{field} must be non-negative")
    return result


def _rate(value: object, field: str) -> Decimal:
    result = _decimal(value, field)
    if result < 0 or result > 1:
        raise ValueError(f"{field} must be between 0 and 1")
    return result


@dataclass(frozen=True)
class ProfitEstimate:
    """A transparent, single-currency estimate before any real operation."""

    sale_price: Decimal
    purchase_cost: Decimal
    marketplace_fee: Decimal
    extra_expenses: Decimal
    risk_reserve: Decimal
    net_profit: Decimal
    margin: Decimal | None


def calculate_profit(
    sale_price: object,
    purchase_price: object,
    *,
    purchase_to_sale_rate: object = Decimal("1"),
    marketplace_fee_rate: object = Decimal("0"),
    extra_expenses: object = Decimal("0"),
    risk_reserve_rate: object = Decimal("0"),
) -> ProfitEstimate:
    """Calculate profit after explicit conversion, fees, expenses, and reserve.

    ``purchase_to_sale_rate`` converts one unit of purchase currency into the
    sale currency. No default commission or risk assumptions are invented.
    """
    sale = _non_negative(sale_price, "sale_price")
    purchase = _non_negative(purchase_price, "purchase_price")
    conversion = _decimal(purchase_to_sale_rate, "purchase_to_sale_rate")
    if conversion <= 0:
        raise ValueError("purchase_to_sale_rate must be positive")
    fee_rate = _rate(marketplace_fee_rate, "marketplace_fee_rate")
    risk_rate = _rate(risk_reserve_rate, "risk_reserve_rate")
    expenses = _non_negative(extra_expenses, "extra_expenses")
    converted_purchase = purchase * conversion
    fee = sale * fee_rate
    reserve = sale * risk_rate
    net = sale - converted_purchase - fee - expenses - reserve
    margin = (net / sale) if sale else None
    return ProfitEstimate(
        sale_price=sale, purchase_cost=converted_purchase, marketplace_fee=fee,
        extra_expenses=expenses, risk_reserve=reserve, net_profit=net, margin=margin,
    )


def minimum_sale_price(
    purchase_price: object,
    *,
    purchase_to_sale_rate: object = Decimal("1"),
    marketplace_fee_rate: object = Decimal("0"),
    extra_expenses: object = Decimal("0"),
    risk_reserve_rate: object = Decimal("0"),
    target_profit: object = Decimal("0"),
) -> Decimal:
    """Return the minimum sale price for a target net profit.

    Raises when fees and risk reserve consume the entire sale price.
    """
    purchase = _non_negative(purchase_price, "purchase_price")
    conversion = _decimal(purchase_to_sale_rate, "purchase_to_sale_rate")
    if conversion <= 0:
        raise ValueError("purchase_to_sale_rate must be positive")
    fee_rate = _rate(marketplace_fee_rate, "marketplace_fee_rate")
    risk_rate = _rate(risk_reserve_rate, "risk_reserve_rate")
    expenses = _non_negative(extra_expenses, "extra_expenses")
    profit = _non_negative(target_profit, "target_profit")
    denominator = Decimal("1") - fee_rate - risk_rate
    if denominator <= 0:
        raise ValueError("fee and risk rates leave no sale-price margin")
    return (purchase * conversion + expenses + profit) / denominator
