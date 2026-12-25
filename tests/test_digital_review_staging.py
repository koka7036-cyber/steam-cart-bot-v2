"""Проверки отдельного журнала ручной сверки без выдачи."""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from product_model import Product
from services.digital_review_staging import DigitalReviewStaging, ReviewConflict


def product(**overrides):
    fields = dict(product_id="key-1", category="Ключи", name="Ключ", source="local",
                  source_product_id="key-1", purchase_price=1, sale_price=2, currency="RUB",
                  quantity=10, delivery_method="key", risk_level="low", catalog_active=True,
                  funpay_lot_id="123", funpay_units_per_item=3,
                  playerok_item_id="item-1", playerok_units_per_item=3)
    return Product(**(fields | overrides))


@pytest.fixture
def setup():
    records = {
        ("FunPay", "ABCD"): {"funpay_order_number": "ABCD", "key": "fp-order-ABCD", "status": "awaiting_input"},
        ("Playerok", "deal-1"): {"deal_id": "deal-1", "item_id": "item-1", "platform_status": "paid",
                                  "fulfillment_status": "needs_review", "sets": None},
    }
    catalog = [product()]
    return records, catalog


def make(project, setup):
    records, catalog = setup
    return DigitalReviewStaging(project=project, read_record=lambda p, i: records.get((p, i)),
                                read_catalog=lambda: catalog)


def status(service, platform="FunPay", order="ABCD"):
    return service.operate({"action": "status", "площадка": platform, "заказ_id": order})


def save(service, revision, platform="FunPay", order="ABCD", lot="123", sales=2, **extra):
    return service.operate({"action": "save", "площадка": platform, "заказ_id": order, "лот_id": lot,
                            "продаж": sales, "версия": revision, "подтверждение": True} | extra)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return tmp_path


def test_status_never_creates_store_and_marks_are_persistent(project, setup):
    service = make(project, setup)
    first = status(service)
    assert first["отметка"] is None
    assert len(first["версия"]) == 64
    assert not (project / "var").exists()
    saved = save(service, first["версия"])
    assert saved["отметка"]["количество"] == 6
    assert saved["отметка"]["товар_id"] == "key-1"
    assert saved["версия"] != first["версия"]
    assert status(make(project, setup)) == saved
    assert status(service, "Playerok", "deal-1")["отметка"] is None
    with pytest.raises(ReviewConflict):
        save(service, first["версия"])


def test_playerok_requires_exact_item_and_preserves_history(project, setup):
    service = make(project, setup)
    first = status(service, "Playerok", "deal-1")
    with pytest.raises(ValueError):
        save(service, first["версия"], "Playerok", "deal-1", "other")
    assert not (project / "var").exists()
    saved = save(service, first["версия"], "Playerok", "deal-1", "item-1")
    assert saved["отметка"]["продаж"] == 2
    later = save(service, saved["версия"], "Playerok", "deal-1", "item-1", 4)
    assert later["отметка"]["количество"] == 12
    import sqlite3
    with sqlite3.connect(project / "var" / "digital-review-staging.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM marks").fetchone()[0] == 2


@pytest.mark.parametrize("changes", [
    {"status": "cancelled"}, {"reservation": {"id": 1}}, {"steam_trade_offer_id": "123"},
    {"funpay_order_number": "OTHER"}, {"key": "wrong"},
])
def test_funpay_changed_order_rejected_without_writes(project, setup, changes):
    service = make(project, setup)
    revision = status(service)["версия"]
    setup[0][("FunPay", "ABCD")].update(changes)
    with pytest.raises(ValueError):
        save(service, revision)
    assert not (project / "var").exists()


@pytest.mark.parametrize("changes", [
    {"platform_status": "refunded"}, {"mapping_conflict": True},
    {"fulfillment_status": "delivered"}, {"sets": 5}, {"item_id": "../bad"},
])
def test_playerok_invalid_state_rejected(project, setup, changes):
    service = make(project, setup)
    revision = status(service, "Playerok", "deal-1")["версия"]
    setup[0][("Playerok", "deal-1")].update(changes)
    with pytest.raises(ValueError):
        save(service, revision, "Playerok", "deal-1", "item-1")
    assert not (project / "var").exists()


@pytest.mark.parametrize("products", [
    [product(catalog_active=False)], [product(delivery_method="steam_trade")],
    [product(), product(product_id="key-2")],
    [product(), product(funpay_lot_id="456", playerok_item_id="item-2")],
    [product(funpay_units_per_item=None, funpay_sets_per_item=5)],
])
def test_missing_or_ambiguous_binding_rejected(project, setup, products):
    service = make(project, setup)
    revision = status(service)["версия"]
    setup[1][:] = products
    with pytest.raises(ReviewConflict):
        save(service, revision)
    with pytest.raises(ValueError):
        save(service, status(service)["версия"])
    assert not (project / "var").exists()


@pytest.mark.parametrize("extra", [
    {"продаж": True}, {"продаж": 0}, {"продаж": 10001}, {"подтверждение": False},
    {"подтверждение": 1}, {"лот_id": "../123"}, {"лишнее": True}, {"версия": "bad"},
])
def test_invalid_request_no_store(project, setup, extra):
    service = make(project, setup)
    with pytest.raises(ValueError):
        save(service, status(service)["версия"], **extra)
    assert not (project / "var").exists()


def test_catalog_change_and_parallel_save_conflict(project, setup):
    service = make(project, setup)
    revision = status(service)["версия"]
    setup[1][:] = [product(funpay_units_per_item=4)]
    with pytest.raises(ReviewConflict):
        save(service, revision)
    revision = status(service)["версия"]

    def attempt(_):
        try:
            save(make(project, setup), revision)
            return True
        except ReviewConflict:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, range(2))) == [False, True]


def test_demo_isolated_in_memory(setup, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    a, b = make(None, setup), make(None, setup)
    save(a, status(a)["версия"])
    assert status(b)["отметка"] is None
    assert list(tmp_path.iterdir()) == []


def test_corrupt_mark_fails_closed(project, setup):
    import sqlite3
    service = make(project, setup)
    save(service, status(service)["версия"])
    with sqlite3.connect(project / "var" / "digital-review-staging.sqlite3") as db:
        db.execute("UPDATE marks SET document=?", (json.dumps({"bad": True}),))
    with pytest.raises(ValueError):
        status(service)

def test_schema_read_remains_consistent_during_initialization():
    import sqlite3
    from services.digital_review_staging import DigitalReviewStaging

    with sqlite3.connect(":memory:") as db:
        class BufferedCursor:
            def __init__(self, rows):
                self.rows = rows

            def fetchone(self):
                return self.rows[0]

            def fetchall(self):
                return self.rows

        class InitializeAfterRead:
            def __init__(self):
                self.initialized = False

            def execute(self, sql):
                rows = db.execute(sql).fetchall()
                if not self.initialized:
                    self.initialized = True
                    DigitalReviewStaging._schema(db, create=True)
                return BufferedCursor(rows)

        assert not DigitalReviewStaging._schema(InitializeAfterRead())
        assert DigitalReviewStaging._schema(db)


def marketplace(service, platform, order, version):
    return service.operate({"action": "marketplace", "площадка": platform, "заказ_id": order, "версия": version})


@pytest.mark.parametrize("paid,sales,matched", [(True, 2, True), (True, 3, False), (False, None, None)])
def test_funpay_marketplace_review_is_read_only(project, setup, paid, sales, matched):
    service = make(project, setup)
    calls = []
    service.read_funpay = lambda order: calls.append(order) or {"оплата": paid, "продаж": sales}
    initial = status(service)
    saved = save(service, initial["версия"])
    assert not calls
    path = project / "var" / "digital-review-staging.sqlite3"
    before = path.read_bytes()
    result = marketplace(service, "FunPay", "ABCD", saved["версия"])
    assert calls == ["ABCD"]
    assert result == {"оплата_подтверждена": paid, "лот_подтвержден": False,
                      "продаж_площадки": sales, "число_совпало": matched, "выдача_разрешена": False}
    assert path.read_bytes() == before


def test_playerok_marketplace_does_not_confirm_sales(project, setup):
    service = make(project, setup)
    service.read_playerok = lambda order: {"подтверждено": order == "deal-1"}
    first = status(service, "Playerok", "deal-1")
    saved = save(service, first["версия"], "Playerok", "deal-1", "item-1")
    result = marketplace(service, "Playerok", "deal-1", saved["версия"])
    assert result["оплата_подтверждена"] and result["лот_подтвержден"]
    assert result["продаж_площадки"] is None and result["число_совпало"] is None
    assert result["выдача_разрешена"] is False


def test_marketplace_rejects_stale_mark_before_and_after_read(project, setup):
    service = make(project, setup)
    saved = save(service, status(service)["версия"])
    calls = []
    def read(order):
        calls.append(order)
        setup[0][("FunPay", order)]["status"] = "cancelled"
        return {"оплата": True, "продаж": 2}
    service.read_funpay = read
    with pytest.raises(ReviewConflict):
        marketplace(service, "FunPay", "ABCD", "0" * 64)
    assert not calls
    with pytest.raises(ValueError):
        marketplace(service, "FunPay", "ABCD", saved["версия"])
    assert calls == ["ABCD"]


@pytest.mark.parametrize("response", [None, {"оплата": True, "продаж": True},
                                      {"оплата": True, "продаж": 0}, {"оплата": True}])
def test_marketplace_rejects_invalid_response(project, setup, response):
    service = make(project, setup)
    saved = save(service, status(service)["версия"])
    service.read_funpay = lambda _: response
    with pytest.raises(RuntimeError):
        marketplace(service, "FunPay", "ABCD", saved["версия"])
