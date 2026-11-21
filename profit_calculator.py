"""Offline per-unit cost and profit calculation; no marketplace actions."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction


@dataclass(frozen=True)
class ProfitCalculation:
    currency: str
    cost_before_sale_fees: Decimal
    sale_fees: Decimal
    total_cost: Decimal
    profit: Decimal
    break_even_price: Decimal


def calculate_profit(
    *,
    purchase_price: Decimal,
    purchase_currency: str,
    sale_price: Decimal,
    sale_currency: str,
    exchange_rate: Decimal,
    other_costs: Decimal,
    risk_reserve: Decimal,
    commission_rate: Decimal,
    marketplace_commission_rate: Decimal,
    price_step: Decimal,
) -> ProfitCalculation:
    """Calculate one unit with explicit costs and rates.

    The exchange rate converts one purchase-currency unit to sale currency.
    Other costs and risk reserve are fixed per unit in sale currency; both
    commission rates are fractions of the gross sale price (0.05 means 5%).
    The caller supplies all rates, costs and the permitted sale-price step.
    Fees are not rounded; platform-specific rounding must be supplied separately
    as a conservative cost. Break-even is rounded up to a multiple of the step.
    """
    values = {
        "purchase_price": purchase_price,
        "sale_price": sale_price,
        "exchange_rate": exchange_rate,
        "other_costs": other_costs,
        "risk_reserve": risk_reserve,
        "commission_rate": commission_rate,
        "marketplace_commission_rate": marketplace_commission_rate,
        "price_step": price_step,
    }
    for name, value in values.items():
        if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
            raise ValueError(f"{name} must be a finite non-negative Decimal")
    if exchange_rate == 0 or price_step == 0:
        raise ValueError("exchange_rate and price_step must be positive")
    if not isinstance(purchase_currency, str) or not purchase_currency.strip():
        raise ValueError("purchase_currency must be non-empty")
    if not isinstance(sale_currency, str) or not sale_currency.strip():
        raise ValueError("sale_currency must be non-empty")
    purchase_currency = purchase_currency.strip().upper()
    sale_currency = sale_currency.strip().upper()
    if purchase_currency == sale_currency and exchange_rate != 1:
        raise ValueError("exchange_rate must be 1 for the same currency")

    fees = Fraction(commission_rate) + Fraction(marketplace_commission_rate)
    if fees >= 1:
        raise ValueError("combined commission rates must be less than 1")
    base_cost = (
        Fraction(purchase_price) * Fraction(exchange_rate)
        + Fraction(other_costs)
        + Fraction(risk_reserve)
    )
    steps = base_cost / ((1 - fees) * Fraction(price_step))
    minimum_steps = -(-steps.numerator // steps.denominator)

    with localcontext() as context:
        context.prec = 20 + 2 * sum(
            len(value.as_tuple().digits) + abs(value.as_tuple().exponent)
            for value in values.values()
        )
        cost_before_sale_fees = purchase_price * exchange_rate + other_costs + risk_reserve
        sale_fees = sale_price * (commission_rate + marketplace_commission_rate)
        total_cost = cost_before_sale_fees + sale_fees
        return ProfitCalculation(
            currency=sale_currency,
            cost_before_sale_fees=cost_before_sale_fees,
            sale_fees=sale_fees,
            total_cost=total_cost,
            profit=sale_price - total_cost,
            break_even_price=price_step * minimum_steps,
        )


def calculate_minimum_profitable_price(
    *,
    purchase_price: Decimal,
    purchase_currency: str,
    sale_currency: str,
    exchange_rate: Decimal,
    other_costs: Decimal,
    risk_reserve: Decimal,
    commission_rate: Decimal,
    marketplace_commission_rate: Decimal,
    price_step: Decimal,
    minimum_profit: Decimal,
) -> Decimal:
    """Return the lowest price meeting the per-unit profit target in sale currency."""
    for name, value in (("risk_reserve", risk_reserve), ("minimum_profit", minimum_profit)):
        if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
            raise ValueError(f"{name} must be a finite non-negative Decimal")

    with localcontext() as context:
        context.prec = 20 + 2 * sum(
            len(value.as_tuple().digits) + abs(value.as_tuple().exponent)
            for value in (risk_reserve, minimum_profit)
        )
        return calculate_profit(
            purchase_price=purchase_price,
            purchase_currency=purchase_currency,
            sale_price=Decimal(0),
            sale_currency=sale_currency,
            exchange_rate=exchange_rate,
            other_costs=other_costs,
            risk_reserve=risk_reserve + minimum_profit,
            commission_rate=commission_rate,
            marketplace_commission_rate=marketplace_commission_rate,
            price_step=price_step,
        ).break_even_price
