"""Explicit product identity resolution for the existing Steam inventory model.

This module only resolves an explicitly configured product identity. It does
not infer product IDs from Steam names, create purchases, replenish stock, or
change delivery behaviour.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class ProductIdentity:
    """Stable identity linking a sellable product to its inventory source."""

    product_id: str
    source: str
    source_product_id: str
    name: str
    inventory_key: str

    def __post_init__(self) -> None:
        for field_name in (
            "product_id",
            "source",
            "source_product_id",
            "name",
            "inventory_key",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")


def product_identity_from_config(
    config: Mapping[str, Any],
    inventory_key: str,
) -> ProductIdentity | None:
    """Resolve one explicit inventory-to-product mapping.

    Expected shape:
        {
            "products": {
                "<product_id>": {
                    "source": "steam",
                    "source_product_id": "...",
                    "name": "...",
                    "inventory_key": "...",
                }
            }
        }

    No product ID is inferred from an inventory name. Missing mappings return
    None; malformed mappings are rejected.
    """
    if not isinstance(inventory_key, str) or not inventory_key.strip():
        raise ValueError("inventory_key must be a non-empty string")

    products = config.get("products", {})
    if not isinstance(products, Mapping):
        raise ValueError("config.products must be a mapping")

    matches: list[ProductIdentity] = []
    for product_id, raw in products.items():
        if not isinstance(product_id, str) or not product_id.strip():
            raise ValueError("product_id must be a non-empty string")
        if not isinstance(raw, Mapping):
            raise ValueError("product definition must be a mapping")

        configured_key = raw.get("inventory_key")
        if configured_key != inventory_key:
            continue

        matches.append(
            ProductIdentity(
                product_id=product_id,
                source=raw.get("source", ""),
                source_product_id=raw.get("source_product_id", ""),
                name=raw.get("name", ""),
                inventory_key=configured_key,
            )
        )

    if len(matches) > 1:
        raise ValueError(
            f"multiple products are mapped to inventory_key {inventory_key!r}"
        )

    return matches[0] if matches else None
