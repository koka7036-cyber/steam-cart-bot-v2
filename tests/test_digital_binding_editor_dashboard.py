"""Проверка локального редактора через авторизованный HTTP API."""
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
def test_editor_requires_auth_confirmation_and_current_revision(tmp_path, demo):
    product = Product("DEMO-KEY-004", "games", "Ключ", "local", "keys", 1, 2, "RUB", 9, "key", "low",
                      funpay_lot_id="900004", funpay_units_per_item=3,
                      playerok_item_id="demo-item-004", playerok_units_per_item=3, catalog_active=True)
    path = tmp_path / "products.json"
    if demo:
        server, token = создать_демо_сервер(порт=0), _ДЕМО_ТОКЕН
    else:
        save_catalog(path, (product,))
        server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-binding-editor-test-000001", каталог_проекта=tmp_path)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/catalog/"

    def request(endpoint, data, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(base + endpoint, data=json.dumps(data).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    def rejected(code, endpoint, data, auth=True):
        with pytest.raises(urllib.error.HTTPError) as error:
            request(endpoint, data, auth)
        assert error.value.code == code

    endpoint = "digital-binding-editor"
    read = {"действие": "read", "площадка": "FunPay", "товар_id": "DEMO-KEY-004"}
    try:
        before = path.read_bytes() if path.exists() else None
        rejected(401, endpoint, read, False)
        initial = request(endpoint, read)
        assert initial["лот_id"] == "900004" and initial["единиц"] == 3
        assert (path.read_bytes() if path.exists() else None) == before
        save = dict(read, действие="save", версия=initial["версия"], лот_id="900004", единиц=5, подтверждение=True)
        rejected(400, endpoint, dict(save, подтверждение=False))
        rejected(400, endpoint, dict(save, единиц=True))
        rejected(400, endpoint, dict(save, extra=1))
        saved = request(endpoint, save)
        assert saved["единиц"] == 5 and saved["версия"] != initial["версия"]
        rejected(409, endpoint, save)
        preview = request("digital-binding-preview", {"площадка": "FunPay", "лот_id": "900004", "продаж": 2})
        assert preview["единиц"] == 10
        removed = request(endpoint, dict(read, действие="remove", версия=saved["версия"], подтверждение=True))
        assert removed["лот_id"] is None
        playerok = request(endpoint, dict(read, площадка="Playerok"))
        assert playerok["лот_id"] == "demo-item-004" and playerok["единиц"] == 3
        if demo:
            assert not path.exists()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
