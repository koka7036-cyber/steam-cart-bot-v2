"""Точный выбор товара до ограничения ценового расчёта."""
from decimal import Decimal
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from platform_pricing_preview import select_pricing_products
from product_model import Product

QUERY = "mode=safe&margin=0.1&supplier_fee=0&max_change=100&funpay_fee=0.05&playerok_fee=0.06"


def test_exact_selection_beyond_first_hundred():
    products = [Product(str(i), "keys", "Товар " + str(i), "local", "src",
                        Decimal("50"), Decimal("100"), "RUB", 1, "key", "low") for i in range(150)]
    assert select_pricing_products(products, "149") == (products[-1],)
    assert select_pricing_products(products, "missing") == ()
    assert select_pricing_products(products) == products
    with pytest.raises(ValueError):
        select_pricing_products(products + [products[-1]], "149")


def test_filtered_preview_listing_and_history():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    def request(path, body=None, etag=None):
        headers = {"Authorization": "Bearer " + _ДЕМО_ТОКЕН}
        if body is not None:
            headers.update({"Content-Type": "application/json", "If-Match": etag})
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}" + path,
            data=json.dumps(body).encode() if body is not None else None, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response), response.headers
    try:
        query = QUERY + "&product_id=DEMO-CARD-001"
        preview, headers = request("/api/platform-pricing-preview?" + query)
        assert [r["товар_id"] for r in preview["строки"]] == ["DEMO-CARD-001"] * 2
        listings, _ = request("/api/platform-pricing-listings?" + query)
        assert len(listings["строки"]) == 2
        saved, _ = request("/api/pricing-proposals", {"query": query, "confirm": True}, headers["ETag"])
        detail, _ = request("/api/pricing-proposals/" + str(saved["id"]))
        assert len(detail["rows"]) == 2 and "product_id=DEMO-CARD-001" in detail["query"]
        missing, _ = request("/api/platform-pricing-preview?" + QUERY + "&product_id=missing")
        assert missing["строки"] == []
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
