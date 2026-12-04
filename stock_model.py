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

        minimum = self.minimum_quantity
        target = self.target_quantity
        maximum = self.maximum_quantity
        if (
            (minimum is not None and target is not None and minimum > target)
            or (target is not None and maximum is not None and target > maximum)
            or (minimum is not None and maximum is not None and minimum > maximum)
        ):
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
