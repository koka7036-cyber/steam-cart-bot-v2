"""Локальный универсальный каталог цифровых товаров."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from product_model import Product


def _to_dict(product: Product) -> dict[str, object]:
    data = asdict(product)
    data["purchase_price"] = str(product.purchase_price)
    data["sale_price"] = str(product.sale_price)
    return data


def _from_dict(data: object) -> Product:
    if not isinstance(data, dict):
        raise ValueError("product record must be an object")
    try:
        return Product(
            product_id=str(data["product_id"]), category=str(data["category"]),
            name=str(data["name"]), source=str(data["source"]),
            source_product_id=str(data["source_product_id"]),
            purchase_price=Decimal(str(data["purchase_price"])),
            sale_price=Decimal(str(data["sale_price"])), currency=str(data["currency"]),
            quantity=data["quantity"], delivery_method=str(data["delivery_method"]),
            risk_level=str(data["risk_level"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("invalid product record") from exc


def load_catalog(path: str | Path) -> tuple[Product, ...]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("catalog is unavailable or corrupted") from exc
    if not isinstance(raw, list):
        raise ValueError("catalog must contain a list")
    products = tuple(_from_dict(item) for item in raw)
    ids = [item.product_id for item in products]
    if len(ids) != len(set(ids)):
        raise ValueError("catalog contains duplicate product IDs")
    return products


def save_catalog(path: str | Path, products: tuple[Product, ...] | list[Product]) -> None:
    values = tuple(products)
    ids = [item.product_id for item in values]
    if len(ids) != len(set(ids)):
        raise ValueError("catalog contains duplicate product IDs")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump([_to_dict(item) for item in values], stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def upsert_product(products: tuple[Product, ...] | list[Product], product: Product) -> tuple[Product, ...]:
    """Добавить новый товар; существующий ID не перезаписывается молча."""
    values = tuple(products)
    if any(item.product_id == product.product_id for item in values):
        raise ValueError("product ID already exists")
    return values + (product,)


def remove_product(products: tuple[Product, ...] | list[Product], product_id: str) -> tuple[Product, ...]:
    values = tuple(products)
    result = tuple(item for item in values if item.product_id != product_id)
    if len(result) == len(values):
        raise ValueError("product ID not found")
    return result


def update_product(products: tuple[Product, ...] | list[Product], product: Product) -> tuple[Product, ...]:
    """Replace one existing product record; an unknown ID is rejected."""
    values = tuple(products)
    if not any(item.product_id == product.product_id for item in values):
        raise ValueError("product ID not found")
    return tuple(product if item.product_id == product.product_id else item for item in values)