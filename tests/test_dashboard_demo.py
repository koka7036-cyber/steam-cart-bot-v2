import json
import threading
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
    }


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


def test_demo_playerok_inbox_returns_synthetic_chats_and_messages_only_on_request():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {
        "Authorization": f"Bearer {_ДЕМО_ТОКЕН}",
        "Content-Type": "application/json",
    }
    try:
        chats_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/playerok/inbox/chats",
            data=b"{}", method="POST", headers=headers,
        )
        with urllib.request.urlopen(chats_request, timeout=2) as response:
            chats = json.loads(response.read().decode("utf-8"))

        messages_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/playerok/inbox/messages",
            data=json.dumps({"chat_id": "DEMO-PO-CHAT-001"}).encode("utf-8"),
            method="POST", headers=headers,
        )
        with urllib.request.urlopen(messages_request, timeout=2) as response:
            messages = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert chats == {
        "источник": "синтетические данные",
        "чаты": [{
            "chat_id": "DEMO-PO-CHAT-001",
            "последнее_сообщение_от": "ДЕМО: Покупатель Playerok",
            "последнее_сообщение": "ДЕМО: Подскажите, товар доступен?",
            "дата_последнего_сообщения": "2026-12-08T00:00:00Z",
            "непрочитано": 1,
        }],
    }
    assert messages == {
        "источник": "синтетические данные",
        "chat_id": "DEMO-PO-CHAT-001",
        "сообщения": [{
            "автор": "ДЕМО: Покупатель Playerok",
            "текст": "ДЕМО: Подскажите, товар доступен?",
            "создано": "2026-12-08T00:00:00Z",
        }],
    }


def test_playerok_inbox_requires_panel_token_and_rejects_malformed_chat_id():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/api/playerok/inbox"
    try:
        unauthenticated = urllib.request.Request(
            f"{base}/chats", data=b"{}", method="POST",
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(unauthenticated, timeout=2)
        assert error.value.code == 401

        malformed = urllib.request.Request(
            f"{base}/messages",
            data=json.dumps({"chat_id": "DEMO-PO-001\nextra"}).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {_ДЕМО_ТОКЕН}",
                "Content-Type": "application/json",
            },
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(malformed, timeout=2)
        assert error.value.code == 400
        assert "DEMO-PO-001" not in error.value.read().decode("utf-8")

        read_as_get = urllib.request.Request(f"{base}/chats", method="GET")
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(read_as_get, timeout=2)
        assert error.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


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
