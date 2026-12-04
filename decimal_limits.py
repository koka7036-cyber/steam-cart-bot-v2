"""Shared bounds for Decimal values used in monetary calculations."""
from __future__ import annotations

from decimal import DefaultContext, Decimal


MAX_ABS_ADJUSTED_EXPONENT = 1000
MAX_SIGNIFICANT_DIGITS = DefaultContext.prec


def is_within_monetary_range(value: Decimal) -> bool:
    """Bound magnitude, scale, and precision for Decimal-context calculations."""
    if not value.is_finite():
        return False
    exponent = value.adjusted()
    return (
        -MAX_ABS_ADJUSTED_EXPONENT <= exponent <= MAX_ABS_ADJUSTED_EXPONENT
        and len(value.as_tuple().digits) <= MAX_SIGNIFICANT_DIGITS
    )
