"""Deterministic, read-only procurement planning.

This module only evaluates already collected offers. It never calls a
marketplace, reserves money, creates an order, or changes runtime state.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable

from profit_model import calculate_profit


def _decimal(value: object, field: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{field} must be a valid decimal") from None
    if not result.is_finite() or result < 0:
        raise ValueError(f"{field} must be a finite non-negative decimal")
    return result


@dataclass(frozen=True)
class ProcurementCandidate:
    product_id: str
    source: str
    offer_id: str
    seller_id: str
    unit_price: Decimal
    quantity: int = 1

    def __post_init__(self) -> None:
        for field in ("product_id", "source", "offer_id", "seller_id"):
            if not isinstance(getattr(self, field), str) or not getattr(self, field).strip():
                raise ValueError(f"{field} must be a non-empty string")
        price = _decimal(self.unit_price, "unit_price")
        if not isinstance(self.quantity, int) or isinstance(self.quantity, bool) or self.quantity < 1:
            raise ValueError("quantity must be a positive integer")
        object.__setattr__(self, "unit_price", price)


@dataclass(frozen=True)
class ProcurementPolicy:
    target_quantity: int
    max_unit_price: Decimal
    max_budget: Decimal
    min_net_profit: Decimal
    sale_price: Decimal
    allowed_sources: tuple[str, ...] = ()
    max_per_seller: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.target_quantity, int) or isinstance(self.target_quantity, bool) or self.target_quantity < 1:
            raise ValueError("target_quantity must be a positive integer")
        for field in ("max_unit_price", "max_budget", "min_net_profit", "sale_price"):
            object.__setattr__(self, field, _decimal(getattr(self, field), field))
        if self.max_per_seller is not None and (not isinstance(self.max_per_seller, int) or isinstance(self.max_per_seller, bool) or self.max_per_seller < 1):
            raise ValueError("max_per_seller must be a positive integer or None")
        object.__setattr__(self, "allowed_sources", tuple(str(source).strip() for source in self.allowed_sources if str(source).strip()))


@dataclass(frozen=True)
class ProcurementSelection:
    candidates: tuple[ProcurementCandidate, ...]
    selected_quantity: int
    estimated_cost: Decimal
    rejected: tuple[tuple[str, str], ...]
    is_actionable: bool = False


def plan_procurement_dry_run(product_id: str, candidates: Iterable[ProcurementCandidate], policy: ProcurementPolicy, *, purchase_to_sale_rate: object = Decimal("1"), marketplace_fee_rate: object = Decimal("0"), extra_expenses: object = Decimal("0"), risk_reserve_rate: object = Decimal("0")) -> ProcurementSelection:
    """Return a deterministic plan; ``is_actionable`` is always False.

    Candidates are considered cheapest-first and only exact product matches are
    eligible. Rejections are included for operator review without secrets.
    """
    if not isinstance(product_id, str) or not product_id.strip():
        raise ValueError("product_id must be a non-empty string")
    ordered = sorted(tuple(candidates), key=lambda item: (item.unit_price, item.offer_id))
    selected: list[ProcurementCandidate] = []
    rejected: list[tuple[str, str]] = []
    per_seller: dict[str, int] = {}
    total = Decimal("0")
    for candidate in ordered:
        if candidate.product_id != product_id:
            rejected.append((candidate.offer_id, "product_mismatch")); continue
        if policy.allowed_sources and candidate.source not in policy.allowed_sources:
            rejected.append((candidate.offer_id, "source_not_allowed")); continue
        if candidate.unit_price > policy.max_unit_price:
            rejected.append((candidate.offer_id, "unit_price_limit")); continue
        if policy.max_per_seller is not None and per_seller.get(candidate.seller_id, 0) >= policy.max_per_seller:
            rejected.append((candidate.offer_id, "seller_limit")); continue
        remaining = policy.target_quantity - sum(item.quantity for item in selected)
        quantity = min(candidate.quantity, remaining)
        if quantity <= 0:
            rejected.append((candidate.offer_id, "target_reached")); continue
        cost = candidate.unit_price * quantity
        if total + cost > policy.max_budget:
            rejected.append((candidate.offer_id, "budget_limit")); continue
        estimate = calculate_profit(policy.sale_price, candidate.unit_price, purchase_to_sale_rate=purchase_to_sale_rate, marketplace_fee_rate=marketplace_fee_rate, extra_expenses=extra_expenses, risk_reserve_rate=risk_reserve_rate)
        if estimate.net_profit < policy.min_net_profit:
            rejected.append((candidate.offer_id, "profit_limit")); continue
        selected.append(candidate); per_seller[candidate.seller_id] = per_seller.get(candidate.seller_id, 0) + quantity; total += cost
    return ProcurementSelection(tuple(selected), sum(item.quantity for item in selected), total, tuple(rejected), False)
