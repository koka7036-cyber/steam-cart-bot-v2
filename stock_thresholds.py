"""Universal per-product stock threshold configuration.

This module only validates and resolves configuration. It does not trigger
purchases, replenishment, or any marketplace operation.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Mapping

_STOCK_THRESHOLD_CONFIG_MAX_BYTES = 1024 * 1024


def _json_object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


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
    if product_id != product_id.strip():
        raise ValueError("product_id must not have surrounding whitespace")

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
        with Path(path).open("rb") as stream:
            contents = stream.read(_STOCK_THRESHOLD_CONFIG_MAX_BYTES + 1)
    except FileNotFoundError:
        return {"products": {}}
    except OSError as exc:
        raise ValueError("stock threshold config is unavailable or corrupted") from exc
    if len(contents) > _STOCK_THRESHOLD_CONFIG_MAX_BYTES:
        raise ValueError("stock threshold config exceeds the supported size")
    try:
        raw = json.loads(
            contents.decode("utf-8"),
            object_pairs_hook=_json_object_without_duplicate_keys,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("stock threshold config is unavailable or corrupted") from exc
    if not isinstance(raw, Mapping):
        raise ValueError("stock threshold config must be a mapping")
    return raw


def set_stock_thresholds(
    config: Mapping[str, Any],
    product_id: str,
    minimum_quantity: int,
    target_quantity: int,
    maximum_quantity: int,
) -> dict[str, Any]:
    """Return a validated copy with explicit thresholds for one product."""
    if not isinstance(config, Mapping):
        raise ValueError("stock threshold config must be a mapping")
    if not isinstance(product_id, str) or not product_id.strip():
        raise ValueError("product_id must be a non-empty string")
    if product_id != product_id.strip():
        raise ValueError("product_id must not have surrounding whitespace")
    thresholds = StockThresholds(minimum_quantity, target_quantity, maximum_quantity)
    products = config.get("products", {})
    if not isinstance(products, Mapping):
        raise ValueError("config.products must be a mapping")
    result = dict(config)
    result["products"] = dict(products)
    result["products"][product_id.strip()] = {
        "minimum_quantity": thresholds.minimum_quantity,
        "target_quantity": thresholds.target_quantity,
        "maximum_quantity": thresholds.maximum_quantity,
    }
    return result


def remove_stock_thresholds(config: Mapping[str, Any], product_id: str) -> dict[str, Any]:
    """Return a validated copy without one product's threshold entry."""
    if not isinstance(config, Mapping):
        raise ValueError("stock threshold config must be a mapping")
    if not isinstance(product_id, str) or not product_id.strip():
        raise ValueError("product_id must be a non-empty string")
    if product_id != product_id.strip():
        raise ValueError("product_id must not have surrounding whitespace")
    products = config.get("products", {})
    if not isinstance(products, Mapping):
        raise ValueError("config.products must be a mapping")
    if product_id.strip() not in products:
        raise KeyError(product_id.strip())
    result = dict(config)
    result["products"] = dict(products)
    del result["products"][product_id.strip()]
    return result


def save_stock_threshold_config(path: str | Path, config: Mapping[str, Any]) -> None:
    """Atomically save validated threshold configuration."""
    if not isinstance(config, Mapping):
        raise ValueError("stock threshold config must be a mapping")
    products = config.get("products", {})
    if not isinstance(products, Mapping):
        raise ValueError("config.products must be a mapping")
    for product_id in products:
        stock_thresholds_from_config(config, product_id)
    try:
        contents = json.dumps(dict(config), ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    except (TypeError, ValueError) as exc:
        raise ValueError("stock threshold config is not serializable") from exc
    if len(contents) > _STOCK_THRESHOLD_CONFIG_MAX_BYTES:
        raise ValueError("stock threshold config exceeds the supported size")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
