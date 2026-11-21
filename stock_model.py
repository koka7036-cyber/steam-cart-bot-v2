"""Generic stock state for universal digital products."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StockSnapshot:
    """Current stock state without assuming a specific marketplace or product."""

    available_quantity: int
    reserved_quantity: int | None = None
    sold_quantity: int | None = None
    minimum_quantity: int | None = None
    target_quantity: int | None = None
    maximum_quantity: int | None = None

    def __post_init__(self) -> None:
        fields = (
            "available_quantity",
            "reserved_quantity",
            "sold_quantity",
            "minimum_quantity",
            "target_quantity",
            "maximum_quantity",
        )
        for field_name in fields:
            value = getattr(self, field_name)
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer or None")

        configured = (
            self.minimum_quantity,
            self.target_quantity,
            self.maximum_quantity,
        )
        if all(value is not None for value in configured):
            minimum, target, maximum = configured
            if not minimum <= target <= maximum:
                raise ValueError("stock thresholds must satisfy minimum <= target <= maximum")

    @property
    def total_tracked_quantity(self) -> int | None:
        """Return available + reserved + sold when all components are known."""
        if self.reserved_quantity is None or self.sold_quantity is None:
            return None
        return (
            self.available_quantity
            + self.reserved_quantity
            + self.sold_quantity
        )

    @property
    def remaining_quantity(self) -> int | None:
        """Return available + reserved stock, excluding sold units.

        Available and reserved quantities must describe disjoint units.
        Unknown quantities remain unknown.
        """
        if self.available_quantity is None or self.reserved_quantity is None:
            return None
        return self.available_quantity + self.reserved_quantity


def stock_pause_reason(stock: StockSnapshot) -> str | None:
    """Preview the stock-related pause reason without changing automation state.

    Reserved and sold units are not available for a new sale. A missing available
    quantity requires a pause; None means only this check found no pause reason.
    The caller must verify the snapshot's freshness and all other conditions.
    """
    if not isinstance(stock, StockSnapshot):
        raise ValueError("stock must be a StockSnapshot")
    if stock.available_quantity is None:
        return "stock_unknown"
    if stock.available_quantity == 0:
        return "stock_unavailable"
    return None
