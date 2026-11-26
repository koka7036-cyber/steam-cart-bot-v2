"""Safe, pure pricing preview. It never writes prices or calls a marketplace."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum

class PricingMode(StrEnum):
    SAFE = "safe"
    COMPETITIVE = "competitive"
    PROFITABLE = "profitable"
    AGGRESSIVE = "aggressive"

@dataclass(frozen=True)
class PricingPolicy:
    mode: PricingMode
    minimum_price: Decimal
    minimum_margin: Decimal
    lower_bound: Decimal
    upper_bound: Decimal
    maximum_change: Decimal
    emergency_stop: bool = False

    def __post_init__(self):
        values=[]
        for name in ("minimum_price","minimum_margin","lower_bound","upper_bound","maximum_change"):
            try: value=Decimal(str(getattr(self,name)))
            except (InvalidOperation,ValueError,TypeError): raise ValueError(f"{name} must be decimal") from None
            if not value.is_finite() or value < 0: raise ValueError(f"{name} must be non-negative")
            object.__setattr__(self,name,value); values.append(value)
        if self.lower_bound > self.upper_bound or self.minimum_price < self.lower_bound or self.maximum_change > 1 or self.minimum_margin > 1:
            raise ValueError("pricing bounds are inconsistent")

@dataclass(frozen=True)
class PricingPreview:
    current_price: Decimal
    proposed_price: Decimal | None
    status: str
    reason: str

def preview_price(current_price: object, *, market_minimum: object | None, profitable_minimum: object, policy: PricingPolicy) -> PricingPreview:
    try: current=Decimal(str(current_price)); profit=Decimal(str(profitable_minimum))
    except (InvalidOperation,ValueError,TypeError): raise ValueError("prices must be decimal") from None
    if not current.is_finite() or current <= 0 or not profit.is_finite() or profit < 0: raise ValueError("prices must be positive/finite")
    if policy.emergency_stop: return PricingPreview(current,None,"stopped","emergency_stop")
    target=profit if policy.mode is PricingMode.PROFITABLE else (Decimal(str(market_minimum)) if market_minimum is not None else profit)
    if market_minimum is not None and Decimal(str(market_minimum)) < 0: raise ValueError("market_minimum must be non-negative")
    if policy.mode is PricingMode.SAFE: target=max(target, current)
    elif policy.mode is PricingMode.COMPETITIVE: target=max(target, Decimal(str(market_minimum)) if market_minimum is not None else target)
    elif policy.mode is PricingMode.AGGRESSIVE: target=max(target, policy.minimum_price)
    target=max(target, policy.minimum_price, policy.lower_bound)
    target=min(target, policy.upper_bound)
    if target < profit: return PricingPreview(current,None,"stopped","below_profitable_minimum")
    if abs(target-current)/current > policy.maximum_change: return PricingPreview(current,None,"stopped","change_limit")
    return PricingPreview(current,target,"preview","no_external_change")
