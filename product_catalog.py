"""Локальный универсальный каталог цифровых товаров."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from product_model import Product

_CATALOG_MAX_BYTES = 8 * 1024 * 1024


def _json_object_without_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def catalog_record(product: Product) -> dict[str, object]:
    """Сохранить прежнее представление записей и ревизии без отметки активности."""
    data = asdict(product)
    if not product.local_draft_editable:
        del data["local_draft_editable"]
    if product.catalog_active is None:
        del data["catalog_active"]
    # Отсутствующие новые поля не должны менять старые ревизии каталога.
    for field in ("funpay_units_per_item", "playerok_units_per_item", "buyer_details"):
        if data[field] is None:
            del data[field]
    data["purchase_price"] = str(product.purchase_price)
    data["sale_price"] = str(product.sale_price)
    return data


def _from_dict(data: object) -> Product:
    if not isinstance(data, dict):
        raise ValueError("product record must be an object")
    try:
        return Product(
            product_id=data["product_id"], category=data["category"],
            name=data["name"], source=data["source"],
            source_product_id=data["source_product_id"],
            purchase_price=data["purchase_price"],
            sale_price=data["sale_price"], currency=data["currency"],
            quantity=data["quantity"], delivery_method=data["delivery_method"],
            risk_level=data["risk_level"],
            funpay_lot_id=data.get("funpay_lot_id"),
            funpay_sets_per_item=data.get("funpay_sets_per_item"),
            playerok_item_id=data.get("playerok_item_id"),
            playerok_sets_per_item=data.get("playerok_sets_per_item"),
            catalog_active=data.get("catalog_active"),
            funpay_units_per_item=data.get("funpay_units_per_item"),
            playerok_units_per_item=data.get("playerok_units_per_item"),
            buyer_details=data.get("buyer_details"),
            local_draft_editable=data.get("local_draft_editable", False),
        )
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("invalid product record") from exc


def load_catalog(path: str | Path, *, missing_ok: bool = True) -> tuple[Product, ...]:
    try:
        with Path(path).open("rb") as stream:
            contents = stream.read(_CATALOG_MAX_BYTES + 1)
    except FileNotFoundError:
        if not missing_ok:
            raise ValueError("Файл каталога отсутствует") from None
        return ()
    except OSError as exc:
        raise ValueError("catalog is unavailable or corrupted") from exc
    if len(contents) > _CATALOG_MAX_BYTES:
        raise ValueError("catalog exceeds the supported size")
    try:
        raw = json.loads(
            contents.decode("utf-8"),
            object_pairs_hook=_json_object_without_duplicate_keys,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("catalog is unavailable or corrupted") from exc
    if not isinstance(raw, list):
        raise ValueError("catalog must contain a list")
    products = tuple(_from_dict(item) for item in raw)
    ids = [item.product_id for item in products]
    if len(ids) != len(set(ids)):
        raise ValueError("catalog contains duplicate product IDs")
    lot_ids = [item.funpay_lot_id for item in products if item.funpay_lot_id is not None]
    if len(lot_ids) != len(set(lot_ids)):
        raise ValueError("catalog binds a FunPay lot to multiple products")
    playerok_ids = [item.playerok_item_id for item in products if item.playerok_item_id is not None]
    if len(playerok_ids) != len(set(playerok_ids)):
        raise ValueError("catalog binds a Playerok item to multiple products")
    return products


def catalog_activity(products: tuple[Product, ...] | list[Product]) -> dict[str, int]:
    """Сводка явных отметок для всего локального каталога до фильтрации."""
    active = sum(item.catalog_active is True for item in products)
    inactive = sum(item.catalog_active is False for item in products)
    return {
        "всего": len(products),
        "активны": active,
        "неактивны": inactive,
        "без_статуса": len(products) - active - inactive,
    }


def save_catalog(path: str | Path, products: tuple[Product, ...] | list[Product]) -> None:
    values = tuple(products)
    ids = [item.product_id for item in values]
    if len(ids) != len(set(ids)):
        raise ValueError("catalog contains duplicate product IDs")
    lot_ids = [item.funpay_lot_id for item in values if item.funpay_lot_id is not None]
    if len(lot_ids) != len(set(lot_ids)):
        raise ValueError("catalog binds a FunPay lot to multiple products")
    playerok_ids = [item.playerok_item_id for item in values if item.playerok_item_id is not None]
    if len(playerok_ids) != len(set(playerok_ids)):
        raise ValueError("catalog binds a Playerok item to multiple products")
    try:
        contents = json.dumps([catalog_record(item) for item in values], ensure_ascii=False, indent=2).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("catalog is not serializable") from exc
    if len(contents) > _CATALOG_MAX_BYTES:
        raise ValueError("catalog exceeds the supported size")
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


def upsert_product(products: tuple[Product, ...] | list[Product], product: Product) -> tuple[Product, ...]:
    """Добавить новый товар; существующий ID не перезаписывается молча."""
    values = tuple(products)
    if any(item.product_id == product.product_id for item in values):
        raise ValueError("product ID already exists")
    return values + (product,)


def remove_product(products: tuple[Product, ...] | list[Product], product_id: str) -> tuple[Product, ...]:
    values = tuple(products)
    target = next((item for item in values if item.product_id == product_id), None)
    if target is None:
        raise ValueError("product ID not found")
    if target.quantity > 0:
        raise ValueError("product has non-zero quantity")
    result = tuple(item for item in values if item.product_id != product_id)
    return result


def update_product(products: tuple[Product, ...] | list[Product], product: Product) -> tuple[Product, ...]:
    """Replace one existing product record; an unknown ID is rejected."""
    values = tuple(products)
    if not any(item.product_id == product.product_id for item in values):
        raise ValueError("product ID not found")
    return tuple(product if item.product_id == product.product_id else item for item in values)


def set_funpay_lot_binding(
    products: tuple[Product, ...] | list[Product],
    product_id: str,
    lot_id: str | None,
    sets_per_item: int | None,
) -> tuple[Product, ...]:
    """Set or remove one explicit FunPay lot mapping in the local catalog."""
    values = tuple(products)
    current = next((item for item in values if item.product_id == product_id), None)
    if current is None:
        raise ValueError("product ID not found")
    updated = replace(current, funpay_lot_id=lot_id, funpay_sets_per_item=sets_per_item,
                      funpay_units_per_item=None)
    if lot_id is not None and any(
        item.product_id != product_id and item.funpay_lot_id == updated.funpay_lot_id
        for item in values
    ):
        raise ValueError("FunPay lot is already bound to another product")
    return tuple(updated if item.product_id == product_id else item for item in values)


def set_playerok_item_binding(
    products: tuple[Product, ...] | list[Product],
    product_id: str,
    item_id: str | None,
    sets_per_item: int | None,
) -> tuple[Product, ...]:
    """Set or remove one exact Playerok listing mapping in the local catalog."""
    values = tuple(products)
    current = next((item for item in values if item.product_id == product_id), None)
    if current is None:
        raise ValueError("product ID not found")
    updated = replace(current, playerok_item_id=item_id, playerok_sets_per_item=sets_per_item,
                      playerok_units_per_item=None)
    if item_id is not None and any(
        item.product_id != product_id and item.playerok_item_id == updated.playerok_item_id
        for item in values
    ):
        raise ValueError("Playerok item is already bound to another product")
    return tuple(updated if item.product_id == product_id else item for item in values)

def set_funpay_units_binding(
    products: tuple[Product, ...] | list[Product],
    product_id: str,
    lot_id: str | None,
    units_per_item: int | None,
) -> tuple[Product, ...]:
    """Привязать количество единиц FunPay или снять привязку."""
    values = tuple(products)
    current = next((item for item in values if item.product_id == product_id), None)
    if current is None:
        raise ValueError("product ID not found")
    updated = replace(current, funpay_lot_id=lot_id, funpay_sets_per_item=None,
                      funpay_units_per_item=units_per_item)
    if lot_id is not None and any(
        item.product_id != product_id and item.funpay_lot_id == updated.funpay_lot_id
        for item in values
    ):
        raise ValueError("FunPay lot is already bound to another product")
    return tuple(updated if item.product_id == product_id else item for item in values)


def set_playerok_units_binding(
    products: tuple[Product, ...] | list[Product],
    product_id: str,
    item_id: str | None,
    units_per_item: int | None,
) -> tuple[Product, ...]:
    """Привязать количество единиц Playerok или снять привязку."""
    values = tuple(products)
    current = next((item for item in values if item.product_id == product_id), None)
    if current is None:
        raise ValueError("product ID not found")
    updated = replace(current, playerok_item_id=item_id, playerok_sets_per_item=None,
                      playerok_units_per_item=units_per_item)
    if item_id is not None and any(
        item.product_id != product_id and item.playerok_item_id == updated.playerok_item_id
        for item in values
    ):
        raise ValueError("Playerok item is already bound to another product")
    return tuple(updated if item.product_id == product_id else item for item in values)
