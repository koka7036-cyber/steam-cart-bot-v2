"""Проверки защищённого редактора локального каталога."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from product_catalog import load_catalog, save_catalog
from product_model import Product


@pytest.mark.parametrize("demo", [True, False])
def test_catalog_product_editor_api(tmp_path, demo):
    product = Product("DEMO-SUB-005", "Подписки", "Подписка", "local", "sub", 1, 2, "RUB", 4, "manual", "low")
    path = tmp_path / "products.json"
    if demo:
        server, token = создать_демо_сервер(порт=0), _ДЕМО_ТОКЕН
    else:
        save_catalog(path, (product,))
        server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-catalog-test-000001-0123456789", каталог_проекта=tmp_path)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    endpoint = f"http://127.0.0.1:{server.server_port}/api/catalog/product-editor"

    def request(data, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(endpoint, data=json.dumps(data, ensure_ascii=False).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    def rejected(code, data, auth=True):
        with pytest.raises(urllib.error.HTTPError) as error:
            request(data, auth)
        assert error.value.code == code

    fields = dict(product_id="DEMO-NEW-001", name="Новый товар", category="Подписки", purchase_price="12.34",
                  sale_price="20.50", currency="RUB", delivery_method="manual", risk_level="low")
    try:
        original = path.read_bytes() if path.exists() else None
        rejected(401, {"действие": "status"}, False)
        status = request({"действие": "status"})
        assert status["товары"]
        assert (path.read_bytes() if path.exists() else None) == original
        create = {"действие": "create", "поля": fields, "версия": status["версия"], "подтверждение": True}
        rejected(400, dict(create, подтверждение=False))
        rejected(400, dict(create, поля=dict(fields, quantity=1)))
        rejected(400, dict(create, поля=dict(fields, purchase_price="NaN")))
        created = request(create)
        assert created["товар_id"] == fields["product_id"] and created["активен"] is False
        assert created["закупка"] == "12.34" and created["продажа"] == "20.50"
        rejected(409, create)
        rejected(409, dict(create, версия=created["версия"]))
        read = {"действие": "read", "товар_id": fields["product_id"]}
        assert request(read) == created
        update = {"действие": "update", "товар_id": fields["product_id"], "название": "Новое название",
                  "категория": "Ключи", "версия": created["версия"], "подтверждение": True}
        rejected(400, dict(update, подтверждение=False))
        rejected(400, dict(update, sale_price="1"))
        updated = request(update)
        assert updated["название"] == "Новое название" and updated["категория"] == "Ключи"
        assert updated["продажа"] == "20.50" and updated["активен"] is False
        rejected(409, update)
        if demo:
            assert not path.exists()
        else:
            stored = next(p for p in load_catalog(path) if p.product_id == fields["product_id"])
            assert stored.quantity == 0 and stored.source == "local" and stored.funpay_lot_id is None and stored.playerok_item_id is None
            assert len(list((tmp_path / "var" / "digital-binding-history").glob("*.catalog.json"))) == 2
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
