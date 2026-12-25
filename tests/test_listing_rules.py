from dataclasses import replace
from decimal import Decimal
import json
import threading
import urllib.error
import urllib.request

import pytest

from listing_preview import build_listing_preview
from product_model import Product
from services.listing_rules import (
    ListingRuleStore, MissingListingRules, RuleConflict, prepare_mapped_listings, validate_rule,
)
from services.sqlite_trading_read_model import ОстаткиТовараЯдра


def rule(source="Карточки", platform="FunPay", category="10"):
    return {"source_category": source, "platform": platform, "category": category,
            "templates": {"ru": {"title": "{name}", "description": "Категория: {category}"},
                          "en": {"title": "{name}", "description": "Delivery: {delivery}"}}}


def product(identity, category):
    return Product(identity, category, identity, "manual", identity, Decimal("5"), Decimal("10"),
                   "RUB", 10, "manual", "low")


@pytest.fixture
def store(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return ListingRuleStore(tmp_path)


def test_rule_lifecycle_and_conflicts(store):
    assert store.list() == []


def test_missing_rule_update_does_not_create_storage(store):
    with pytest.raises(RuleConflict):
        store.change(rule(), "0" * 64)
    with pytest.raises(RuleConflict):
        store.change(rule(), "0" * 64, delete=True)
    assert not (store.project / "var").exists()
    assert not (store.project / "var").exists()
    first = store.change(rule(), None)
    with pytest.raises(RuleConflict):
        store.change(rule(), None)
    updated = store.change(rule(category="20"), first["revision"])
    with pytest.raises(RuleConflict):
        store.change(rule(), first["revision"], delete=True)
    assert store.list() == [updated]
    assert store.change(updated["rule"], updated["revision"], delete=True) == {"deleted": True}
    assert store.list() == []


@pytest.mark.parametrize("template", ["{name.__class__}", "{name!r}", "{name:>10}", "{", "{unknown}"])
def test_rules_reject_unsafe_templates(template):
    candidate = rule()
    candidate["templates"]["en"]["title"] = template
    with pytest.raises(ValueError):
        validate_rule(candidate)


def test_batch_maps_each_category_and_platform_and_language(store):
    products = [product("p1", "Карточки"), product("p2", "Подписки")]
    for source, category in (("Карточки", "10"), ("Подписки", "20")):
        for platform in ("FunPay", "Playerok"):
            store.change(rule(source, platform, category), None)
    request = {"product_ids": ["p1", "p2"], "platforms": ["FunPay", "Playerok"],
               "units_per_lot": 1, "lots": 2, "language": "en"}
    items = prepare_mapped_listings(products, store.list(), request)
    assert [(item["product_id"], item["platform"], item["category"]) for item in items] == [
        ("p1", "FunPay", "10"), ("p1", "Playerok", "10"), ("p2", "FunPay", "20"), ("p2", "Playerok", "20")]
    assert all(item["description"] == "Delivery: {delivery}" for item in items)
    stocks = [ОстаткиТовараЯдра(p.product_id, 5, 0, 0, 0) for p in products]
    assert all(row["ready"] for row in build_listing_preview(products, stocks, items)["rows"])


def test_missing_rules_block_whole_batch(store):
    store.change(rule(), None)
    request = {"product_ids": ["p1", "p2"], "platforms": ["FunPay", "Playerok"],
               "units_per_lot": 1, "lots": 1, "language": "ru"}
    with pytest.raises(MissingListingRules) as error:
        prepare_mapped_listings([product("p1", "Карточки"), product("p2", "Подписки")], store.list(), request)
    assert len(error.value.missing) == 3
    for changes in ({"product_ids": ["p1", "p1"]}, {"platforms": ["unknown"]}, {"lots": True}):
        with pytest.raises(ValueError):
            prepare_mapped_listings([product("p1", "Карточки")], store.list(), {**request, **changes})


def test_rule_api_auth_conflicts_and_prepare(store, monkeypatch):
    import dashboard_demo

    original = dashboard_demo.создать_сервер

    def create_server(*args, **kwargs):
        kwargs["хранилище_правил_лотов"] = store
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create_server)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/listings/"

    def request(path, data=None, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {dashboard_demo._ДЕМО_ТОКЕН}"
        body = json.dumps(data).encode() if data is not None else None
        with urllib.request.urlopen(urllib.request.Request(base + path, data=body, headers=headers), timeout=3) as response:
            return json.load(response)

    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request("rules", auth=False)
        assert error.value.code == 401
        payload = {"operation": "save", "rule": rule("Steam"), "revision": None}
        saved = request("rules", payload)
        assert request("rules")["rules"] == [saved]
        with pytest.raises(urllib.error.HTTPError) as error:
            request("rules", payload)
        assert error.value.code == 409
        params = {"product_ids": ["DEMO-CARD-001"], "platforms": ["FunPay"],
                  "units_per_lot": 1, "lots": 1, "language": "ru"}
        assert request("prepare", params)["items"][0]["category"] == "10"
        with pytest.raises(urllib.error.HTTPError) as error:
            request("prepare", {**params, "platforms": ["Playerok"]})
        assert error.value.code == 409
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_mapped_preview_keeps_both_template_languages(store):
    store.change(rule(), None)
    request = {"product_ids": ["p1"], "platforms": ["FunPay"],
               "units_per_lot": 1, "lots": 1, "language": "en"}
    items = prepare_mapped_listings([product("p1", "Карточки")], store.list(), request)
    assert items[0]["translations"] == rule()["templates"]
    assert items[0]["title"] == items[0]["translations"]["en"]["title"]
