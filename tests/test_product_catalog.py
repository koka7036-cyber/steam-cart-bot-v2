import json
from dataclasses import replace
from decimal import Decimal

import pytest

from product_catalog import (
    load_catalog, remove_product, save_catalog, set_funpay_lot_binding, upsert_product,
)
from product_model import Product


def product(product_id="p1", quantity=3):
    return Product(product_id, "cards", "Card set", "local", "source-1", Decimal("10"), Decimal("20"), "rub", quantity, "steam_trade", "low")


def test_catalog_activity_survives_storage_and_both_bindings(tmp_path):
    from product_catalog import set_playerok_item_binding

    path = tmp_path / "products.json"
    products = (
        replace(product("a", quantity=0), catalog_active=True),
        replace(product("b", quantity=5), catalog_active=False),
        product("c"),
    )
    save_catalog(path, products)
    assert load_catalog(path) == products
    records = json.loads(path.read_text(encoding="utf-8"))
    assert records[0]["catalog_active"] is True and records[1]["catalog_active"] is False
    assert "catalog_active" not in records[2]
    bound = set_funpay_lot_binding(products, "a", "12", 1)
    bound = set_playerok_item_binding(bound, "b", "item", 5)
    assert [row.catalog_active for row in bound] == [True, False, None]
    for invalid in ("false", 1, 0, [], {}):
        records[0]["catalog_active"] = invalid
        path.write_text(json.dumps(records), encoding="utf-8")
        with pytest.raises(ValueError):
            load_catalog(path)


def test_catalog_round_trip_is_atomic(tmp_path):
    path = tmp_path / "catalog.json"
    save_catalog(path, [product()])
    loaded = load_catalog(path)
    assert loaded[0].product_id == "p1"
    assert loaded[0].purchase_price == Decimal("10")


def test_catalog_round_trip_preserves_explicit_funpay_lot_binding(tmp_path):
    path = tmp_path / "catalog.json"
    bound = Product("p1", "cards", "Card set", "local", "source-1", 10, 20, "RUB", 3,
                    "steam_trade", "low", "123456", 5)
    save_catalog(path, [bound])
    assert load_catalog(path)[0].funpay_lot_id == "123456"
    assert load_catalog(path)[0].funpay_sets_per_item == 5


def test_catalog_loads_legacy_product_without_funpay_binding(tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text(
        '[{"product_id":"p1","category":"cards","name":"Card set",'
        '"source":"local","source_product_id":"source-1","purchase_price":"10",'
        '"sale_price":"20","currency":"RUB","quantity":3,'
        '"delivery_method":"steam_trade","risk_level":"low"}]',
        encoding="utf-8",
    )
    product = load_catalog(path)[0]
    assert product.funpay_lot_id is None
    assert product.funpay_sets_per_item is None


def test_catalog_rejects_funpay_lot_bound_to_multiple_products(tmp_path):
    first = Product("p1", "cards", "One", "local", "src1", 1, 2, "RUB", 1,
                    "manual", "low", "123456", 1)
    second = Product("p2", "cards", "Two", "local", "src2", 1, 2, "RUB", 1,
                     "manual", "low", "123456", 5)
    with pytest.raises(ValueError, match="FunPay lot"):
        save_catalog(tmp_path / "catalog.json", [first, second])


def test_funpay_lot_binding_updates_only_the_selected_product():
    original = product("p1")
    other = product("p2")
    updated = set_funpay_lot_binding((original, other), "p1", "123456", 5)
    assert updated[0].funpay_lot_id == "123456"
    assert updated[0].funpay_sets_per_item == 5
    assert updated[0].quantity == original.quantity
    assert updated[1] is other


def test_funpay_lot_binding_can_be_removed_without_changing_other_fields():
    original = Product("p1", "cards", "Card set", "local", "source-1", 10, 20, "RUB", 3,
                       "steam_trade", "low", "123456", 1)
    updated = set_funpay_lot_binding((original,), "p1", None, None)[0]
    assert updated.funpay_lot_id is None
    assert updated.funpay_sets_per_item is None
    assert updated.purchase_price == original.purchase_price
    assert updated.quantity == original.quantity


def test_funpay_lot_binding_rejects_duplicate_lot_and_missing_product():
    first = Product("p1", "cards", "One", "local", "src1", 1, 2, "RUB", 1,
                    "manual", "low", "123456", 1)
    second = product("p2")
    with pytest.raises(ValueError, match="already bound"):
        set_funpay_lot_binding((first, second), "p2", "123456", 5)
    with pytest.raises(ValueError, match="not found"):
        set_funpay_lot_binding((first,), "missing", "654321", 1)


def test_funpay_lot_binding_rejects_duplicate_after_lot_id_normalization():
    first = Product("p1", "cards", "One", "local", "src1", 1, 2, "RUB", 1,
                    "manual", "low", "123456", 1)
    second = product("p2")

    with pytest.raises(ValueError, match="already bound"):
        set_funpay_lot_binding((first, second), "p2", "00123456", 5)


def test_playerok_binding_round_trips_and_requires_unique_exact_listing_id(tmp_path):
    from product_catalog import set_playerok_item_binding
    first, second = product("p1"), product("p2")
    updated = set_playerok_item_binding((first, second), "p1", "listing-A", 5)
    path = tmp_path / "catalog.json"
    save_catalog(path, updated)
    assert load_catalog(path)[0].playerok_item_id == "listing-A"
    with pytest.raises(ValueError, match="already bound"):
        set_playerok_item_binding(updated, "p2", "listing-A", 1)


def test_failed_catalog_replace_preserves_original_and_cleans_temporary_file(tmp_path, monkeypatch):
    import product_catalog

    path = tmp_path / "catalog.json"
    save_catalog(path, [product()])
    original = path.read_bytes()

    def fail_replace(*_args):
        raise PermissionError("synthetic replace failure")

    monkeypatch.setattr(product_catalog.os, "replace", fail_replace)
    with pytest.raises(PermissionError):
        product_catalog.save_catalog(path, [product("p2")])

    assert path.read_bytes() == original
    assert list(tmp_path.glob(".catalog.json.*")) == []


def test_corrupt_catalog_fails_closed(tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        load_catalog(path)


def test_catalog_rejects_duplicate_json_fields_in_product_record(tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text(
        '[{"product_id":"p1","product_id":"p2","category":"cards",'
        '"name":"Card","source":"local","source_product_id":"src",'
        '"purchase_price":"1","sale_price":"2","currency":"RUB",'
        '"quantity":1,"delivery_method":"manual","risk_level":"low"}]',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        load_catalog(path)


def test_oversized_catalog_is_rejected_before_parsing(tmp_path):
    path = tmp_path / "catalog.json"
    path.write_bytes(b" " * (8 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="exceeds the supported size"):
        load_catalog(path)


def test_catalog_refuses_to_save_a_file_over_its_load_limit(tmp_path):
    path = tmp_path / "catalog.json"
    oversized = product()
    oversized = Product(
        oversized.product_id, oversized.category, "x" * (8 * 1024 * 1024),
        oversized.source, oversized.source_product_id, oversized.purchase_price,
        oversized.sale_price, oversized.currency, oversized.quantity,
        oversized.delivery_method, oversized.risk_level,
    )

    with pytest.raises(ValueError, match="exceeds the supported size"):
        save_catalog(path, [oversized])
    assert not path.exists()


@pytest.mark.parametrize("field", ("product_id", "name", "currency", "delivery_method", "risk_level"))
def test_catalog_rejects_null_required_fields_instead_of_coercing_them(tmp_path, field):
    import json

    record = {
        "product_id": "p1", "category": "cards", "name": "Card set",
        "source": "local", "source_product_id": "source-1",
        "purchase_price": "10", "sale_price": "20", "currency": "RUB",
        "quantity": 3, "delivery_method": "steam_trade", "risk_level": "low",
    }
    record[field] = None
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps([record]), encoding="utf-8")

    with pytest.raises(ValueError, match="invalid product record"):
        load_catalog(path)


def test_duplicate_ids_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        save_catalog(tmp_path / "catalog.json", [product(), product()])


def test_add_and_remove_product_are_explicit():
    products = upsert_product((), product())
    assert len(products) == 1
    with pytest.raises(ValueError):
        upsert_product(products, product())
    with pytest.raises(ValueError, match="non-zero quantity"):
        remove_product(products, "p1")
    assert remove_product((product(quantity=0),), "p1") == ()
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


@pytest.mark.parametrize("invalid_price", ("NaN", "Infinity", "-Infinity"))
@pytest.mark.parametrize("field", ("purchase_price", "sale_price"))
def test_product_rejects_non_finite_prices(invalid_price, field):
    values = {
        "product_id": "p1",
        "category": "cards",
        "name": "Card set",
        "source": "local",
        "source_product_id": "source-1",
        "purchase_price": Decimal("10"),
        "sale_price": Decimal("20"),
        "currency": "RUB",
        "quantity": 1,
        "delivery_method": "manual",
        "risk_level": "low",
    }
    values[field] = invalid_price

    with pytest.raises(ValueError, match="prices must be non-negative"):
        Product(**values)


@pytest.mark.parametrize("currency", (None, 1, True))
def test_product_rejects_non_string_currency(currency):
    values = {
        "product_id": "p1",
        "category": "cards",
        "name": "Card set",
        "source": "local",
        "source_product_id": "source-1",
        "purchase_price": Decimal("10"),
        "sale_price": Decimal("20"),
        "currency": currency,
        "quantity": 1,
        "delivery_method": "manual",
        "risk_level": "low",
    }

    with pytest.raises(ValueError, match="currency must be a non-empty string"):
        Product(**values)

def test_digital_bindings_round_trip_switch_and_remove_without_changing_legacy_format(tmp_path):
    from product_catalog import (
        catalog_record, set_funpay_units_binding, set_playerok_item_binding,
        set_playerok_units_binding,
    )

    first, second = product("p1"), product("p2")
    old_record = catalog_record(first)
    assert "funpay_units_per_item" not in old_record
    assert "playerok_units_per_item" not in old_record
    legacy = set_funpay_lot_binding((first, second), "p1", "123", 5)
    legacy = set_playerok_item_binding(legacy, "p1", "listing", 1)
    digital = set_funpay_units_binding(legacy, "p1", "000123", 7)
    digital = set_playerok_units_binding(digital, "p1", "listing", 12)
    assert digital[0].funpay_lot_id == "123"
    assert digital[0].funpay_sets_per_item is None
    assert digital[0].playerok_sets_per_item is None
    assert (digital[0].funpay_units_per_item, digital[0].playerok_units_per_item) == (7, 12)
    assert digital[1] == second
    path = tmp_path / "products.json"
    save_catalog(path, digital)
    assert load_catalog(path) == digital
    restored = set_funpay_lot_binding(digital, "p1", "123", 1)
    restored = set_playerok_item_binding(restored, "p1", "listing", 5)
    assert restored[0].funpay_units_per_item is None
    assert restored[0].playerok_units_per_item is None
    removed = set_funpay_units_binding(digital, "p1", None, None)
    removed = set_playerok_units_binding(removed, "p1", None, None)
    assert removed == (first, second)


def test_digital_bindings_reject_duplicate_ids_and_missing_products():
    from product_catalog import set_funpay_units_binding, set_playerok_units_binding

    values = (product("p1"), product("p2"))
    values = set_funpay_units_binding(values, "p1", "123", 4)
    values = set_playerok_units_binding(values, "p1", "listing", 8)
    with pytest.raises(ValueError, match="already bound"):
        set_funpay_units_binding(values, "p2", "000123", 2)
    with pytest.raises(ValueError, match="already bound"):
        set_playerok_units_binding(values, "p2", "listing", 2)
    with pytest.raises(ValueError, match="not found"):
        set_funpay_units_binding(values, "missing", "456", 2)
    with pytest.raises(ValueError, match="not found"):
        set_playerok_units_binding(values, "missing", "other", 2)
    with pytest.raises(ValueError):
        set_funpay_units_binding(values, "p1", None, 2)
    with pytest.raises(ValueError):
        set_playerok_units_binding(values, "p1", None, 2)


def test_digital_catalog_rejects_duplicate_bindings_across_legacy_and_units(tmp_path):
    from product_catalog import set_playerok_item_binding, set_playerok_units_binding
    from product_catalog import set_funpay_units_binding

    values = set_funpay_lot_binding((product("p1"), product("p2")), "p1", "123", 1)
    values = set_playerok_item_binding(values, "p1", "listing", 5)
    with pytest.raises(ValueError, match="already bound"):
        set_funpay_units_binding(values, "p2", "123", 7)
    with pytest.raises(ValueError, match="already bound"):
        set_playerok_units_binding(values, "p2", "listing", 9)
    bad = replace(values[1], funpay_lot_id="123", funpay_units_per_item=7)
    with pytest.raises(ValueError, match="FunPay lot"):
        save_catalog(tmp_path / "invalid.json", (values[0], bad))
