"""Проверка локального ручного склада на синтетических данных."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from product_catalog import save_catalog
from product_model import Product
from runtime.process_guards import acquire_store_data_lock
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи


def product():
    return Product("key-1", "Игры", "Ключ", "local", "1", 1, 2, "RUB", 0, "key", "low", catalog_active=True)


def post(server, token, body, *, auth=True):
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/warehouse/manual-digital-import",
        data=json.dumps(body, ensure_ascii=False).encode(), headers=headers, method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.load(response)


def rejected(code, *args, **kwargs):
    with pytest.raises(urllib.error.HTTPError) as error:
        post(*args, **kwargs)
    assert error.value.code == code
    assert b"DEMO-KEY-SECRET" not in error.value.read()


def start(server):
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    return worker


def stop(server, worker):
    server.shutdown()
    server.server_close()
    worker.join(timeout=3)


def test_demo_import_is_authenticated_idempotent_and_redacted():
    server = создать_демо_сервер(порт=0)
    worker = start(server)
    try:
        read = {"действие": "list"}
        rejected(401, server, _ДЕМО_ТОКЕН, read, auth=False)
        items = post(server, _ДЕМО_ТОКЕН, read)["товары"]
        assert any(p["id"] == "DEMO-KEY-004" for p in items)
        data = {"действие": "apply", "товар_id": "DEMO-KEY-004", "партия": "batch-1",
                "ключи": ["DEMO-KEY-SECRET", "DEMO-KEY-SECOND"], "подтверждение": True}
        rejected(400, server, _ДЕМО_ТОКЕН, dict(data, подтверждение=False))
        rejected(400, server, _ДЕМО_ТОКЕН, dict(data, товар_id="DEMO-GIFT-002"))
        rejected(400, server, _ДЕМО_ТОКЕН, dict(data, ключи=["not-demo"]))
        result = post(server, _ДЕМО_ТОКЕН, data)
        assert result == {"количество": 2, "создано": True}
        assert "DEMO-KEY-SECRET" not in json.dumps(result)
        assert post(server, _ДЕМО_ТОКЕН, data) == {"количество": 2, "создано": False}
        rejected(409, server, _ДЕМО_ТОКЕН, dict(data, ключи=["DEMO-KEY-OTHER"]))
    finally:
        stop(server, worker)


def test_local_opt_in_requires_existing_database_and_lock(tmp_path, monkeypatch):
    save_catalog(tmp_path / "products.json", (product(),))
    monkeypatch.delenv("STEAM_CART_SUPPLIER_VAULT_ENABLED", raising=False)
    token = "local-manual-stock-test-0123456789"
    read = {"действие": "list"}
    data = {"действие": "apply", "товар_id": "key-1", "партия": "batch-1",
            "ключи": ["DEMO-KEY-SECRET"], "подтверждение": True}
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    worker = start(server)
    try:
        rejected(503, server, token, read)
    finally:
        stop(server, worker)
    assert not (tmp_path / "trading_core.sqlite3").exists()
    monkeypatch.setenv("STEAM_CART_SUPPLIER_VAULT_ENABLED", "1")
    monkeypatch.delenv("STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE", raising=False)
    import services.supplier_vault_runtime as runtime
    monkeypatch.setattr(runtime, "создать_runtime_vault", lambda store, **kw: ЗашифрованноеХранилищеВыдачи(
        store, keyring={"test-v1": b"T" * 32}, текущий_ключ_id="test-v1", проверить_доступ=lambda *_: False,
    ))
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    worker = start(server)
    try:
        assert post(server, token, read)["товары"] == [{"id": "key-1", "name": "Ключ"}]
        rejected(503, server, token, data)
        assert not (tmp_path / "trading_core.sqlite3").exists()
        with SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3"):
            pass
        lock = acquire_store_data_lock(tmp_path)
        assert lock is not None
        try:
            rejected(423, server, token, data)
        finally:
            lock.close()
        assert post(server, token, data) == {"количество": 1, "создано": True}
        assert post(server, token, data) == {"количество": 1, "создано": False}
    finally:
        stop(server, worker)
