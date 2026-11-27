"""Universal per-product stock threshold configuration.

This module only validates and resolves configuration. It does not trigger
purchases, replenishment, or any marketplace operation.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any, Mapping


@dataclass(frozen=True)
class StockThresholds:
    """Explicit minimum/target/maximum levels for one product."""

    minimum_quantity: int
    target_quantity: int
    maximum_quantity: int

    def __post_init__(self) -> None:
        for field_name in (
            "minimum_quantity",
            "target_quantity",
            "maximum_quantity",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")

        if not (
            self.minimum_quantity
            <= self.target_quantity
            <= self.maximum_quantity
        ):
            raise ValueError(
                "stock thresholds must satisfy minimum <= target <= maximum"
            )


def stock_thresholds_from_config(
    config: Mapping[str, Any],
    product_id: str,
) -> StockThresholds | None:
    """Resolve thresholds for a product without inventing missing values.

    Expected shape:
        {"products": {"<product_id>": {
            "minimum_quantity": 10,
            "target_quantity": 20,
            "maximum_quantity": 30,
        }}}

    An empty or missing product entry means thresholds are not configured.
    Partial entries are rejected so the caller cannot accidentally mix
    configured and implicit values.
    """
    if not isinstance(product_id, str) or not product_id.strip():
        raise ValueError("product_id must be a non-empty string")

    products = config.get("products", {})
    if not isinstance(products, Mapping):
        raise ValueError("config.products must be a mapping")

    raw = products.get(product_id)
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("product stock thresholds must be a mapping")

    required = (
        "minimum_quantity",
        "target_quantity",
        "maximum_quantity",
    )
    missing = [name for name in required if name not in raw]
    if missing:
        raise ValueError(
            "product stock thresholds require all three values: "
            + ", ".join(missing)
        )

    return StockThresholds(
        minimum_quantity=raw["minimum_quantity"],
        target_quantity=raw["target_quantity"],
        maximum_quantity=raw["maximum_quantity"],
    )


def load_stock_threshold_config(path: str | Path) -> Mapping[str, Any]:
    """Load explicit threshold config; missing/corrupt data fails closed."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"products": {}}
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("stock threshold config is unavailable or corrupted") from exc
    if not isinstance(raw, Mapping):
        raise ValueError("stock threshold config must be a mapping")
    return raw
