"""Проверки редактирования локального черновика через API панели."""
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
def test_catalog_draft_api(tmp_path, demo):
    path = tmp_path / "products.json"
    existing = Product("EXISTING", "Категория", "Старый товар", "local", "EXISTING", 1, 2, "RUB", 0, "manual", "low", catalog_active=False)
    if demo:
        server, token = создать_демо_сервер(порт=0), _ДЕМО_ТОКЕН
    else:
        save_catalog(path, (existing,))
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

    fields = dict(product_id="DRAFT-001", name="Черновик", category="Подписки", purchase_price="12.34",
                  sale_price="20.50", currency="RUB", delivery_method="manual", risk_level="low")
    details = dict(purchase_price="15.30", sale_price="25.00", currency="RUB", delivery_method="key", risk_level="medium")
    try:
        version = request({"действие": "status"})["версия"]
        created = request({"действие": "create", "поля": fields, "версия": version, "подтверждение": True})
        assert created["черновик_редактируемый"] is True
        assert created["риск"] == "low"
        data = {"действие": "update_draft", "товар_id": "DRAFT-001", "поля": details,
                "версия": created["версия"], "подтверждение": True}
        rejected(401, data, False)
        rejected(400, dict(data, подтверждение=False))
        rejected(400, dict(data, лишнее=True))
        rejected(400, dict(data, поля=dict(details, quantity=1)))
        rejected(400, dict(data, поля=dict(details, purchase_price="NaN")))
        if not demo:
            old = request({"действие": "read", "товар_id": "EXISTING"})
            assert old["черновик_редактируемый"] is False
            rejected(409, dict(data, товар_id="EXISTING"))
        result = request(data)
        assert result["закупка"] == "15.30" and result["продажа"] == "25.00"
        assert result["способ"] == "key" and result["риск"] == "medium"
        assert result["активен"] is False
        rejected(409, data)
        if not demo:
            item = next(p for p in load_catalog(path) if p.product_id == "DRAFT-001")
            assert item.quantity == 0 and item.funpay_lot_id is None and item.playerok_item_id is None
            assert len(list((tmp_path / "var" / "digital-binding-history").glob("*.catalog.json"))) == 2
        else:
            assert not path.exists()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
