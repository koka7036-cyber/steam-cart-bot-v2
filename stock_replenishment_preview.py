"""Offline stock replenishment quantity calculation; no purchases are performed."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

from market_model import РыночноеПредложение
from profit_calculator import calculate_minimum_profitable_price
from purchase_budget import ОценкаБюджетаЗакупки, оценить_бюджет_закупки
from stock_thresholds import StockThresholds


@dataclass(frozen=True)
class ProfitabilityEstimate:
    minimum_sale_price: Decimal
    sale_price: Decimal
    meets_minimum_profit: bool


@dataclass(frozen=True)
class ReplenishmentPreview:
    quantity: int
    budget_estimate: ОценкаБюджетаЗакупки | None
    profitability_estimate: ProfitabilityEstimate | None
    check_due: bool | None
    source_matches: bool | None

    @property
    def blocked(self) -> bool | None:
        """Report these preview checks only; False is not purchase authorization."""
        if (
            self.budget_estimate is None
            or self.profitability_estimate is None
            or self.check_due is None
            or self.source_matches is None
        ):
            return None
        return (
            not self.budget_estimate.бюджет_достаточен
            or not self.profitability_estimate.meets_minimum_profit
            or not self.check_due
            or not self.source_matches
        )


def calculate_replenishment_quantity(
    *,
    available_quantity: int,
    pending_quantity: int,
    thresholds: StockThresholds,
) -> int:
    """Return units needed to reach target when effective stock is at or below minimum.

    Pending units must be known and included to avoid suggesting excess orders.
    The result is only a calculation, not authorization to buy.
    """
    for name, value in (
        ("available_quantity", available_quantity),
        ("pending_quantity", pending_quantity),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if not isinstance(thresholds, StockThresholds):
        raise ValueError("thresholds must be configured")

    effective_quantity = available_quantity + pending_quantity
    if effective_quantity > thresholds.minimum_quantity:
        return 0
    return thresholds.target_quantity - effective_quantity


def preview_replenishment(
    *,
    available_quantity: int,
    pending_quantity: int,
    thresholds: StockThresholds,
    offer: РыночноеПредложение,
    product_id: str,
    expected_source: str,
    budget: Decimal,
    budget_currency: str,
    sale_price: Decimal,
    sale_currency: str,
    exchange_rate: Decimal,
    other_costs: Decimal,
    risk_reserve: Decimal,
    commission_rate: Decimal,
    marketplace_commission_rate: Decimal,
    price_step: Decimal,
    minimum_profit: Decimal,
    last_checked_at: datetime,
    checked_at: datetime,
    check_interval: timedelta,
) -> ReplenishmentPreview:
    """Estimate quantity, budget and per-unit profitability without authorization.

    Check timing is supplied by the caller; no state is stored or scheduled.
    Source names are compared exactly; their authenticity is not verified.
    If no replenishment is needed, estimates, check_due and source_matches are
    None and their inputs are not evaluated. The budget covers listed cost only;
    additional purchase checks are not included.
    """
    quantity = calculate_replenishment_quantity(
        available_quantity=available_quantity,
        pending_quantity=pending_quantity,
        thresholds=thresholds,
    )
    if quantity == 0:
        return ReplenishmentPreview(
            quantity=quantity,
            budget_estimate=None,
            profitability_estimate=None,
            check_due=None,
            source_matches=None,
        )

    if (
        not isinstance(expected_source, str)
        or not expected_source
        or expected_source != expected_source.strip()
    ):
        raise ValueError("expected_source must be a non-empty exact source name")

    for name, value in (("last_checked_at", last_checked_at), ("checked_at", checked_at)):
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError(f"{name} must be a timezone-aware datetime")
    if not isinstance(check_interval, timedelta) or check_interval <= timedelta(0):
        raise ValueError("check_interval must be a positive timedelta")
    elapsed = checked_at.astimezone(timezone.utc) - last_checked_at.astimezone(timezone.utc)
    if elapsed < timedelta(0):
        raise ValueError("last_checked_at must not be later than checked_at")

    estimate = оценить_бюджет_закупки(
        offer,
        идентификатор_товара=product_id,
        количество=quantity,
        бюджет=budget,
        валюта_бюджета=budget_currency,
    )
    if not isinstance(sale_price, Decimal) or not sale_price.is_finite() or sale_price < 0:
        raise ValueError("sale_price must be a finite non-negative Decimal")
    minimum_sale_price = calculate_minimum_profitable_price(
        purchase_price=offer.цена,
        purchase_currency=offer.валюта,
        sale_currency=sale_currency,
        exchange_rate=exchange_rate,
        other_costs=other_costs,
        risk_reserve=risk_reserve,
        commission_rate=commission_rate,
        marketplace_commission_rate=marketplace_commission_rate,
        price_step=price_step,
        minimum_profit=minimum_profit,
    )
    if Fraction(sale_price) % Fraction(price_step) != 0:
        raise ValueError("sale_price must be a multiple of price_step")
    return ReplenishmentPreview(
        quantity=quantity,
        budget_estimate=estimate,
        profitability_estimate=ProfitabilityEstimate(
            minimum_sale_price=minimum_sale_price,
            sale_price=sale_price,
            meets_minimum_profit=sale_price >= minimum_sale_price,
        ),
        check_due=elapsed >= check_interval,
        source_matches=offer.источник == expected_source,
    )
