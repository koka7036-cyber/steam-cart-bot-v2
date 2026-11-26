"""Pure fail-closed automatic-pause decision; no I/O or runtime mutation."""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum

class PauseReason(StrEnum):
    NO_STOCK = "no_stock"
    INSUFFICIENT_BALANCE = "insufficient_balance"
    UNPROFITABLE = "unprofitable"
    SUPPLIER_ERROR = "supplier_error"
    CRITICAL_ERROR = "critical_error"
    ANOMALOUS_MARKET = "anomalous_market"

@dataclass(frozen=True)
class PauseDecision:
    paused: bool
    reasons: tuple[PauseReason, ...]

def evaluate_pause(*, available_stock: int, required_balance: object, balance: object, profitable: bool, supplier_error: bool = False, critical_error: bool = False, anomalous_market: bool = False) -> PauseDecision:
    from decimal import Decimal, InvalidOperation
    if not isinstance(available_stock, int) or isinstance(available_stock, bool) or available_stock < 0:
        raise ValueError("available_stock must be a non-negative integer")
    try:
        required, current = Decimal(str(required_balance)), Decimal(str(balance))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("balances must be decimal") from None
    if not required.is_finite() or not current.is_finite() or required < 0 or current < 0:
        raise ValueError("balances must be finite and non-negative")
    reasons: list[PauseReason] = []
    if available_stock == 0: reasons.append(PauseReason.NO_STOCK)
    if current < required: reasons.append(PauseReason.INSUFFICIENT_BALANCE)
    if not isinstance(profitable, bool): raise ValueError("profitable must be boolean")
    if not profitable: reasons.append(PauseReason.UNPROFITABLE)
    for flag, reason in ((supplier_error, PauseReason.SUPPLIER_ERROR), (critical_error, PauseReason.CRITICAL_ERROR), (anomalous_market, PauseReason.ANOMALOUS_MARKET)):
        if not isinstance(flag, bool): raise ValueError("error flags must be boolean")
        if flag: reasons.append(reason)
    return PauseDecision(bool(reasons), tuple(reasons))
