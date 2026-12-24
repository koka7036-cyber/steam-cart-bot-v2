"""Проверки сравнения ручной отметки с реальным форматом тестового склада."""
import json
from http.client import HTTPConnection
from threading import Thread

from dashboard_local import создать_локальный_сервер
from product_catalog import save_catalog
from product_model import Product
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def test_local_dashboard_compares_exact_stock_without_reserving(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    product = Product("key-1", "games", "Ключ", "local", "keys", 1, 2, "RUB", 9, "key", "low",
                      funpay_lot_id="123", funpay_units_per_item=3,
                      playerok_item_id="item-1", playerok_units_per_item=3, catalog_active=True)
    save_catalog(tmp_path / "products.json", (product,))
    (tmp_path / "funpay_orders.json").write_text(json.dumps({"orders": {
        "fp-order-ABCD": {"key": "fp-order-ABCD", "funpay_order_number": "ABCD", "status": "awaiting_input"}
    }}), encoding="utf-8")
    (tmp_path / "playerok_orders.json").write_text(json.dumps({"orders": {
        "deal-1": {"deal_id": "deal-1", "item_id": "item-1", "platform_status": "paid",
                   "fulfillment_status": "needs_review", "sets": None}
    }}), encoding="utf-8")
    db_path = tmp_path / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(db_path)
    store.добавить_единицы("key-1", ("secret-a", "secret-b", "secret-c", "secret-d"))
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-stock-preview-test-00001-0000000001",
                                             каталог_проекта=tmp_path)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def post(data):
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            client.request("POST", "/api/orders/digital-review-staging", json.dumps(data).encode(),
                           {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            response = client.getresponse()
            body = response.read()
            return response.status, json.loads(body) if response.status == 200 else None
        finally:
            client.close()

    try:
        for platform, order, lot in (("FunPay", "ABCD", "123"), ("Playerok", "deal-1", "item-1")):
            base = {"площадка": platform, "заказ_id": order}
            code, status = post(dict(base, action="status"))
            assert code == 200
            code, saved = post(dict(base, action="save", лот_id=lot, продаж=2,
                                    версия=status["версия"], подтверждение=True))
            assert code == 200
            assert "контекст" not in saved["отметка"]
            before = db_path.read_bytes()
            query = dict(base, action="preview", версия=saved["версия"])
            code, preview = post(query)
            assert code == 200
            assert preview == {"товар_id": "key-1", "требуется": 6, "доступно": 4,
                               "зарезервировано": 0, "ручная_проверка": 0, "достаточно": False}
            assert db_path.read_bytes() == before
            assert "secret" not in repr(preview)
        store.добавить_единицы("key-1", ("secret-e", "secret-f"))
        code, preview = post(query)
        assert code == 200 and preview["достаточно"] is True
        changed = Product("key-1", "games", "Ключ", "local", "keys", 1, 2, "RUB", 9, "key", "low",
                          funpay_lot_id="123", funpay_units_per_item=4,
                          playerok_item_id="item-1", playerok_units_per_item=4, catalog_active=True)
        save_catalog(tmp_path / "products.json", (changed,))
        assert post(query)[0] == 409
        code, status = post(dict(base, action="status"))
        assert code == 200
        assert post(dict(query, версия=status["версия"]))[0] == 409
        code, saved = post(dict(base, action="save", лот_id=lot, продаж=2,
                                версия=status["версия"], подтверждение=True))
        assert code == 200 and saved["отметка"]["количество"] == 8
        code, preview = post(dict(base, action="preview", версия=saved["версия"]))
        assert code == 200 and preview["требуется"] == 8 and preview["достаточно"] is False
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
