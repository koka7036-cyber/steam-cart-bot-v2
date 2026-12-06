import json
import threading
import urllib.request

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер


def test_demo_server_exposes_only_synthetic_orders_and_products():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"}
    try:
        def get(path):
            request = urllib.request.Request(
                f"http://127.0.0.1:{server.server_port}{path}", headers=headers
            )
            with urllib.request.urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        status = get("/api/status")
        orders = get("/api/orders")
        order_summary = get("/api/orders/summary")
        catalog = get("/api/catalog")
        inventory = get("/api/inventory")
        warehouse_history = get("/api/inventory/history")
        logs = get("/api/logs")
        settings = get("/api/settings")
        status_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/asf-status",
            data=json.dumps({"профиль": "demo-primary"}).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {_ДЕМО_ТОКЕН}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(status_request, timeout=2) as response:
            asf_status = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert status["компоненты"][0]["имя"] == "Демо режим"
    assert status["сводка_склада_ядра"] == {
        "доступно": 8, "зарезервировано": 2, "использовано": 1,
        "ручная_проверка": 1,
    }
    assert len(orders["заказы"]) == 2
    assert order_summary == {
        "доступна": True,
        "источник": "ядро",
        "в_работе": 0,
        "ручная_проверка": 1,
        "выдача_не_подтверждена": 1,
    }
    assert {row["площадка"] for row in orders["заказы"]} == {
        "FunPay (демо)", "Playerok (демо)"
    }
    assert catalog["товары"][0]["товар_id"] == "DEMO-CARD-001"
    assert inventory["остатки"] == [{
        "товар_id": "DEMO-CARD-001", "доступно": 8, "зарезервировано": 2,
        "использовано": 1, "ручная_проверка": 1,
    }]
    assert warehouse_history["операции"] == [{
        "дата_время": "2026-12-06T00:00:00Z",
        "действие": "Поступление на склад",
        "товар_id": "DEMO-CARD-001",
        "количество": 3,
    }]
    assert logs["журналы"][0]["имя"] == "демо.log"
    assert logs["журналы"][0]["синтетические"] is True
    assert settings == {
        "режим": "demo",
        "источник": "синтетические данные",
        "только_чтение": True,
        "внешние_подключения": False,
        "автовыдача": False,
        "изменение_цен_и_лотов": False,
    }
    assert "внешние подключения" in logs["журналы"][0]["строки"][1]
    assert asf_status == {
        "сообщение_asf": "ДЕМО: DemoPrimary работает (синтетический ответ).",
        "связь_steamid64": "не подтверждена",
    }
