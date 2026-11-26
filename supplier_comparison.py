"""Read-only comparison of explicit supplier quotes.

This module does not call suppliers, buy goods, reserve funds, or fetch stock.
Callers must provide already collected, explicitly identified quotes.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable


@dataclass(frozen=True)
class SupplierQuote:
    product_id: str
    supplier: str
    quote_id: str
    unit_price: Decimal
    currency: str
    available_quantity: int | None
    response_time_seconds: int | None = None
    risk_score: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        for field in ("product_id", "supplier", "quote_id", "currency"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        try:
            price = Decimal(str(self.unit_price)); risk = Decimal(str(self.risk_score))
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError("quote price and risk must be valid decimals") from None
        if not price.is_finite() or price < 0 or not risk.is_finite() or risk < 0 or risk > 1:
            raise ValueError("quote price must be non-negative and risk must be between 0 and 1")
        if self.available_quantity is not None and (not isinstance(self.available_quantity, int) or isinstance(self.available_quantity, bool) or self.available_quantity < 0):
            raise ValueError("available_quantity must be non-negative or None")
        if self.response_time_seconds is not None and (not isinstance(self.response_time_seconds, int) or isinstance(self.response_time_seconds, bool) or self.response_time_seconds < 0):
            raise ValueError("response_time_seconds must be non-negative or None")
        object.__setattr__(self, "unit_price", price); object.__setattr__(self, "risk_score", risk)
        object.__setattr__(self, "currency", self.currency.strip().upper())


def compare_supplier_quotes(product_id: str, quotes: Iterable[SupplierQuote], *, currency: str, minimum_quantity: int = 1, maximum_risk: Decimal = Decimal("1")) -> tuple[SupplierQuote, ...]:
    """Return eligible quotes ordered by price, risk, then response time.

    Quotes with unknown availability are excluded: missing stock is not proof of
    availability. Currency conversion is intentionally not invented here.
    """
    if not isinstance(product_id, str) or not product_id.strip() or not isinstance(currency, str) or not currency.strip():
        raise ValueError("product_id and currency must be non-empty strings")
    if not isinstance(minimum_quantity, int) or isinstance(minimum_quantity, bool) or minimum_quantity < 1:
        raise ValueError("minimum_quantity must be positive")
    risk_limit = Decimal(str(maximum_risk))
    if not risk_limit.is_finite() or risk_limit < 0 or risk_limit > 1:
        raise ValueError("maximum_risk must be between 0 and 1")
    eligible = [q for q in quotes if q.product_id == product_id and q.currency == currency.strip().upper() and q.available_quantity is not None and q.available_quantity >= minimum_quantity and q.risk_score <= risk_limit]
    return tuple(sorted(eligible, key=lambda q: (q.unit_price, q.risk_score, q.response_time_seconds if q.response_time_seconds is not None else 2**31, q.supplier, q.quote_id)))
