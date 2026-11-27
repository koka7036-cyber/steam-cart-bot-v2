from decimal import Decimal

import pytest

from product_catalog import load_catalog, remove_product, save_catalog, upsert_product
from product_model import Product


def product(product_id="p1"):
    return Product(product_id, "cards", "Card set", "local", "source-1", Decimal("10"), Decimal("20"), "rub", 3, "steam_trade", "low")


def test_catalog_round_trip_is_atomic(tmp_path):
    path = tmp_path / "catalog.json"
    save_catalog(path, [product()])
    loaded = load_catalog(path)
    assert loaded[0].product_id == "p1"
    assert loaded[0].purchase_price == Decimal("10")


def test_corrupt_catalog_fails_closed(tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        load_catalog(path)


def test_duplicate_ids_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        save_catalog(tmp_path / "catalog.json", [product(), product()])


def test_add_and_remove_product_are_explicit():
    products = upsert_product((), product())
    assert len(products) == 1
    with pytest.raises(ValueError):
        upsert_product(products, product())
    assert remove_product(products, "p1") == ()
    with pytest.raises(ValueError):
        remove_product(products, "missing")


def test_update_product_replaces_only_matching_record():
    from product_catalog import update_product
    other = Product("p2", "cards", "Other", "local", "source-2", Decimal("1"), Decimal("2"), "rub", 1, "steam_trade", "low")
    updated = update_product((product(), other), Product("p1", "cards", "Updated", "local", "source-1", Decimal("11"), Decimal("22"), "rub", 4, "steam_trade", "low"))
    assert updated[0].name == "Updated"
    assert updated[1] == other


def test_update_missing_product_is_rejected():
    from product_catalog import update_product
    with pytest.raises(ValueError):
        update_product((), product())