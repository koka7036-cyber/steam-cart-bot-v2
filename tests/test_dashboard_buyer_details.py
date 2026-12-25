"""Проверка защищённого редактирования сведений в локальном и деморежиме."""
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
def test_buyer_details_requires_auth_confirmation_and_current_revision(tmp_path, demo):
    product = Product("DEMO-SUB-005", "Подписки", "Подписка", "local", "sub", 1, 2, "RUB", 4, "manual", "low")
    path = tmp_path / "products.json"
    if demo:
        server, token = создать_демо_сервер(порт=0), _ДЕМО_ТОКЕН
    else:
        save_catalog(path, (product,))
        server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-details-test-000001-0123456789", каталог_проекта=tmp_path)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    endpoint = f"http://127.0.0.1:{server.server_port}/api/catalog/buyer-details-editor"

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

    read = {"действие": "read", "товар_id": "DEMO-SUB-005"}
    try:
        before = path.read_bytes() if path.exists() else None
        rejected(401, read, False)
        initial = request(read)
        assert set(initial["сведения"]) == {
            "description_ru", "description_en", "activation_ru", "activation_en",
            "warranty_ru", "warranty_en", "region_ru", "region_en",
        }
        assert (path.read_bytes() if path.exists() else None) == before
        details = dict(initial["сведения"], description_ru="Описание товара", region_en="EU")
        save = dict(read, действие="save", версия=initial["версия"], сведения=details, подтверждение=True)
        rejected(400, dict(save, подтверждение=False))
        rejected(400, dict(save, сведения=dict(details, description_ru="x" * 2001)))
        rejected(400, dict(save, сведения=dict(details, extra="x")))
        rejected(400, dict(save, extra=1))
        saved = request(save)
        assert saved["сведения"]["description_ru"] == "Описание товара"
        assert saved["сведения"]["region_en"] == "EU"
        assert saved["версия"] != initial["версия"]
        rejected(409, save)
        assert request(read) == saved
        if demo:
            assert not path.exists()
        else:
            assert load_catalog(path)[0].buyer_details.description_ru == "Описание товара"
            assert len(list((tmp_path / "var" / "digital-binding-history").glob("*.catalog.json"))) == 1
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
