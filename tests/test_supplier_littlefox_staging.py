"""Проверки подготовки LittleFox на синтетическом каталоге."""
from dataclasses import replace
from decimal import Decimal

import pytest

from services.supplier_catalog_staging import StagingConflict, SupplierCatalogStaging
from services.supplier_littlefox_staging import prepare_littlefox_staging, save_littlefox_staging
from supplier_model import СтупеньОптовойЦены, ТоварПоставщика


def item(**changes):
    base = ТоварПоставщика(
        "LittleFox", "42", "Тестовый ключ", Decimal("19.99"), "RUB", 8,
        (СтупеньОптовойЦены(5, Decimal("17.25"), "RUB", 1725),
         СтупеньОптовойЦены(10, Decimal("15.00"), "RUB", 1500)),
        "7", "Ключи", "Тестовое описание",
    )
    return replace(base, **changes)


def mapping(**changes):
    return {"product_id": "local-42", "category": "Ключи", "sale_price": "30",
            "currency": "RUB", "delivery_method": "key", "risk_level": "manual", **changes}


@pytest.fixture
def staging(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return SupplierCatalogStaging(tmp_path, lambda _: (), lambda: ())


@pytest.mark.parametrize("quantity,unit,total,threshold,availability", [
    (1, 1999, 1999, None, "available"),
    (5, 1725, 8625, 5, "available"),
    (8, 1725, 13800, 5, "available"),
    (10, 1500, 15000, 10, "insufficient"),
])
def test_quote_uses_exact_tier_without_creating_stock(staging, tmp_path, quantity, unit, total, threshold, availability):
    preview = prepare_littlefox_staging(staging, [item()], "LittleFox", "42", mapping(), quantity)
    assert preview["quote"] == {"quantity": quantity, "unit_price_kopeks": unit,
                                "total_kopeks": total, "currency": "RUB",
                                "availability": availability, "tier_minimum": threshold}
    assert preview["product"]["quantity"] == 0
    assert Decimal(preview["product"]["purchase_price"]) == Decimal("19.99")
    assert preview["product"].get("catalog_active") is None
    assert not (tmp_path / "var").exists()


def test_unknown_stock_is_not_confirmed(staging):
    preview = prepare_littlefox_staging(staging, [item(доступно=None)], "LittleFox", "42", mapping())
    assert preview["quote"]["availability"] == "unknown"


def test_confirmation_revision_and_duplicate_checks(staging):
    catalog = [item()]
    preview = prepare_littlefox_staging(staging, catalog, "LittleFox", "42", mapping(), 5)
    revision = preview["revision"]
    with pytest.raises(ValueError):
        save_littlefox_staging(staging, catalog, "LittleFox", "42", mapping(), 5, revision, confirm=False)
    changed = [item(оптовые_цены=(СтупеньОптовойЦены(5, Decimal("17.24"), "RUB", 1724),))]
    for source, fields, qty in ((changed, mapping(), 5), (catalog, mapping(sale_price="31"), 5),
                                 (catalog, mapping(), 6), ([item(доступно=7)], mapping(), 5)):
        with pytest.raises(StagingConflict):
            save_littlefox_staging(staging, source, "LittleFox", "42", fields, qty, revision, confirm=True)
    assert staging.records() == []
    result = save_littlefox_staging(staging, catalog, "LittleFox", "42", mapping(), 5, revision, confirm=True)
    assert result == preview
    assert staging.records()[0]["product"]["quantity"] == 0
    with pytest.raises(StagingConflict):
        prepare_littlefox_staging(staging, catalog, "LittleFox", "42", mapping(), 5)


@pytest.mark.parametrize("catalog,source,identity,quantity", [
    ([item()], "LittleFox", "042", 1),
    ([item()], "LittleFox", "2147483648", 1),
    ([item()], "Other", "42", 1),
    ([item(), item()], "LittleFox", "42", 1),
    ([item(цена_единицы=Decimal("19.999"))], "LittleFox", "42", 1),
    ([item(цена_единицы=Decimal("0"))], "LittleFox", "42", 1),
    ([item(валюта="USD", оптовые_цены=())], "LittleFox", "42", 1),
    ([item()], "LittleFox", "42", True),
    ([item()], "LittleFox", "42", 101),
])
def test_invalid_catalog_or_request_is_rejected(staging, catalog, source, identity, quantity):
    with pytest.raises(ValueError):
        prepare_littlefox_staging(staging, catalog, source, identity, mapping(), quantity)
    assert staging.records() == []


def test_documented_catalog_adapter_feeds_staging(staging):
    from supplier_http import LittleFoxCatalogAdapter

    raw = {"id": 42, "name": "Товар", "price": "199.00", "currency": "RUB",
           "stock": 12, "stock_unlimited": False, "category": {"id": 3, "name": "Подписки"},
           "wholesale_tiers": [{"min_quantity": 5, "unit_price": "179.00",
                                "unit_price_kopeks": 17900, "currency": "RUB"}]}
    catalog = [LittleFoxCatalogAdapter().normalize_item("LittleFox", raw)]
    preview = prepare_littlefox_staging(staging, catalog, "LittleFox", "42", mapping(), 5)
    assert preview["quote"]["total_kopeks"] == 89500
    assert preview["supplier_metadata"]["category_id"] == "3"
    assert preview["product"]["quantity"] == 0
