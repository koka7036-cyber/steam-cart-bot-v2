"""Minimal domain model for universal digital products.

The model is intentionally independent from FunPay, Playerok, Steam, and
delivery code so the existing trading flows remain unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext

from decimal_limits import (
    MAX_ABS_ADJUSTED_EXPONENT,
    MAX_SIGNIFICANT_DIGITS,
    is_within_monetary_range,
)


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
    funpay_lot_id: str | None = None
    funpay_sets_per_item: int | None = None
    playerok_item_id: str | None = None
    playerok_sets_per_item: int | None = None
    # Локальная отметка каталога. Не подтверждает публикацию или разрешение на выдачу.
    catalog_active: bool | None = None

    def __post_init__(self) -> None:
        if self.catalog_active is not None and not isinstance(self.catalog_active, bool):
            raise ValueError("Активность товара должна быть логическим значением или отсутствовать")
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
        if self.product_id != self.product_id.strip():
            raise ValueError("product_id must not have surrounding whitespace")

        try:
            purchase_price = Decimal(str(self.purchase_price))
            sale_price = Decimal(str(self.sale_price))
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError("prices must be valid decimal values") from None

        if (
            not is_within_monetary_range(purchase_price)
            or not is_within_monetary_range(sale_price)
            or purchase_price < 0
            or sale_price < 0
        ):
            raise ValueError("prices must be non-negative and within the supported monetary range")

        if not isinstance(self.quantity, int) or isinstance(self.quantity, bool):
            raise ValueError("quantity must be a non-negative integer")
        if self.quantity < 0:
            raise ValueError("quantity must be a non-negative integer")

        if not isinstance(self.currency, str):
            raise ValueError("currency must be a non-empty string")
        currency = self.currency.strip().upper()
        if not currency:
            raise ValueError("currency must be a non-empty string")

        lot_id = self.funpay_lot_id
        sets_per_item = self.funpay_sets_per_item
        if lot_id is None and sets_per_item is None:
            pass
        elif (
            not isinstance(lot_id, str)
            or not lot_id.isascii()
            or not lot_id.isdigit()
            or not 1 <= len(lot_id) <= 32
            or isinstance(sets_per_item, bool)
            or not isinstance(sets_per_item, int)
            or sets_per_item not in {1, 5}
        ):
            raise ValueError("FunPay lot binding requires an ASCII numeric lot ID and set size 1 or 5")
        else:
            numeric_lot_id = int(lot_id)
            if numeric_lot_id <= 0:
                raise ValueError("FunPay lot ID must be positive")
            object.__setattr__(self, "funpay_lot_id", str(numeric_lot_id))

        playerok_item_id = self.playerok_item_id
        playerok_sets = self.playerok_sets_per_item
        if playerok_item_id is None and playerok_sets is None:
            pass
        elif (
            not isinstance(playerok_item_id, str)
            or not playerok_item_id.strip()
            or playerok_item_id != playerok_item_id.strip()
            or len(playerok_item_id) > 256
            or isinstance(playerok_sets, bool)
            or not isinstance(playerok_sets, int)
            or playerok_sets not in {1, 5}
        ):
            raise ValueError("Playerok item binding requires an exact item ID and set size 1 or 5")

        object.__setattr__(self, "purchase_price", purchase_price)
        object.__setattr__(self, "sale_price", sale_price)
        object.__setattr__(self, "currency", currency)

    @property
    def profit(self) -> Decimal:
        """Return gross profit before commissions and other expenses."""
        exact_precision = (
            2 * MAX_ABS_ADJUSTED_EXPONENT + MAX_SIGNIFICANT_DIGITS + 2
        )
        with localcontext() as context:
            context.prec = max(context.prec, exact_precision)
            result = self.sale_price - self.purchase_price
        if not is_within_monetary_range(result):
            raise ValueError("gross profit is outside the supported monetary range")
        return result
