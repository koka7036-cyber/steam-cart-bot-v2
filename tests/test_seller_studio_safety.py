from datetime import datetime, timezone

import pytest

from product_catalog import save_catalog
from product_model import Product
from services.seller_studio import SellerStudio, calculate
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_zero_cost_is_not_a_margin():
    with pytest.raises(ValueError, match="закупочную цену"):
        calculate("0", "100", "0", "10", 1)


def test_unrelated_product_cannot_prepare_listing(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        products = (
            Product("cheap", "Дешёвый", "Карты", "local", "cheap", 1, 10, "RUB", 20,
                    "key", "low", catalog_active=True),
            Product("expensive", "Дорогой", "Карты", "local", "expensive", 1000, 10, "RUB", 20,
                    "key", "low", funpay_lot_id="12345", funpay_units_per_item=1, catalog_active=True),
        )
        save_catalog(root / "products.json", products)
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        with SQLiteТорговоеХранилище(root / "trading_core.sqlite3", без_миграций=True) as store:
            store.добавить_единицы("cheap", ["synthetic"])
        studio = SellerStudio(workspace)
        draft = dict(source="local", offer="cheap", lot="expensive:FunPay", name="Тест",
                     description="Описание", price="10", fee="0", margin="10", quantity=1)
        assert any("Связь" in w for w in studio.preview(draft)["warnings"])
        proposal = studio.save(draft, True)[0]
        assert proposal["state"] == "paused"
        with pytest.raises(ValueError):
            studio.prepare_listing(proposal["id"], True)
    finally:
        workspace.close()


def test_only_confirmed_unlimited_littlefox_stock_is_accepted(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        offer = {"id": "42", "name": "Тест", "price": "10", "stock": None}
        workspace.operations()._supplier_results["littlefox"] = {
            "currency": "RUB", "updated": datetime.now(timezone.utc).isoformat(), "offers": [offer]}
        studio = SellerStudio(workspace)
        draft = dict(source="littlefox", offer="42", lot="", name="Тест", description="Описание",
                     price="20", fee="0", margin="10", quantity=1)
        assert studio.preview(draft)["warnings"]
        offer["stock_unlimited"] = True
        assert not studio.preview(draft)["warnings"]
    finally:
        workspace.close()
