"""Проверки защищённого просмотра плана в локальной панели."""
from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal
import hashlib
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_local import создать_локальный_сервер
from product_catalog import save_catalog
from product_model import Product
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа


@contextmanager
def сервер(root):
    token = "test-token-" + "a" * 40
    instance, token = создать_локальный_сервер(root, порт=0, токен=token)
    worker = threading.Thread(target=instance.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{instance.server_port}", token
    finally:
        instance.shutdown()
        instance.server_close()
        worker.join(timeout=2)


def запрос(base, path, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with urllib.request.urlopen(urllib.request.Request(base + path, headers=headers), timeout=3) as response:
        return json.load(response)


def test_план_читается_без_записи_и_требует_токен(tmp_path):
    product = Product("product", "Ключи", "Тест", "local", "source",
                      Decimal("1"), Decimal("2"), "RUB", 1, "key", "low", catalog_active=True)
    save_catalog(tmp_path / "products.json", [product])
    path = tmp_path / "trading_core.sqlite3"
    order = Заказ("FunPay", "order", "product", 1, СостояниеЗаказа.ОПЛАЧЕН, "secret-key")
    with SQLiteТорговоеХранилище(path) as store:
        store.добавить_единицы("product", ["private-unit"])
        store.сохранить_снимок_заказа(order, ожидаемая_ревизия=None)
        store.создать(order, 1)
    before = hashlib.sha256(path.read_bytes()).digest()
    endpoint = "/api/orders/delivery-plan?platform=FunPay&order_id=order"
    with сервер(tmp_path) as (base, token):
        with pytest.raises(urllib.error.HTTPError) as unauthorized:
            запрос(base, endpoint)
        assert unauthorized.value.code == 401
        result = запрос(base, endpoint, token)
        assert result == {"доступен": True, "способ": "key", "требует_оператора": False,
                          "ревизия_снимка": 1, "количество": 1, "единиц_на_товар": 1}
        assert "private-unit" not in repr(result) and "secret-key" not in repr(result)
        for active in (None, False):
            save_catalog(tmp_path / "products.json", [replace(product, catalog_active=active)])
            blocked = запрос(base, endpoint, token)
            assert blocked["доступен"] is False
            assert "активность" in blocked["причина"].lower()
        save_catalog(tmp_path / "products.json", [product])
        for query in ("platform=FunPay", "platform=FunPay&order_id=order&order_id=other",
                      "platform=FunPay&order_id="):
            with pytest.raises(urllib.error.HTTPError) as invalid:
                запрос(base, "/api/orders/delivery-plan?" + query, token)
            assert invalid.value.code == 400
        assert запрос(base, "/api/orders/delivery-plan?platform=FunPay&order_id=missing", token)["доступен"] is False
    assert hashlib.sha256(path.read_bytes()).digest() == before
