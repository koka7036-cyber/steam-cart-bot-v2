import hashlib
import json
import threading
import time
import urllib.request
from decimal import Decimal

from product_catalog import save_catalog
from product_model import Product
from dashboard_local import создать_локальный_сервер
from heartbeat import записать_heartbeat
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def test_local_dashboard_reads_catalog_and_finance_without_starting_bot(tmp_path, monkeypatch):
    product = Product(
        product_id="LOCAL-1", category="Steam", name="Локальный товар",
        source="manual", source_product_id="LOCAL-1", purchase_price=Decimal("4"),
        sale_price=Decimal("10"), currency="RUB", quantity=2,
        delivery_method="manual", risk_level="low",
    )
    save_catalog(tmp_path / "products.json", (product,))
    finance_path = tmp_path / "financial_records.json"
    finance_path.write_text(json.dumps([{
        "confirmed": True, "revenue": "10", "cost": "4", "commission": "1",
        "currency": "RUB", "product": "Локальный товар", "platform": "Локально",
    }]), encoding="utf-8")
    backup_dir = tmp_path / "configured-backups"
    backup_dir.mkdir()
    (backup_dir / "private-archive-name.scbkp").write_bytes(b"not opened")
    monkeypatch.setenv("CARDBOT_BACKUP_DIR", str(backup_dir))
    записать_heartbeat(
        tmp_path / "bot_heartbeat.json",
        revision="a" * 40,
        timestamp=time.time(),
    )
    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    store.добавить_единицы("LOCAL-1", ("unit-1", "unit-2", "unit-3"))
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-dashboard-test-token-00001")
    original_finance = hashlib.sha256(finance_path.read_bytes()).digest()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_port}/", timeout=2) as response:
            page = response.read().decode("utf-8")
        assert "data-demo-autoload" not in page
        assert token not in page

        def get(path):
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}{path}", headers=headers
            )
            with urllib.request.urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        catalog = get("/api/catalog")
        inventory = get("/api/inventory")
        finance = get("/api/finance")
        status = get("/api/status")
        settings = get("/api/settings")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert catalog["товары"][0]["товар_id"] == "LOCAL-1"
    assert inventory["остатки"] == [{
        "товар_id": "LOCAL-1", "доступно": 3, "зарезервировано": 0,
        "использовано": 0, "ручная_проверка": 0,
    }]
    assert finance["прибыль"] == "5"
    assert any(item["имя"] == "Режим панели" for item in status["компоненты"])
    backup_status = next(item for item in status["компоненты"] if item["имя"] == "Резервная копия")
    assert backup_status["подробности"].endswith("содержимое не проверено.")
    assert "private-archive-name" not in backup_status["подробности"]
    bot_status = next(
        item for item in status["компоненты"]
        if item["имя"] == "Процесс бота (heartbeat)"
    )
    assert bot_status["состояние"] == "ок"
    assert "доступность Telegram и площадок отдельно не проверялась" in bot_status["подробности"]
    assert "a" * 40 not in bot_status["подробности"]
    assert settings == {
        "режим": "local_read_only",
        "источник": "явно указанный локальный каталог",
        "только_чтение": True,
        "внешние_подключения": False,
        "автовыдача": False,
        "изменение_цен_и_лотов": False,
    }
    assert status["сводка_склада_ядра"] == {
        "доступно": 3, "зарезервировано": 0, "использовано": 0, "ручная_проверка": 0,
    }
    assert hashlib.sha256(finance_path.read_bytes()).digest() == original_finance
