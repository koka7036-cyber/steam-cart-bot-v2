"""Проверка локального редактора активности через защищённый HTTP API."""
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
def test_activity_editor_requires_auth_confirmation_and_current_revision(tmp_path, demo):
    product = Product("DEMO-SUB-005", "Подписки", "Подписка", "local", "sub", 1, 2, "RUB", 4, "manual", "low")
    path = tmp_path / "products.json"
    if demo:
        server, token = создать_демо_сервер(порт=0), _ДЕМО_ТОКЕН
    else:
        save_catalog(path, (product,))
        server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-activity-test-000001-0123456789", каталог_проекта=tmp_path)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    endpoint = f"http://127.0.0.1:{server.server_port}/api/catalog/activity-editor"

    def request(data, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(endpoint, data=json.dumps(data).encode(), headers=headers, method="POST")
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
        assert initial["активен"] is None
        assert (path.read_bytes() if path.exists() else None) == before
        save = dict(read, действие="save", версия=initial["версия"], активен=True, подтверждение=True)
        rejected(400, dict(save, подтверждение=False))
        rejected(400, dict(save, активен=1))
        rejected(400, dict(save, extra=1))
        saved = request(save)
        assert saved["активен"] is True and saved["версия"] != initial["версия"]
        rejected(409, save)
        if demo:
            assert not path.exists()
        else:
            assert load_catalog(path)[0].catalog_active is True
            assert len(list((tmp_path / "var" / "digital-binding-history").glob("*.catalog.json"))) == 1
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)

def test_demo_delivery_plan_observes_activity_changes():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}", "Content-Type": "application/json"}

    def activity(data):
        req = urllib.request.Request(base + "/api/catalog/activity-editor",
                                     data=json.dumps(data).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    def plan():
        req = urllib.request.Request(base + "/api/orders/delivery-plan?platform=Playerok%20%28%D0%B4%D0%B5%D0%BC%D0%BE%29&order_id=DEMO-READY-3001",
                                     headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)

    try:
        assert plan()["доступен"] is True
        snapshot = activity({"действие": "read", "товар_id": "DEMO-KEY-004"})
        activity({"действие": "save", "товар_id": "DEMO-KEY-004", "версия": snapshot["версия"],
                  "активен": False, "подтверждение": True})
        blocked = plan()
        assert blocked["доступен"] is False
        assert "активность" in blocked["причина"].lower()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
