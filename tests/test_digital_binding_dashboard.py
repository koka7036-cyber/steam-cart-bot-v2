"""Проверка пробного расчёта без изменения каталога и склада."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from product_catalog import save_catalog
from product_model import Product


@pytest.mark.parametrize("demo", [True, False])
def test_digital_binding_preview_is_authenticated_and_read_only(tmp_path, demo):
    product = Product("keys", "games", "Ключи", "local", "keys", 1, 2, "RUB", 9, "key", "low",
                      funpay_lot_id="900004", funpay_units_per_item=3,
                      playerok_item_id="demo-item-004", playerok_units_per_item=3, catalog_active=True)
    path = tmp_path / "products.json"
    if demo:
        server, token = создать_демо_сервер(порт=0), _ДЕМО_ТОКЕН
    else:
        save_catalog(path, (product,))
        server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-digital-binding-test-00001")
    before = path.read_bytes() if path.exists() else None
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}/api/catalog/digital-binding-preview"

    def request(data, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {token}"
        return urllib.request.urlopen(urllib.request.Request(
            url, data=json.dumps(data).encode(), headers=headers, method="POST",
        ), timeout=5)

    try:
        for platform, listing in (("FunPay", "900004"), ("Playerok", "demo-item-004")):
            data = {"площадка": platform, "лот_id": listing, "продаж": 2}
            with pytest.raises(urllib.error.HTTPError) as error:
                request(data, auth=False)
            assert error.value.code == 401
            with request(data) as response:
                result = json.load(response)
            assert result["единиц"] == 6 and result["продаж"] == 2
            for invalid in (dict(data, продаж=True), dict(data, продаж=0), dict(data, extra=1),
                            dict(data, лот_id="unknown")):
                with pytest.raises(urllib.error.HTTPError) as error:
                    request(invalid)
                assert error.value.code == 400
        assert (path.read_bytes() if path.exists() else None) == before
        assert not (tmp_path / "trading_core.sqlite3").exists()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
