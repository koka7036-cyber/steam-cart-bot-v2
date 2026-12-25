"""Правила цен, расчёт DRY RUN и HTTP без торговых операций."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from platform_pricing_preview import build_platform_pricing_preview
from product_model import Product
from services.platform_pricing_http import validate_response
from services.pricing_rules import (
    DemoPricingRuleStore, PricingRuleConflict, PricingRuleStore, validate_pricing_rule,
)


def rule(scope="category", key="keys", **changes):
    return {"scope": scope, "key": key, "currency": "RUB", "margin": "0.2",
            "supplier_fee": "2", "min_profit": "15", "funpay_fee": "0.1",
            "playerok_fee": "0.15", "max_change": "100"} | changes


@pytest.fixture
def project(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return tmp_path


@pytest.mark.parametrize("demo", [False, True])
def test_versioned_store_and_conflicts(project, demo):
    store = DemoPricingRuleStore() if demo else PricingRuleStore(project)
    assert store.list() == []
    first = store.change(rule(), None)
    assert store.list() == [first]
    with pytest.raises(PricingRuleConflict):
        store.change(rule(margin="0.3"), None)
    updated = store.change(rule(margin="0.3"), first["revision"])
    with pytest.raises(PricingRuleConflict):
        store.change(rule(), first["revision"], delete=True)
    assert store.change(updated["rule"], updated["revision"], delete=True) == {"deleted": True}
    assert store.list() == []
    if not demo:
        assert PricingRuleStore(project).list() == []


@pytest.mark.parametrize("changes", [
    {"margin": "1"}, {"funpay_fee": "0.9"}, {"max_change": "101"}, {"supplier_fee": "-1"},
    {"currency": "*"}, {"min_profit": "NaN"}, {"margin": True}, {"key": "bad" + chr(10) + "key"},
    {"currency": "JPY"}, {"scope": "unknown"}, {"max_change": "1e2"},
])
def test_invalid_rules(changes):
    with pytest.raises(ValueError):
        validate_pricing_rule(rule(**changes))


def product(identity, currency="RUB"):
    return Product(identity, "keys", identity, "local", "src", Decimal("50"),
                   Decimal("100"), currency, 1, "key", "low")


def calculate(project, products, rules):
    return build_platform_pricing_preview(products, project / "missing", mode="safe",
        margin="0.1", sale_fees={"FunPay": "0.05", "Playerok": "0.06"},
        supplier_fee="0", max_change_percent="100", rules=rules)


def test_product_overrides_category_and_floor_is_enforced(project):
    store = PricingRuleStore(project)
    category = store.change(rule(), None)
    item = store.change(rule("product", "p1", min_profit="40", funpay_fee="0.25"), None)
    result = calculate(project, [product("p1"), product("p2"), product("p3", "USD")], store.list())
    rows = result["строки"]
    assert rows[0]["правило"] == item and rows[2]["правило"] == category
    assert Decimal(rows[0]["прибыль_после_комиссии"]) >= 40
    assert Decimal(rows[2]["прибыль_после_комиссии"]) >= 15
    assert rows[0]["комиссия_продажи"] == "0.25"
    assert all(r["статус"] == "остановить" and r["минимальная_цена"] is None
               for r in rows[4:])
    assert validate_response(result, 50, "safe", {"FunPay": Decimal("0.05"), "Playerok": Decimal("0.06")})


def test_change_limit_and_wildcard_currency(project):
    store = DemoPricingRuleStore()
    store.change(rule(currency="*", supplier_fee="0", min_profit="0", max_change="1", margin="0.8"), None)
    result = calculate(project, [product("p1")], store.list())
    assert all(r["статус"] == "остановить" for r in result["строки"])
    assert all(r["минимальная_цена"] is not None for r in result["строки"])


def test_concurrent_create_has_one_winner(project):
    store = PricingRuleStore(project)
    def create(_):
        try:
            return store.change(rule(), None)
        except PricingRuleConflict:
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(create, range(4)))
    assert sum(x is not None for x in results) == 1


def test_demo_http_auth_save_preview_and_isolation():
    servers = [создать_демо_сервер(порт=0) for _ in range(2)]
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    for thread in threads:
        thread.start()
    def request(server, path, body=None, auth=True):
        headers = {"Authorization": "Bearer " + _ДЕМО_ТОКЕН} if auth else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}" + path,
                                     data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            request(servers[0], "/api/pricing-rules", auth=False)
        assert error.value.code == 401
        data = {"rule": rule(key="Подписки"), "expected_revision": None, "delete": False, "confirm": True}
        saved = request(servers[0], "/api/pricing-rules", data)
        assert request(servers[0], "/api/pricing-rules")["rules"] == [saved]
        assert request(servers[1], "/api/pricing-rules")["rules"] == []
        with pytest.raises(urllib.error.HTTPError) as error:
            request(servers[0], "/api/pricing-rules", data)
        assert error.value.code == 409
        with pytest.raises(urllib.error.HTTPError) as error:
            request(servers[0], "/api/pricing-rules", data | {"confirm": False})
        assert error.value.code == 400
        query = "/api/platform-pricing-preview?mode=safe&margin=0.1&supplier_fee=0&max_change=100&funpay_fee=0.05&playerok_fee=0.06"
        preview = request(servers[0], query)
        assert any("правило" in row for row in preview["строки"])
        assert request(servers[0], "/api/pricing-rules", data | {
            "expected_revision": saved["revision"], "delete": True,
        }) == {"deleted": True}
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=2)


def test_product_key_matches_display_limit_and_rejects_secrets(monkeypatch):
    monkeypatch.setenv("TG_TOKEN", "test-private-value")
    with pytest.raises(ValueError):
        validate_pricing_rule(rule("product", "x" * 129))
    with pytest.raises(ValueError):
        validate_pricing_rule(rule("category", "test-private-value"))


@pytest.mark.parametrize("demo", [False, True])
def test_old_revision_cannot_modify_recreated_rule(project, demo):
    store = DemoPricingRuleStore() if demo else PricingRuleStore(project)
    old = store.change(rule(), None)
    store.change(rule(), old["revision"], delete=True)
    new = store.change(rule(), None)
    assert new["revision"] != old["revision"]
    with pytest.raises(PricingRuleConflict):
        store.change(rule(), old["revision"], delete=True)


def test_recommendation_rounds_up_before_profit_and_change_checks(project):
    store = DemoPricingRuleStore()
    store.change(rule(margin="0", supplier_fee="0", min_profit="5",
                      funpay_fee="0.1", playerok_fee="0.1"), None)
    from dataclasses import replace
    result = calculate(project, [replace(product("p1"), sale_price=Decimal("60"))], store.list())
    row = result["строки"][0]
    assert row["минимальная_цена"] == "61.12"
    assert row["предложенная_цена"] == "61.12"
    assert Decimal(row["прибыль_после_комиссии"]) >= 5


def test_local_http_rules_persist_without_changing_catalog(project):
    from dashboard_local import создать_локальный_сервер
    from product_catalog import save_catalog
    save_catalog(project / "products.json", (product("p1"),))
    original = (project / "products.json").read_bytes()
    token = "local-pricing-rules-test-token-00001"

    def run_server():
        server, _ = создать_локальный_сервер(project, порт=0, токен=token, каталог_проекта=project)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, thread

    def request(server, path, body=None):
        headers = {"Authorization": "Bearer " + token}
        if body is not None:
            headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}" + path, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    server, thread = run_server()
    try:
        saved = request(server, "/api/pricing-rules", {
            "rule": rule("product", "p1"), "expected_revision": None, "delete": False, "confirm": True,
        })
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    server, thread = run_server()
    try:
        assert request(server, "/api/pricing-rules")["rules"] == [saved]
        query = "/api/platform-pricing-preview?mode=safe&margin=0.1&supplier_fee=0&max_change=100&funpay_fee=0.05&playerok_fee=0.06"
        rows = request(server, query)["строки"]
        assert rows[0]["правило"] == saved and rows[0]["комиссия_продажи"] == "0.1"
        assert (project / "products.json").read_bytes() == original
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_large_unicode_catalog_with_rules_fits_response_limit(project):
    from dataclasses import replace
    from services.platform_pricing_http import MAX_PRICING_RESPONSE_BYTES
    category = "😀" * 256
    products = [replace(product("p" + str(i)), category=category, name="😀" * 200) for i in range(100)]
    store = DemoPricingRuleStore()
    store.change(rule(key=category), None)
    result = build_platform_pricing_preview(products, project / "missing", mode="safe",
        margin="0.1", sale_fees={"FunPay": "0.05", "Playerok": "0.06"},
        supplier_fee="0", max_change_percent="100", limit=100, rules=store.list())
    validate_response(result, 100, "safe", {"FunPay": Decimal("0.05"), "Playerok": Decimal("0.06")})
    assert len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()) < MAX_PRICING_RESPONSE_BYTES
