from datetime import datetime, timezone

import pytest

from product_catalog import load_catalog
from services.catalog_product_editor import CatalogProductEditor
from services.seller_studio import SellerStudio
from services.seller_workspace import SellerWorkspace, initialize_workspace
from services.supplier_readonly import read_supplier
from tests.test_supplier_readonly import Response


def test_full_catalog_can_be_selected_and_linked_locally(tmp_path):
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs.get("params")))
        if url.endswith("/me"):
            return Response({"ok": True, "data": {"api_access": "enabled"}})
        page = kwargs["params"]["page"]
        start, stop = (1, 101) if page == 1 else (101, 131)
        items = [{"id": i, "name": f"Карточка {i}", "price": "12.50", "currency": "RUB",
                  "stock": i, "stock_unlimited": False} for i in range(start, stop)]
        return Response({"ok": True, "data": {"page": page, "limit": 100, "total": 130,
                        "pages": 2, "has_more": page == 1, "items": items}})

    catalog = read_supplier("littlefox", "synthetic", "RUB", get=get)
    assert catalog["count"] == len(catalog["offers"]) == 130
    assert [params["page"] for url, params in calls if url.endswith("/products")] == [1, 2]
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        workspace.operations()._supplier_results["littlefox"] = dict(
            catalog, updated=datetime.now(timezone.utc).isoformat())
        studio = SellerStudio(workspace)
        draft = dict(source="littlefox", offer="125", lot="", name="Карточка 125",
                     description="Описание", price="20", fee="5", margin="10", quantity=1)
        assert studio.preview(draft)["offer"]["stock"] == 125
        proposal = studio.save(draft, True)[0]["id"]
        applied = studio.apply_local(proposal, True)[0]
        product = load_catalog(root / "products.json")[0]
        assert applied["state"] == "applied" and product.product_id == applied["product"]
        assert (product.source, product.source_product_id) == ("LittleFox", "125")
        assert product.catalog_active is False and product.quantity == 0
        assert studio.apply_local(proposal, True)[0]["product"] == product.product_id
        # Второй черновик того же предложения не создаёт дубликат поставщика.
        second = studio.save(dict(draft, price="21"), True)[0]["id"]
        with pytest.raises(ValueError, match="уже присутствует"):
            studio.apply_local(second, True)
        assert len(load_catalog(root / "products.json")) == 1
        editor = CatalogProductEditor(root / "products.json", root / "var" / "digital-binding-history")
        snapshot = editor.read(product.product_id)
        assert snapshot["черновик_редактируемый"]
        details = dict(purchase_price="12.50", sale_price="22", currency="RUB",
                       delivery_method="key", risk_level="medium")
        editor.update_draft(product.product_id, details, snapshot["версия"])
        updated = load_catalog(root / "products.json")[0]
        assert updated.source_product_id == "125" and str(updated.sale_price) == "22"
    finally:
        workspace.close()
