import pytest

from product_catalog import save_catalog
from product_model import Product
from services.seller_studio import SellerStudio, calculate
from services.seller_studio_ui import workspace_navigation
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_margin_and_limits():
    assert calculate("80", "100", "5", "10", 2) == {
        "profit": "15.00", "margin": "15.00", "minimum": "94.12", "risk": False, "total": "160"}
    assert calculate("100", "100", "5", "10", 1)["risk"]
    for args in (("1", "0", "0", "0", 1), ("1", "2", "80", "20", 1), ("1e2", "2", "0", "0", 1)):
        with pytest.raises(ValueError):
            calculate(*args)


def test_local_proposal_persists_deduplicates_and_creates_inactive_draft(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        product = Product("local-test", "Тест", "Карты", "local", "local-test", 2, 10, "RUB", 20,
                          "key", "low", funpay_lot_id="12345", funpay_units_per_item=1, catalog_active=True)
        save_catalog(root / "products.json", (product,))
        from services.sqlite_trading_store import SQLiteТорговоеХранилище
        with SQLiteТорговоеХранилище(root / "trading_core.sqlite3", без_миграций=True) as store:
            store.добавить_единицы(product.product_id, ["synthetic-studio-unit"])
        studio = SellerStudio(workspace)
        summary = studio.summary()
        assert summary["stock"]["available"] == 1
        assert summary["finance"]["статус"] == "пусто"
        draft = dict(source="local", offer="local-test", lot="local-test:FunPay", name="Черновик",
                     description="Описание", price="20", fee="5", margin="10", quantity=1)
        assert not studio.preview(draft)["warnings"]
        rows = studio.save(draft, True)
        assert len(studio.save(draft, True)) == 1
        applied = studio.apply_local(rows[0]["id"], True)
        assert applied[0]["state"] == "applied"
        assert studio.apply_local(rows[0]["id"], True)[0]["product"] == applied[0]["product"]
        from product_catalog import load_catalog
        created = next(p for p in load_catalog(root / "products.json") if p.product_id == applied[0]["product"])
        assert created.catalog_active is False and created.funpay_lot_id is None
        assert created.buyer_details.description_ru == "Описание"
        binding = studio.binding_read("Playerok", "local-test")
        with pytest.raises(ValueError):
            studio.binding_save("Playerok", "local-test", "test-item", 2, binding["версия"], False)
        saved = studio.binding_save("Playerok", "local-test", "test-item", 2, binding["версия"], True)
        assert saved["лот_id"] == "test-item" and saved["единиц"] == 2
        with pytest.raises(ValueError):
            studio.binding_save("Playerok", "local-test", "other", 1, saved["версия"], True)
        with pytest.raises(ValueError):
            studio.preview(dict(draft, lot="unknown"))
        with pytest.raises(ValueError):
            studio.save(draft, False)
    finally:
        workspace.close()


def test_supplier_staleness_pauses_proposal(tmp_path):
    root = initialize_workspace(tmp_path / "profile")
    workspace = SellerWorkspace(root)
    workspace.operations()._supplier_results["gengine"] = {
        "currency": "RUB", "updated": "2000-01-01T00:00:00+00:00",
        "offers": [{"id": "42", "name": "Тест", "price": "10", "stock": 5}]}
    studio = SellerStudio(workspace)
    draft = dict(source="gengine", offer="42", lot="", name="Тест", description="Описание",
                 price="20", fee="5", margin="10", quantity=1)
    rows = studio.save(draft, True)
    assert rows[0]["state"] == "paused"
    with pytest.raises(ValueError):
        studio.apply_local(rows[0]["id"], True)


def test_navigation_preserves_existing_links():
    page = '<nav aria-label="Основная навигация" hidden><div>SC</div><section class="группа"><a href="#сводка">Главная</a><a href="#раздел-неизвестный">Еще</a></section></nav>'
    result = workspace_navigation(page)
    assert 'href="#студия-лотов"' in result and 'href="#рабочий-стол"' in result
    assert 'href="#раздел-неизвестный"' in result and 'href="#сводка"' in result
