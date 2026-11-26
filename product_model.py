"""Minimal domain model for universal digital products.

The model is intentionally independent from FunPay, Playerok, Steam, and
delivery code so the existing trading flows remain unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True)
class Product:
    """Describe a sellable digital product independently of its category."""

    product_id: str
    category: str
    name: str
    source: str
    source_product_id: str
    purchase_price: Decimal
    sale_price: Decimal
    currency: str
    quantity: int
    delivery_method: str
    risk_level: str

    def __post_init__(self) -> None:
        for field_name in (
            "product_id",
            "category",
            "name",
            "source",
            "source_product_id",
            "delivery_method",
            "risk_level",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")

        try:
            purchase_price = Decimal(str(self.purchase_price))
            sale_price = Decimal(str(self.sale_price))
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError("prices must be valid decimal values") from None

        if purchase_price < 0 or sale_price < 0:
            raise ValueError("prices must be non-negative")

        if not isinstance(self.quantity, int) or isinstance(self.quantity, bool):
            raise ValueError("quantity must be a non-negative integer")
        if self.quantity < 0:
            raise ValueError("quantity must be a non-negative integer")

        currency = self.currency.strip().upper()
        if not currency:
            raise ValueError("currency must be a non-empty string")

        object.__setattr__(self, "purchase_price", purchase_price)
        object.__setattr__(self, "sale_price", sale_price)
        object.__setattr__(self, "currency", currency)

    @property
    def profit(self) -> Decimal:
        """Return gross profit before commissions and other expenses."""
        return self.sale_price - self.purchase_price
