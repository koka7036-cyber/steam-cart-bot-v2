import json
import threading
import urllib.error
import urllib.request

import pytest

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
        activity = get("/api/catalog/summary")
        playerok_bindings = get("/api/catalog/bindings?limit=1&platform=Playerok")
        next_bindings = get("/api/catalog/bindings?limit=1&offset=1")
        inventory = get("/api/inventory")
        profiles = get("/api/steam/accounts")["аккаунты"]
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

    assert playerok_bindings["обрезано"] is True
    assert [row["лот_id"] for row in playerok_bindings["привязки"]] == ["demo-item-001"]
    assert next_bindings["всего"] == 4
    assert [row["лот_id"] for row in next_bindings["привязки"]] == ["demo-item-001"]
    assert status["компоненты"][0]["имя"] == "Демо режим"
    assert status["модули"]["доступность"] == "доступна"
    assert len(status["модули"]["манифесты"]) == 1
    assert status["модули"]["манифесты"][0]["название"] == "ДЕМО: пример модуля"
    assert status["модули"]["манифесты"][0]["статус"] == "только манифест"
    assert status["установленные_модули"] == {
        "доступность": "не настроена", "модули": [], "скрыто": 0,
    }
    assert status["сводка_склада_ядра"] == {
        "доступно": 20, "зарезервировано": 2, "использовано": 1,
        "ручная_проверка": 1,
    }
    assert len(orders["заказы"]) == 3
    assert order_summary == {
        "доступна": True,
        "источник": "ядро",
        "всего": 3,
        "в_работе": 1,
        "ручная_проверка": 1,
        "выдача_не_подтверждена": 1,
    }
    assert {row["площадка"] for row in orders["заказы"]} == {
        "FunPay (демо)", "Playerok (демо)"
    }
    assert catalog["товары"][0]["товар_id"] == "DEMO-CARD-001"
    assert activity == {"всего": 5, "активны": 3, "неактивны": 1, "без_статуса": 1}
    assert len(catalog["товары"]) == activity["всего"]
    assert inventory["остатки"] == [{
        "товар_id": "DEMO-CARD-001", "доступно": 8, "зарезервировано": 2,
        "использовано": 1, "ручная_проверка": 1,
    }, {"товар_id": "DEMO-KEY-004", "доступно": 12, "зарезервировано": 0,
        "использовано": 0, "ручная_проверка": 0}]
    assert sum(p["резервы_ядра"]["карточек"] for p in profiles) == inventory["остатки"][0]["зарезервировано"]
    assert sum(p["резервы_ядра"]["на_проверке"] for p in profiles) == inventory["остатки"][0]["ручная_проверка"]
    assert profiles[1]["резервы_ядра"]["неизвестных_выдач"] == 1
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


def test_demo_playerok_inbox_returns_only_synthetic_chat_and_messages():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}/api/playerok/inbox"
    headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"}
    try:
        unauthenticated = urllib.request.Request(f"{base_url}/chats")
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(unauthenticated, timeout=2)
        assert error.value.code == 401

        def get(path):
            request = urllib.request.Request(f"{base_url}/{path}", headers=headers)
            with urllib.request.urlopen(request, timeout=2) as response:
                return json.loads(response.read().decode("utf-8"))

        chats = get("chats")
        messages = get("messages?chat_id=DEMO-CHAT-001")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert chats == {"чаты": [{
        "чат_id": "DEMO-CHAT-001",
        "заголовок": "ДЕМО: Покупатель",
        "предпросмотр": "Как получить товар?",
        "непрочитано": 1,
        "дата": "2026-12-08 10:15",
    }]}
    assert messages == {"сообщения": [
        {
            "сообщение_id": "DEMO-MESSAGE-001",
            "отправитель": "ДЕМО: Покупатель",
        "текст": "Как получить товар?",
            "дата": "2026-12-08 10:14",
        },
        {
            "сообщение_id": "DEMO-MESSAGE-002",
            "отправитель": "ДЕМО: Магазин",
            "текст": "Это синтетический пример; ответ не отправлялся.",
            "дата": "2026-12-08 10:15",
        },
    ]}


def test_demo_pricing_preview_returns_synthetic_dry_run_without_changing_catalog():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"}

    def get(path):
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}{path}", headers=headers
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))

    try:
        catalog_before = get("/api/catalog")
        preview = get(
            "/api/pricing-preview?mode=safe&margin=0.2&sale_fee=0.1&supplier_fee=2&max_change=100&limit=50"
        )
        competitive = get(
            "/api/pricing-preview?mode=competitive&margin=0.2&sale_fee=0.1&supplier_fee=2&max_change=100&limit=50"
        )
        catalog_after = get("/api/catalog")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert preview["режим"] == "safe"
    assert {row["товар_id"] for row in preview["товары"]} == {
        row["товар_id"] for row in catalog_before["товары"]
    }
    assert preview["товары"][0]["товар_id"] == "DEMO-CARD-001"
    assert preview["товары"][0]["статус"] == "dry_run"
    assert preview["товары"][0]["предложенная_цена"] is not None
    assert competitive["товары"][0]["статус"] == "остановить"
    assert competitive["товары"][0]["предложенная_цена"] is None
    assert "сохранённого рыночного предложения" in competitive["товары"][0]["причина"]
    assert catalog_after == catalog_before


def test_demo_asf_farming_status_is_synthetic_and_not_connected_to_asf():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/asf-farming-status",
        data=json.dumps({"профиль": "demo-primary"}).encode("utf-8"), method="POST",
        headers={
            "Authorization": f"Bearer {_ДЕМО_ТОКЕН}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "профиль_asf": "DemoPrimary",
        "подключено": False,
        "состояние_фарма": "демо",
        "игр_сейчас": 1,
        "игр_в_очереди": 2,
        "текущие_игры": [{"app_id": 440, "название": "Демонстрационная игра"}],
    }


def test_demo_asf_log_diagnostics_never_reads_system_log(tmp_path, monkeypatch):
    log_dir = tmp_path / "botforge-panel" / "logs" / "asf"
    log_dir.mkdir(parents=True)
    (log_dir / "asf.log").write_text(
        "TypeLoadException private-secret\n", encoding="utf-8",
    )
    monkeypatch.setenv("APPDATA", str(tmp_path))
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/system/asf-log-diagnostics",
        headers={"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["состояние"] == "демо_недоступно"
    assert "private-secret" not in json.dumps(payload, ensure_ascii=False)
    assert "TypeLoadException" not in json.dumps(payload, ensure_ascii=False)


def test_demo_faq_preview_returns_catalog_answer_and_never_claims_to_send_it():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/catalog/faq-preview",
            data=json.dumps({
                "товар_id": "DEMO-CARD-001",
                "вопрос": "Сколько стоит?",
            }).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {_ДЕМО_ТОКЕН}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "ответ": "В локальном каталоге указана цена: 100.00 RUB.",
        "требуется_оператор": False,
        "не_отправлено": True,
        "сообщение": "Черновик составлен только по полям локального каталога. Черновик не отправлен; проверьте текст перед ручной отправкой.",
    }


def test_demo_faq_preview_routes_stock_question_to_operator_without_claiming_availability():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/catalog/faq-preview",
            data=json.dumps({
                "товар_id": "DEMO-CARD-001",
                "вопрос": "Есть в наличии?",
            }).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {_ДЕМО_ТОКЕН}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload == {
        "ответ": None,
        "требуется_оператор": True,
        "не_отправлено": True,
        "сообщение": "Наличие на площадке не подтверждено каталогом. Передайте вопрос оператору; черновик не отправлен.",
    }
    assert "12" not in payload["сообщение"]


def test_demo_faq_preview_requires_auth_and_rejects_unknown_product():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/catalog/faq-preview"
    body = json.dumps({"товар_id": "DEMO-CARD-001", "вопрос": "Сколько стоит?"}).encode("utf-8")
    try:
        unauthenticated = urllib.request.Request(
            url, data=body, method="POST", headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(unauthenticated, timeout=2)
        assert error.value.code == 401

        unknown = urllib.request.Request(
            url,
            data=json.dumps({"товар_id": "UNKNOWN", "вопрос": "Сколько стоит?"}).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {_ДЕМО_ТОКЕН}",
                "Content-Type": "application/json",
            },
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(unknown, timeout=2)
        assert error.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_faq_preview_rejects_extra_fields_and_query_without_echoing_data():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {
        "Authorization": f"Bearer {_ДЕМО_ТОКЕН}",
        "Content-Type": "application/json",
    }
    base_url = f"http://127.0.0.1:{server.server_port}/api/catalog/faq-preview"
    try:
        request = urllib.request.Request(
            base_url,
            data=json.dumps({
                "товар_id": "DEMO-CARD-001",
                "вопрос": "Сколько стоит?",
                "частный_текст": "не показывать",
            }).encode("utf-8"),
            method="POST",
            headers=headers,
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        assert error.value.code == 400
        assert "не показывать" not in error.value.read().decode("utf-8")

        request = urllib.request.Request(
            f"{base_url}?debug=1",
            data=json.dumps({"товар_id": "DEMO-CARD-001", "вопрос": "Сколько стоит?"}).encode("utf-8"),
            method="POST",
            headers=headers,
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        assert error.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
