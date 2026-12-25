"""Сверка пробных цен по сохранённым снимкам через панель."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

QUERY = "mode=safe&margin=0.1&supplier_fee=0&max_change=100&funpay_fee=0.05&playerok_fee=0.06"


def test_listing_price_reconciliation_is_read_only():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    def request(path, auth=True):
        headers = {"Authorization": "Bearer " + _ДЕМО_ТОКЕН} if auth else {}
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}" + path, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)
    try:
        path = "/api/platform-pricing-listings?"
        for url, auth, status in ((path + QUERY, False, 401), (path + QUERY + "&price=1", True, 400)):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(url, auth)
            assert error.value.code == status
        result = request(path + QUERY)
        confirmed = [r for r in result["строки"] if r["сверка_лота"]["статус"] == "confirmed"]
        assert confirmed
        assert all(r["сверка_лота"]["лот_id"] and r["сверка_лота"]["цена_лота"] for r in confirmed)
        assert request("/api/pricing-proposals")["entries"] == []
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
