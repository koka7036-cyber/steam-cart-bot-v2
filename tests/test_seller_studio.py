import pytest


def test_disk_acceptance_uses_canonical_temp_directory(tmp_path, monkeypatch):
    from services.seller_acceptance import check_seller_workspace
    redirected = tmp_path / ".." / tmp_path.name
    monkeypatch.setattr("services.seller_acceptance.gettempdir", lambda: str(redirected))
    check_seller_workspace()

from product_catalog import save_catalog
from product_model import Product
from services.seller_studio import SellerStudio, calculate
from services.seller_studio_ui import workspace_navigation
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_margin_and_limits():
    assert calculate("80", "100", "5", "10", 2) == {
        "profit": "30.00", "margin": "15.00", "minimum": "94.12", "risk": False, "total": "160"}
    assert calculate("100", "100", "5", "10", 1)["risk"]
    for args in (("1", "0", "0", "0", 1), ("1", "2", "80", "20", 1), ("1e2", "2", "0", "0", 1)):
        with pytest.raises(ValueError):
            calculate(*args)


def test_profit_is_for_entire_quantity_before_rounding():
    figures = calculate("1", "1.01", "0.5", "0", 3)
    assert figures["profit"] == "0.01"
    assert figures["margin"] == "0.49"
    assert figures["total"] == "3"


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


def test_listing_action_requires_confirmation_and_only_simulates_synthetic_listing(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        workspace.operations().sandbox_queue("seed")
        studio = SellerStudio(workspace)
        draft = dict(source="local", offer="sandbox-queue-product", lot="sandbox-queue-product:FunPay",
                     name="Тест", description="Описание", price="3", fee="0", margin="10", quantity=1)
        proposal = studio.save(draft, True)[0]["id"]
        with pytest.raises(ValueError):
            studio.prepare_listing(proposal, False)
        action = studio.prepare_listing(proposal, True)[0]
        second = studio.save(dict(draft, price="4"), True)[0]["id"]
        second_action = studio.prepare_listing(second, True)[0]
        assert next(a for a in studio.prepare_listing(proposal, True) if a["proposal"] == proposal)["id"] == action["id"]
        with pytest.raises(ValueError):
            SellerStudio(SellerWorkspace(root)).execute_listing_sandbox(action["id"], True)
        with pytest.raises(ValueError):
            studio.execute_listing_sandbox(action["id"], False)
        result = next(a for a in studio.execute_listing_sandbox(action["id"], True) if a["id"] == action["id"])
        assert result["state"] == "simulated" and result["receipt"].startswith("sandbox:")
        assert next(a for a in SellerStudio(workspace).execute_listing_sandbox(action["id"], True)
                    if a["id"] == action["id"]) == result
        import sqlite3
        with sqlite3.connect(studio.path) as db:
            assert db.execute("SELECT COUNT(*),MAX(revision) FROM sandbox_listings").fetchone() == (1, 1)
        with pytest.raises(ValueError):
            studio.execute_listing_sandbox(second_action["id"], True)
        studio.prepare_listing(second, True)
        studio.execute_listing_sandbox(second_action["id"], True)
        with sqlite3.connect(studio.path) as db:
            assert db.execute("SELECT COUNT(*),MAX(revision) FROM sandbox_listings").fetchone() == (1, 2)
    finally:
        workspace.close()


def test_listing_action_blocks_unverified_or_changed_offer(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    try:
        workspace.operations().sandbox_queue("seed")
        studio = SellerStudio(workspace)
        draft = dict(source="local", offer="sandbox-queue-product", lot="", name="Тест",
                     description="Описание", price="3", fee="0", margin="10", quantity=1)
        proposal = studio.save(draft, True)[0]["id"]
        with pytest.raises(ValueError):
            studio.prepare_listing(proposal, True)
        draft["lot"] = "sandbox-queue-product:FunPay"
        proposal = studio.save(draft, True)[0]["id"]
        action = studio.prepare_listing(proposal, True)[0]
        from product_catalog import load_catalog
        from dataclasses import replace
        products = load_catalog(root / "products.json")
        save_catalog(root / "products.json", tuple(replace(p, sale_price=4) for p in products))
        with pytest.raises(ValueError):
            studio.execute_listing_sandbox(action["id"], True)
    finally:
        workspace.close()
