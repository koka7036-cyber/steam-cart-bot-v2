"""Adapter between the existing inventory cache and the generic stock model."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from stock_model import StockSnapshot
from stock_thresholds import StockThresholds


def stock_from_inventory_cache(
    cache_data: dict[str, Any],
    available_counter: Callable[[dict[str, Any]], tuple[int, Any]],
    reserved_quantity: int | None = None,
    sold_quantity: int | None = None,
    thresholds: StockThresholds | None = None,
) -> StockSnapshot:
    """Map the existing inventory cache into a generic stock snapshot.

    The existing Steam-specific counter remains the source of truth for available
    sets. Unknown stock dimensions stay None instead of being invented.
    """
    available_quantity, _ = available_counter(cache_data)
    return StockSnapshot(
        available_quantity=available_quantity,
        reserved_quantity=reserved_quantity,
        sold_quantity=sold_quantity,
        minimum_quantity=(
            thresholds.minimum_quantity if thresholds is not None else None
        ),
        target_quantity=(
            thresholds.target_quantity if thresholds is not None else None
        ),
        maximum_quantity=(
            thresholds.maximum_quantity if thresholds is not None else None
        ),
    )
