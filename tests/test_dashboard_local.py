import hashlib
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from contextlib import closing
from decimal import Decimal
from hashlib import sha256

import pytest

from product_catalog import save_catalog
from product_model import Product
from dashboard_local import создать_локальный_сервер
from heartbeat import записать_heartbeat
from plugin_manager import МенеджерМодулей, прочитать_состояние_модулей
from plugin_registry import МанифестМодуля
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, ТорговоеСобытие
from playerok_orders import enqueue_pending_notification, save_orders, set_pending_notification_state


def test_local_steam_mapping_is_authenticated_read_only_and_redacted(tmp_path):
    product = Product(
        product_id="LOCAL-1", category="Steam", name="Локальный товар",
        source="manual", source_product_id="LOCAL-1", purchase_price=Decimal("4"),
        sale_price=Decimal("10"), currency="RUB", quantity=2,
        delivery_method="manual", risk_level="low",
    )
    save_catalog(tmp_path / "products.json", (product,))
    owner = "76561198000000001"
    (tmp_path / "inventory_cache.json").write_text(json.dumps({
        "steamid64": owner, "updated_at": 100, "total_cards": 2,
        "games": {"Game": {"Card": ["1", "2"]}},
    }), encoding="utf-8")
    (tmp_path / "steam_product_map.json").write_text(json.dumps({
        "version": 1, "unit_to_product": {f"steam-card:v1:{owner}:1": "LOCAL-1"},
    }), encoding="utf-8")
    before = {p.name: p.read_bytes() for p in tmp_path.glob("*.json")}
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="steam-map-read-only-test-token-00001")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/api/steam/product-mapping"
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=2)
        assert error.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(request, timeout=2) as response:
            raw = response.read().decode("utf-8")
        assert json.loads(raw) == {"состояние": "готово", "карточек": 2, "привязано": 1,
                                   "без_привязки": 1, "вне_снимка": 0}
        assert owner not in raw and "LOCAL-1" not in raw
        assert {p.name: p.read_bytes() for p in tmp_path.glob("*.json")} == before
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_does_not_expose_demo_steam_route_preview(tmp_path):
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-steam-route-preview-token-00001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/api/demo/steam-route-preview"
        with pytest.raises(urllib.error.HTTPError) as unauthenticated:
            urllib.request.urlopen(url, timeout=2)
        assert unauthenticated.value.code == 401
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        with pytest.raises(urllib.error.HTTPError) as authenticated:
            urllib.request.urlopen(request, timeout=2)
        assert authenticated.value.code == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("endpoint", ["asf-process-demo", "asf-process"])
def test_local_dashboard_rejects_demo_asf_process_controls(tmp_path, endpoint):
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-dashboard-test-token-00001")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/system/{endpoint}",
            data=json.dumps({"действие": "start"}).encode("utf-8"),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        assert error.value.code == 405
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_registered_asf_control_requires_bearer_token(tmp_path):
    preview = {"действие": "запуск", "экземпляр": "Тестовый экземпляр", "подтверждение": "A" * 32}
    calls = []

    def control(payload):
        calls.append(payload)
        return preview

    server, token = создать_локальный_сервер(
        tmp_path, порт=0, управление_процессом_asf=control,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        with urllib.request.urlopen(base, timeout=2) as response:
            assert 'id="панель-процесса-asf" data-enabled="true"' in response.read().decode("utf-8")
        request = urllib.request.Request(
            base + "/api/system/asf-process", method="POST",
            data=json.dumps({"экземпляр": "default", "действие": "start"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=2)
        assert error.value.code == 401
        assert calls == []
        request.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(request, timeout=2) as response:
            assert json.loads(response.read()) == preview
        assert calls == [{"действие": "start"}]

        unknown = urllib.request.Request(
            base + "/api/system/asf-process", method="POST",
            data=json.dumps({"экземпляр": "other", "действие": "start"}).encode("utf-8"),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(unknown, timeout=2)
        assert error.value.code == 409
        assert calls == [{"действие": "start"}]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_reads_installed_plugins_without_exposing_or_changing_packages(tmp_path):
    package = b"synthetic-private-plugin-payload"
    plugin_db = tmp_path / "plugin_manager.sqlite3"
    manager = МенеджерМодулей(
        plugin_db,
        authorize=lambda *_args: True,
        verify_source=lambda *_args: True,
        clock=lambda: 1_800_000_000.0,
    )
    manager.установить(
        МанифестМодуля(
            название="Тестовый модуль",
            версия="1.2.3",
            автор_источник="private-source-sentinel",
            контрольная_сумма=sha256(package).hexdigest(),
            права=("catalog.read",),
            зависимости=(),
            совместимая_версия_проекта=">=3.0",
            лицензия="MIT",
        ),
        package,
        actor_id=7,
    )
    digest_before = hashlib.sha256(plugin_db.read_bytes()).digest()
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="plugin-dashboard-test-token-000001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/status",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    catalog = payload["установленные_модули"]
    assert catalog["доступность"] == "доступна"
    assert catalog["модули"] == [{
        "название": "Тестовый модуль",
        "версия": "1.2.3",
        "включён": False,
        "код_исполняется": False,
        "целостность": "проверена",
    }]
    serialized = json.dumps(payload, ensure_ascii=False)
    assert package.decode() not in serialized
    assert "private-source-sentinel" not in serialized
    assert "catalog.read" not in serialized
    assert hashlib.sha256(plugin_db.read_bytes()).digest() == digest_before
    assert прочитать_состояние_модулей(plugin_db)["модули"][0]["код_исполняется"] is False


def test_local_dashboard_uses_configured_data_directory_for_playerok_sdk_runtime(tmp_path, monkeypatch):
    import services.playerok_chat_reader as reader_module

    calls = []

    def fake_inbox_provider(view, chat_id=None, *, каталог_данных=None):
        calls.append((view, chat_id, каталог_данных))
        return {"чаты": []}

    monkeypatch.setattr(reader_module, "поставщик_чата_playerok", fake_inbox_provider)
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="playerok-data-directory-test-token-000001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/playerok/inbox/chats",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["чаты"] == []
    assert calls == [("чаты", None, tmp_path.resolve())]


def test_local_dashboard_reads_plugin_manifests_from_data_dir_without_exposing_source_or_creating_db(tmp_path):
    manifests_path = tmp_path / "plugins.json"
    manifests_path.write_text(json.dumps([{
        "название": "Локальный тестовый манифест",
        "версия": "1.0.0",
        "автор_источник": "private-manifest-source-sentinel",
        "контрольная_сумма": "0" * 64,
        "права": ["catalog.read"],
        "зависимости": [],
        "совместимая_версия_проекта": ">=3.0",
        "лицензия": "MIT",
    }]), encoding="utf-8")
    digest_before = hashlib.sha256(manifests_path.read_bytes()).digest()
    manager_db = tmp_path / "plugin_manager.sqlite3"
    assert not manager_db.exists()

    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="plugin-manifest-test-token-000001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/status",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["модули"] == {
        "доступность": "доступна",
        "манифесты": [{
            "название": "Локальный тестовый манифест",
            "версия": "1.0.0",
            "статус": "только манифест",
            "детали": "доверие: требует_проверки; права: catalog.read; зависимости: нет",
            "доверие": "требует проверки",
            "права": "catalog.read",
            "зависимости": "нет",
        }],
        "скрыто": 0,
    }
    assert payload["установленные_модули"] == {
        "доступность": "не настроена", "модули": [], "скрыто": 0,
    }
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "private-manifest-source-sentinel" not in serialized
    assert "0" * 64 not in serialized
    assert hashlib.sha256(manifests_path.read_bytes()).digest() == digest_before
    assert not manager_db.exists()


def test_local_dashboard_catalog_activity_counts_all_rows_before_filtering(tmp_path):
    path = tmp_path / "products.json"
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def get(endpoint, *, authenticated=True):
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/catalog{endpoint}",
            headers={"Authorization": f"Bearer {token}"} if authenticated else {},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            assert response.headers["Cache-Control"] == "no-store"
            return json.loads(response.read())

    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            get("/summary", authenticated=False)
        assert error.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as error:
            get("/summary")
        assert error.value.code == 503 and not path.exists()
        save_catalog(path, [])
        assert get("/summary") == {"всего": 0, "активны": 0, "неактивны": 0, "без_статуса": 0}
        products = [
            Product(f"p-{i:03}", "Игры", f"Ключ {i}", "private", "secret", 3, 5, "RUB",
                    0 if i > 100 else 1, "manual", "low",
                    catalog_active=True if i > 100 else None if i == 100 else False)
            for i in range(103)
        ]
        save_catalog(path, products)
        original = path.read_bytes()
        assert get("/summary") == {"всего": 103, "активны": 2, "неактивны": 100, "без_статуса": 1}
        page = get("?activity=active&limit=1&offset=1")
        assert page["всего"] == 2 and not page["обрезано"]
        assert page["товары"][0]["товар_id"] == "p-102" and page["товары"][0]["активен"] is True
        assert "secret" not in str(page) and "private" not in str(page)
        assert get("?activity=inactive&limit=1")["обрезано"] is True
        assert get("?activity=unknown")["товары"][0]["товар_id"] == "p-100"
        assert get("?activity=all&q=P-102")["всего"] == 1
        assert path.read_bytes() == original
        path.write_text("[{}]", encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError) as error:
            get("/summary")
        assert error.value.code == 503
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_local_dashboard_reads_catalog_and_finance_without_starting_bot(tmp_path, monkeypatch):
    product = Product(
        product_id="LOCAL-1", category="Steam", name="Локальный товар",
        source="manual", source_product_id="LOCAL-1", purchase_price=Decimal("4"),
        sale_price=Decimal("10"), currency="RUB", quantity=2,
        delivery_method="manual", risk_level="low",
    )
    save_catalog(tmp_path / "products.json", (product,))
    original_catalog = hashlib.sha256((tmp_path / "products.json").read_bytes()).digest()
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
    store.зачислить_поступление("receipt-local", "LOCAL-1", ("unit-1", "unit-2", "unit-3"))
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
        warehouse_history = get("/api/inventory/history")
        finance = get("/api/finance")
        status = get("/api/status")
        settings = get("/api/settings")
        faq_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/catalog/faq-preview",
            data=json.dumps({"товар_id": "LOCAL-1", "вопрос": "Сколько стоит?"}).encode("utf-8"),
            method="POST",
            headers={**headers, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(faq_request, timeout=2) as response:
            faq_preview = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert catalog["товары"][0]["товар_id"] == "LOCAL-1"
    assert faq_preview == {
        "ответ": "В локальном каталоге указана цена: 10 RUB.",
        "требуется_оператор": False,
        "не_отправлено": True,
        "сообщение": "Черновик составлен только по полям локального каталога. Черновик не отправлен; проверьте текст перед ручной отправкой.",
    }
    assert hashlib.sha256((tmp_path / "products.json").read_bytes()).digest() == original_catalog
    assert inventory["остатки"] == [{
        "товар_id": "LOCAL-1", "доступно": 3, "зарезервировано": 0,
        "использовано": 0, "ручная_проверка": 0,
    }]
    assert warehouse_history["операции"] == [{
        "дата_время": warehouse_history["операции"][0]["дата_время"],
        "действие": "Поступление на склад",
        "товар_id": "LOCAL-1",
        "количество": 3,
    }]
    assert "unit-1" not in json.dumps(warehouse_history)
    assert finance["прибыль"] == "5"
    assert any(item["имя"] == "Режим панели" for item in status["компоненты"])
    assert status["установленные_модули"] == {
        "доступность": "не настроена", "модули": [], "скрыто": 0,
    }
    assert not (tmp_path / "plugin_manager.sqlite3").exists()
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


def test_local_dashboard_reports_update_recovery_marker_read_only(tmp_path, monkeypatch):
    marker = tmp_path / "update-recovery.marker"
    marker_content = "private recovery payload sentinel"
    marker.write_text(marker_content, encoding="utf-8")
    monkeypatch.setenv("CARDBOT_UPDATE_RECOVERY_MARKER", str(marker))

    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="update-recovery-dashboard-test-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/status",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    components = {item["имя"]: item for item in payload["компоненты"]}
    recovery = components.get("Восстановление обновления")
    assert recovery is not None
    assert recovery["состояние"] == "ошибка"
    assert "ручная проверка" in recovery["подробности"].lower()
    serialized = json.dumps(payload, ensure_ascii=False)
    assert str(marker) not in serialized
    assert marker_content not in serialized
    assert marker.read_text(encoding="utf-8") == marker_content


def test_local_dashboard_compares_saved_supplier_candidates_read_only(tmp_path):
    candidates_path = tmp_path / "supplier_candidates.json"
    candidates_path.write_text(json.dumps([{
        "supplier": "Synthetic Supplier",
        "price": "10",
        "available": 2,
        "lead_hours": "1",
        "success": "1",
        "returns": "0",
        "risk": "0",
        "currency": "RUB",
        "sale_currency": "RUB",
        "sale_price": "20",
        "required_quantity": 1,
    }, {
        "supplier": "Synthetic Unavailable Supplier",
        "price": "1",
        "available": 0,
        "currency": "USD",
        "sale_currency": "RUB",
        "sale_price": "20",
        "required_quantity": 1,
    }]), encoding="utf-8")
    original_digest = hashlib.sha256(candidates_path.read_bytes()).digest()

    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="supplier-comparison-dashboard-test-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/suppliers/compare",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert set(payload) == {"текст"}
    comparison = payload["текст"]
    assert "Synthetic Supplier" in comparison
    assert "Synthetic Unavailable Supplier: недостаточный остаток: 0 из 1 шт." in comparison
    assert "цена 10 RUB" in comparison
    assert "прибыль 10" in comparison
    assert "пробный расчёт" in comparison
    assert "закупка, оплата и передача на склад не выполнялись" in comparison
    assert hashlib.sha256(candidates_path.read_bytes()).digest() == original_digest


def test_local_dashboard_reports_missing_supplier_candidates_without_error(tmp_path):
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="missing-supplier-dashboard-test-token-00001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/suppliers/compare",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert "Нет явно сохранённых кандидатов" in payload["текст"]


def test_local_dashboard_hides_corrupt_supplier_candidate_details(tmp_path):
    candidates_path = tmp_path / "supplier_candidates.json"
    secret_marker = "private-corrupt-candidate-sentinel"
    candidates_path.write_text(secret_marker, encoding="utf-8")
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="corrupt-supplier-dashboard-test-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/suppliers/compare",
            headers={"Authorization": f"Bearer {token}"},
        )
        with pytest.raises(urllib.error.HTTPError) as response:
            urllib.request.urlopen(request, timeout=2)
        body = response.value.read().decode("utf-8")
        assert response.value.code == 503
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert secret_marker not in body
    assert str(candidates_path) not in body
    assert candidates_path.read_text(encoding="utf-8") == secret_marker


def test_local_dashboard_reports_read_only_playerok_queue_aggregates(tmp_path):
    database_path = tmp_path / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    store.принять_событие(ТорговоеСобытие(
        "Playerok", "private-event-id", "DEAL_STATUS_CHANGED:paid",
        "Playerok:private-event-id", "private-order-id",
    ))
    original_database = hashlib.sha256(database_path.read_bytes()).digest()
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-queue-read-only-test-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["очередь"] == 1
    assert payload["сводка_очереди"] == {
        "готово": 1,
        "отложено": 0,
        "обрабатывается": 0,
        "ручная_проверка": 0,
        "завершено": 0,
    }
    assert payload["уведомления_playerok"] is None
    assert "private-event-id" not in json.dumps(payload)
    assert "private-order-id" not in json.dumps(payload)
    assert hashlib.sha256(database_path.read_bytes()).digest() == original_database


def test_local_dashboard_reports_separate_read_only_funpay_queue(tmp_path):
    database_path = tmp_path / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    for source, event_id in (("FunPay", "private-fp-1"), ("FunPay", "private-fp-2"),
                             ("Playerok", "private-pl-1")):
        store.принять_событие(ТорговоеСобытие(
            source, event_id, "paid", f"{source}:{event_id}", f"order-{event_id}",
        ))
    original_database = hashlib.sha256(database_path.read_bytes()).digest()
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-funpay-queue-read-only-test-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/status",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert payload["сводка_очереди_funpay"] == {
        "готово": 2, "отложено": 0, "обрабатывается": 0,
        "ручная_проверка": 0, "завершено": 0,
    }
    assert payload["сводка_очереди"]["готово"] == 1
    assert "private-fp" not in json.dumps(payload)
    assert hashlib.sha256(database_path.read_bytes()).digest() == original_database


def test_local_dashboard_reports_read_only_playerok_notification_counts(tmp_path):
    ledger_path = tmp_path / "playerok_orders.json"
    ledger = {"orders": {}}
    notifications = (
        ("a" * 64, "chat-a"),
        ("b" * 64, "chat-b"),
        ("c" * 64, "chat-c"),
    )
    for notification_id, chat_id in notifications:
        enqueue_pending_notification(
            ledger,
            notification_id=notification_id,
            chat_id=chat_id,
            text=f"private notification {chat_id}",
        )
    set_pending_notification_state(ledger, "b" * 64, "sending")
    set_pending_notification_state(ledger, "c" * 64, "manual_review")
    save_orders(ledger, ledger_path)
    original_bytes = ledger_path.read_bytes()

    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="playerok-notification-summary-read-only-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/status",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert payload["уведомления_playerok"] == {
        "ожидают_отправки": 1,
        "отправляются": 1,
        "ручная_проверка": 1,
    }
    assert "private notification" not in json.dumps(payload)
    assert "chat-a" not in json.dumps(payload)
    assert "a" * 64 not in json.dumps(payload)
    assert ledger_path.read_bytes() == original_bytes


def test_local_dashboard_reads_only_validated_steam_profiles(tmp_path):
    import urllib.error

    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="steam-profile-read-only-test-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": f"Bearer {token}"}

    def get_accounts():
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/accounts", headers=headers,
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))

    try:
        missing = get_accounts()
        assert missing["состояние"] == "файл не найден"

        path = tmp_path / "steam_accounts.json"
        path.write_text(json.dumps({
            "active": "main",
            "accounts": {"main": {
                "display_name": "Основной",
                "steam_id": "76561198000000001",
                "asf_bot": "primary-asf",
                "password": "never expose",
            }},
        }), encoding="utf-8")
        original = hashlib.sha256(path.read_bytes()).digest()
        configured = get_accounts()
        assert configured["состояние"] == "настроено"
        assert configured["связь"] == "не проверена"
        assert len(configured["аккаунты"][0].pop("версия_привязки")) == 64
        assert len(configured["аккаунты"][0].pop("версия_меток")) == 64
        assert configured["аккаунты"] == [{
            "имя": "main", "отображаемое_имя": "Основной",
            "steam_id": "76561198000000001", "asf_bot": "primary-asf",
            "asf_ipc_scope": "shared",
        }]
        assert "never expose" not in json.dumps(configured)
        assert hashlib.sha256(path.read_bytes()).digest() == original

        path.write_text("{broken", encoding="utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/accounts", headers=headers,
        )
        try:
            urllib.request.urlopen(request, timeout=2)
            raise AssertionError("Повреждённая конфигурация должна возвращать 503")
        except urllib.error.HTTPError as error:
            assert error.code == 503
            assert b"steam_accounts.json" not in error.read()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _metadata_tag(base, token, profile="main"):
    request = urllib.request.Request(f"{base}/api/steam/accounts", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=3) as response:
        accounts = json.load(response)["аккаунты"]
    revision = next(row["версия_меток"] for row in accounts if row["имя"] == profile)
    return f'"{revision}"'


def test_local_dashboard_checks_metadata_version_before_save(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import urllib.error
    import dashboard_local
    monkeypatch.setattr(dashboard_local, "get_asf_ipc_scope", lambda _: "not-configured")
    config = tmp_path / "steam_accounts.json"
    labels = tmp_path / "steam_account_metadata.json"
    owner = {"steam_id": "76561198000000001", "asf_bot": "First"}
    settings = {"accounts": {"main": owner, "reserve": {"steam_id": "76561198000000002", "asf_bot": "Second"}}}

    def write():
        config.write_text(json.dumps(settings), encoding="utf-8")

    write()
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    base = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def save(tag, group="Тест", name="main"):
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        if tag is not None:
            headers["If-Match"] = tag
        body = json.dumps({"профиль": name, "группа": group, "роль": "Фарм"}).encode()
        request = urllib.request.Request(base + "/api/steam/account-metadata", data=body, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                return response.status, response.headers["ETag"]
        except urllib.error.HTTPError as error:
            with error:
                assert "76561198" not in error.read().decode()
                return error.code, None

    try:
        version = _metadata_tag(base, token)
        assert save(None)[0] == 428
        assert save("*")[0] == 412
        assert save(version, name="reserve")[0] == 412
        for key, changed in (("asf_bot", "Another"), ("steam_id", "76561198000000003")):
            original = owner[key]
            owner[key] = changed
            write()
            assert save(version)[0] == 412
            owner[key] = original
            write()
        assert not labels.exists()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda value: save(version, value), ("Лето", "Зима")))
        assert sorted(status for status, _ in outcomes) in ([200, 412], [200, 503])
        updated = next(tag for status, tag in outcomes if status == 200)
        assert updated != version and updated == _metadata_tag(base, token)
        before = labels.read_bytes()
        assert save(version)[0] == 412
        assert before == labels.read_bytes()
        del settings["accounts"]["main"]
        write()
        assert save(updated)[0] == 404
        assert before == labels.read_bytes()
        assert save(_metadata_tag(base, token, "reserve"), name="reserve")[0] == 200
        before_accounts = json.loads(before)["accounts"]
        after_accounts = json.loads(labels.read_bytes())["accounts"]
        main_identity = next(key for key, record in before_accounts.items() if record["профиль"] == "main")
        assert before_accounts[main_identity] == after_accounts[main_identity]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_local_dashboard_checks_binding_after_staging_metadata(tmp_path, monkeypatch):
    import dashboard_local
    import urllib.error
    monkeypatch.setattr(dashboard_local, "get_asf_ipc_scope", lambda _: "not-configured")
    config = tmp_path / "steam_accounts.json"
    metadata = tmp_path / "steam_account_metadata.json"
    account = {"steam_id": "76561198000000001", "asf_bot": "First"}
    config.write_text(json.dumps({"accounts": {"main": account}}), encoding="utf-8")
    initial = json.dumps({"version": 1, "accounts": {"main": {"группа": "Склад", "роль": "Фарм"}}}).encode()
    metadata.write_bytes(initial)
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    base = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original = dashboard_local.SteamAccountMetadataStore.save
    newer = json.dumps({"accounts": {"main": {**account, "steam_id": "76561198000000002"}}}).encode()

    def before_commit(self, *args, before_replace, **kwargs):
        def switch_account():
            assert list(tmp_path.glob(".steam_account_metadata.json.*.tmp"))
            config.write_bytes(newer)
            before_replace()
        return original(self, *args, before_replace=switch_account, **kwargs)

    monkeypatch.setattr(dashboard_local.SteamAccountMetadataStore, "save", before_commit)
    try:
        request = urllib.request.Request(
            base + "/api/steam/account-metadata",
            data=json.dumps({"профиль": "main", "группа": "Новая", "роль": ""}).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                     "If-Match": _metadata_tag(base, token)},
        )
        with pytest.raises(urllib.error.HTTPError) as failure:
            urllib.request.urlopen(request, timeout=3)
        assert failure.value.code == 412
        assert config.read_bytes() == newer and metadata.read_bytes() == initial
        assert not list(tmp_path.glob(".steam_account_metadata.json.*.tmp"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_local_dashboard_saves_profile_metadata_without_changing_account_config(tmp_path):
    import urllib.error

    token = "steam-account-metadata-test-token-0001"
    config_path = tmp_path / "steam_accounts.json"
    config_path.write_text(json.dumps({
        "active": "main",
        "accounts": {"main": {
            "display_name": "Основной",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
            "password": "never expose",
        }},
    }), encoding="utf-8")
    config_before = config_path.read_bytes()
    server, actual_token = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"

    def post(payload, *, authorized=True):
        headers = {"Content-Type": "application/json"}
        if authorized:
            headers["Authorization"] = f"Bearer {actual_token}"
            headers["If-Match"] = _metadata_tag(base, actual_token)
        request = urllib.request.Request(
            f"{base}/api/steam/account-metadata",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers=headers,
        )
        return urllib.request.urlopen(request, timeout=2)

    try:
        with pytest.raises(urllib.error.HTTPError) as unauthorized:
            post({"профиль": "main", "группа": "Основные", "роль": "Фарм"}, authorized=False)
        assert unauthorized.value.code == 401

        with post({"профиль": "main", "группа": "Основные", "роль": "Фарм"}) as response:
            assert response.status == 200
            assert json.loads(response.read().decode("utf-8")) == {
                "группа": "Основные", "роль": "Фарм",
            }

        accounts_request = urllib.request.Request(
            f"{base}/api/steam/accounts",
            headers={"Authorization": f"Bearer {actual_token}"},
        )
        with urllib.request.urlopen(accounts_request, timeout=2) as response:
            accounts = json.loads(response.read().decode("utf-8"))
        assert accounts["аккаунты"][0]["группа"] == "Основные"
        assert accounts["аккаунты"][0]["роль"] == "Фарм"
        assert "never expose" not in json.dumps(accounts)
        assert config_path.read_bytes() == config_before

        with pytest.raises(urllib.error.HTTPError) as unknown_profile:
            post({"профиль": "removed", "группа": "Основные", "роль": "Фарм"})
        assert unknown_profile.value.code == 404
        with pytest.raises(urllib.error.HTTPError) as extra_field:
            post({"профиль": "main", "группа": "Основные", "роль": "Фарм", "steam_id": "x"})
        assert extra_field.value.code == 400
        with pytest.raises(urllib.error.HTTPError) as invalid_confirmation:
            post({
                "профиль": "main", "группа": "Основные", "роль": "Фарм",
                "подтвердить_старые_метки": "да",
            })
        assert invalid_confirmation.value.code == 400
        metadata_document = json.loads(
            (tmp_path / "steam_account_metadata.json").read_text(encoding="utf-8")
        )
        assert metadata_document["version"] == 2
        assert metadata_document["legacy"] == {}
        assert list(metadata_document["accounts"].values()) == [{
            "профиль": "main",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
            "группа": "Основные",
            "роль": "Фарм",
        }]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_rejects_profile_metadata_save_during_store_snapshot(tmp_path):
    from runtime.process_guards import acquire_store_snapshot_guard

    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "accounts": {"main": {
            "display_name": "Основной",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
        }},
    }), encoding="utf-8")
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="steam-account-metadata-snapshot-lock-001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/account-metadata",
        data=json.dumps({"профиль": "main", "группа": "Основные", "роль": "Фарм"}).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "If-Match": _metadata_tag(f"http://127.0.0.1:{server.server_port}", token)},
    )
    try:
        held = acquire_store_snapshot_guard(tmp_path)
        assert held is not None
        with held, pytest.raises(urllib.error.HTTPError) as failure:
            urllib.request.urlopen(request, timeout=2)
        assert failure.value.code == 503
        assert not (tmp_path / "steam_account_metadata.json").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_normalizes_whitespace_profile_key_for_metadata(tmp_path):
    token = "steam-account-metadata-whitespace-test-001"
    config_path = tmp_path / "steam_accounts.json"
    config_path.write_text(json.dumps({
        "accounts": {" main ": {
            "display_name": "Основной",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
        }},
    }), encoding="utf-8")
    original_config = config_path.read_bytes()
    server, actual_token = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    headers = {"Authorization": f"Bearer {actual_token}"}
    try:
        save = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/account-metadata",
            data=json.dumps({"профиль": "main", "группа": "Основные", "роль": "Фарм"}).encode("utf-8"),
            method="POST",
            headers={**headers, "Content-Type": "application/json",
                     "If-Match": _metadata_tag(f"http://127.0.0.1:{server.server_port}", actual_token)},
        )
        with urllib.request.urlopen(save, timeout=2) as response:
            assert response.status == 200
        listing = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/accounts", headers=headers,
        )
        with urllib.request.urlopen(listing, timeout=2) as response:
            account = json.loads(response.read().decode("utf-8"))["аккаунты"][0]
        assert account["имя"] == "main"
        assert account["группа"] == "Основные"
        assert account["роль"] == "Фарм"
        assert config_path.read_bytes() == original_config
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_rejects_profile_keys_ambiguous_after_normalization(tmp_path):
    token = "steam-account-metadata-collision-test-001"
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "accounts": {
            "main": {
                "display_name": "Основной",
                "steam_id": "76561198000000001",
                "asf_bot": "primary-asf",
            },
            " main ": {
                "display_name": "Резервный",
                "steam_id": "76561198000000002",
                "asf_bot": "secondary-asf",
            },
        },
    }), encoding="utf-8")
    server, actual_token = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/accounts",
        headers={"Authorization": f"Bearer {actual_token}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as failure:
            urllib.request.urlopen(request, timeout=2)
        assert failure.value.code == 503
        assert not (tmp_path / "steam_account_metadata.json").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_does_not_replace_corrupted_profile_metadata(tmp_path):
    import urllib.error

    token = "steam-account-metadata-corrupt-token-0001"
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "accounts": {"main": {
            "display_name": "Основной",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
        }},
    }), encoding="utf-8")
    path = tmp_path / "steam_account_metadata.json"
    path.write_text("{broken", encoding="utf-8")
    original = path.read_bytes()
    server, actual_token = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/account-metadata",
        data=json.dumps({"профиль": "main", "группа": "Основные", "роль": "Фарм"}).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bearer {actual_token}", "Content-Type": "application/json"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as failure:
            urllib.request.urlopen(request, timeout=2)
        assert failure.value.code == 503
        assert path.read_bytes() == original
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_reads_asf_inventory_only_after_explicit_profile_request(tmp_path, monkeypatch):
    import steam_asf

    product = Product(
        product_id="LOCAL-1", category="Steam", name="Локальный товар",
        source="manual", source_product_id="LOCAL-1", purchase_price=Decimal("4"),
        sale_price=Decimal("10"), currency="RUB", quantity=2,
        delivery_method="manual", risk_level="low",
    )
    save_catalog(tmp_path / "products.json", (product,))
    (tmp_path / "steam_set_rules.json").write_text(json.dumps({
        "version": 1, "products": {"LOCAL-1": [["987", "0"]]},
    }), encoding="utf-8")

    path = tmp_path / "steam_accounts.json"
    path.write_text(json.dumps({"active": "main", "accounts": {"main": {
        "display_name": "Основной", "steam_id": "76561198000000001", "asf_bot": "primary-asf",
    }}}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(steam_asf, "get_inventory_for_dashboard", lambda bot: calls.append(bot) or {
        "success": True,
        "assets": [{"assetid": "123456", "classid": "987", "instanceid": "0"}],
        "descriptions": [{
            "classid": "987", "instanceid": "0", "market_hash_name": "Card",
            "tags": [
                {"internal_name": "item_class_2"},
                {"internal_name": "cardborder_0"},
                {"category": "Game", "localized_tag_name": "Game"},
            ],
        }],
        "more_items": False,
    })
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="steam-inventory-read-only-test-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert calls == []
        body = json.dumps({"профиль": "main"}).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/inventory",
            data=body, method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            result = json.loads(response.read().decode("utf-8"))
        assert calls == ["primary-asf"]
        assert result["связь_steamid64"] == "не подтверждена"
        assert result["карточки"] == [{"игра": "Game", "карточка": "Card", "количество": 1}]
        assert result["наборы_по_правилам"] == {
            "строки": [{"название": "Локальный товар", "наборов": 1}], "обрезано": False,
        }
        assert "123456" not in json.dumps(result)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_requests_asf_status_only_after_manual_click(tmp_path, monkeypatch):
    import steam_asf

    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "main", "accounts": {"main": {
            "display_name": "Основной", "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
        }},
    }), encoding="utf-8")
    calls = []
    monkeypatch.setattr(
        steam_asf, "get_bot_status_for_dashboard",
        lambda bot: calls.append(bot) or (True, "primary-asf: работает"),
    )
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="steam-status-read-only-test-token",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert calls == []
        profile_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/accounts",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(profile_request, timeout=2) as response:
            profiles = json.loads(response.read().decode("utf-8"))
        assert profiles["связь"] == "не проверена"
        assert calls == []

        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/asf-status",
            data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            status = json.loads(response.read().decode("utf-8"))
        assert calls == ["primary-asf"]
        assert status["сообщение_asf"] == "primary-asf: работает"
        assert status["связь_steamid64"] == "не подтверждена"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_requests_asf_farming_status_only_after_manual_click(tmp_path, monkeypatch):
    import steam_asf

    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "main", "accounts": {"main": {
            "display_name": "Основной", "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
        }},
    }), encoding="utf-8")
    calls = []
    monkeypatch.setattr(
        steam_asf, "get_farming_status_for_dashboard",
        lambda bot: calls.append(bot) or {
            "профиль_asf": bot, "подключено": True, "состояние_фарма": "активен",
            "игр_сейчас": 1, "игр_в_очереди": 2,
        },
    )
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="steam-farming-read-only-test-token",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert calls == []
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/asf-farming-status",
            data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            status = json.loads(response.read().decode("utf-8"))
        assert calls == ["primary-asf"]
        assert status == {
            "профиль_asf": "primary-asf", "подключено": True,
            "состояние_фарма": "активен", "игр_сейчас": 1, "игр_в_очереди": 2,
        }
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_checks_asf_identity_only_after_manual_request(tmp_path, monkeypatch):
    import steam_asf

    path = tmp_path / "steam_accounts.json"
    path.write_text(json.dumps({"active": "main", "accounts": {"main": {
        "display_name": "Основной", "steam_id": "76561198000000001", "asf_bot": "primary-asf",
    }}}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard", lambda bot, steam_id: (
        calls.append((bot, steam_id))
        or {"состояние": "подтверждено", "подключено": True, "совпадает": True}
    ))
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="steam-identity-read-only-test-token",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert calls == []
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/steam/asf-identity-check",
            data=json.dumps({"профиль": "main"}).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            result = json.loads(response.read().decode("utf-8"))
        assert calls == [("primary-asf", "76561198000000001")]
        assert result == {"состояние": "подтверждено", "подключено": True, "совпадает": True}
        assert "76561198000000001" not in json.dumps(result)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("scenario", ["platform", "state", "ledger_conflict"])
def test_local_dashboard_filters_core_orders_before_limit(tmp_path, scenario):
    by_state = scenario != "platform"
    if scenario == "ledger_conflict":
        (tmp_path / "playerok_orders.json").write_text(json.dumps({"orders": {
            "z-deal-after-limit": {
                "deal_id": "z-deal-after-limit",
                "platform_status": "problem",
                "fulfillment_status": "problem",
            },
        }}), encoding="utf-8")
    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    for platform, order_id in [
        *(("Playerok" if by_state else "FunPay", f"a-{index:03d}") for index in range(100)),
        ("Playerok", "z-deal-after-limit"),
    ]:
        store.сохранить_снимок_заказа(
            Заказ(platform, order_id, "STEAM-SET", 1,
                  СостояниеЗаказа.РУЧНАЯ_ПРОВЕРКА if scenario == "state" and order_id.startswith("z-")
                  else СостояниеЗаказа.ОПЛАЧЕН, f"key:{order_id}"),
            ожидаемая_ревизия=None,
        )
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-dashboard-platform-filter-token",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        state_filter = "&state=manual_review" if by_state else ""
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/orders?limit=10&platform=playerok{state_filter}",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert [order["заказ_id"] for order in payload["заказы"]] == ["z-deal-after-limit"]
        if scenario == "ledger_conflict":
            assert payload["заказы"][0]["источник"] == "sqlite_core+playerok_ledger"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_finds_exact_order_outside_recent_list(tmp_path):
    database = tmp_path / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(database)
    for index in range(101):
        order_id = f"FP{index:03}"
        assert store.сохранить_снимок_заказа(Заказ(
            "FunPay", order_id, "DEMO-SKU", 1, СостояниеЗаказа.ОПЛАЧЕН, f"test:{order_id}",
        ), ожидаемая_ревизия=None)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE audit_log SET created_at='2024-01-01T00:00:00Z'")
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/orders?platform=FunPay&order_id=FP100",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            orders = json.load(response)["заказы"]
        assert [order["заказ_id"] for order in orders] == ["FP100"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_unifies_funpay_and_playerok_ledgers_read_only(tmp_path):
    funpay_path = tmp_path / "funpay_orders.json"
    playerok_path = tmp_path / "playerok_orders.json"
    funpay_path.write_text(json.dumps({
        "orders": {"fp-order-FP123": {
            "key": "fp-order-FP123", "funpay_order_number": "FP123",
            "status": "delivery_uncertain", "quantity": 1,
            "manual_review_reason": "wrong_recipient",
            "buyer": "private-buyer", "node_id": "private-chat",
            "expected_steam_partner_id": "76561197960265851",
            "expected_recipient_verification": {
                "source": "admin_independent_attestation",
                "expected_partner_id": "123", "verified_by": 7, "verified_at": 200,
            },
            "reservation": {"asset_ids": ["private-asset"]},
        }}
    }), encoding="utf-8")
    playerok_path.write_text(json.dumps({
        "orders": {"deal-456": {
            "deal_id": "deal-456", "platform_status": "sent",
            "fulfillment_status": "sent", "item_id": "private-listing",
            "item_name": "private title", "chat_id": "private-chat",
            "sets": 5, "trade_url_received": True, "updated_at": 200,
        }}
    }), encoding="utf-8")
    trading_db = tmp_path / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(trading_db)
    assert store.сохранить_снимок_заказа(
        Заказ(
            "Playerok", "deal-456", "STEAM-SET", 5,
            СостояниеЗаказа.ОПЛАЧЕН, "idempotency:playerok:deal-456",
        ),
        ожидаемая_ревизия=None,
    )
    original_hashes = tuple(
        hashlib.sha256(path.read_bytes()).digest()
        for path in (funpay_path, playerok_path)
    )
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-dashboard-orders-token-00001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/orders?limit=10",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        summary_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/orders/summary",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(summary_request, timeout=2) as response:
            summary_payload = json.loads(response.read().decode("utf-8"))
        filtered_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/orders?limit=10&platform=Playerok&state=manual_review",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(filtered_request, timeout=2) as response:
            filtered_payload = json.loads(response.read().decode("utf-8"))
        history_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/orders/history?platform=Playerok&order_id=deal-456&limit=5",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(history_request, timeout=2) as response:
            history_payload = json.loads(response.read().decode("utf-8"))
        unauthorized_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/orders/history?platform=Playerok&order_id=deal-456&limit=5",
        )
        try:
            urllib.request.urlopen(unauthorized_request, timeout=2)
            raise AssertionError("История должна требовать токен панели")
        except urllib.error.HTTPError as error:
            assert error.code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    orders = {item["заказ_id"]: item for item in payload["заказы"]}
    body = json.dumps(payload, ensure_ascii=False)
    assert set(orders) == {"FP123", "deal-456"}
    assert orders["FP123"]["состояние"] == "delivery_uncertain"
    assert orders["FP123"]["причина"] == "Получатель Steam не совпадает с ожидаемым"
    assert orders["FP123"]["проверка_получателя"] == "mismatch_recorded"
    assert "wrong_recipient" not in body
    assert "Получатель Steam не совпадает с ожидаемым" in body
    assert orders["FP123"]["товар_id"] is None
    assert orders["deal-456"]["состояние_площадки"] == "sent"
    assert orders["deal-456"]["состояние_выдачи"] == "sent"
    assert orders["deal-456"]["источник"] == "sqlite_core+playerok_ledger"
    assert orders["deal-456"]["состояние"] == "manual_review"
    assert summary_payload == {
        "доступна": True,
        "источник": "ядро",
        "всего": 1,
        "в_работе": 1,
        "ручная_проверка": 0,
        "выдача_не_подтверждена": 0,
    }
    assert orders["deal-456"]["товар_id"] == "STEAM-SET"
    assert orders["deal-456"]["количество"] == 5
    for private_value in (
        "private-buyer", "private-chat", "private-asset", "private-listing",
        "private title", "steamcommunity.com", "76561197960265851", '"expected_partner_id"',
    ):
        assert private_value not in body
    assert [item["заказ_id"] for item in filtered_payload["заказы"]] == ["deal-456"]
    assert history_payload["доступна"] is True
    assert len(history_payload["история"]) == 1
    assert history_payload["история"][0]["действие"] == "Заказ принят торговым ядром"
    assert set(history_payload["история"][0]) == {"дата_время", "действие"}
    assert "idempotency:playerok:deal-456" not in json.dumps(history_payload)
    assert tuple(
        hashlib.sha256(path.read_bytes()).digest()
        for path in (funpay_path, playerok_path)
    ) == original_hashes


def test_local_dashboard_exposes_only_the_selected_asf_ipc_scope(tmp_path, monkeypatch):
    import dashboard_local

    path = tmp_path / "steam_accounts.json"
    path.write_text(json.dumps({"active": "main", "accounts": {
        "main": {
            "display_name": "Primary", "steam_id": "76561198000000001",
            "asf_bot": "primary",
        },
        "backup": {
            "display_name": "Backup", "steam_id": "76561198000000002",
            "asf_bot": "secondary",
        },
        "partial": {
            "display_name": "Partial", "steam_id": "76561198000000003",
            "asf_bot": "third",
        },
    }}), encoding="utf-8")
    monkeypatch.setenv(
        "ASF_IPC_PROFILE_PRIMARY_URL", "http://127.0.0.1:1242/Api/Command",
    )
    monkeypatch.setenv("ASF_IPC_PROFILE_PRIMARY_PASSWORD", "private-primary-secret")
    monkeypatch.setenv("ASF_IPC_PROFILE_THIRD_PASSWORD", "private-partial-secret")
    create_server = getattr(dashboard_local, "\u0441\u043e\u0437\u0434\u0430\u0442\u044c_\u043b\u043e\u043a\u0430\u043b\u044c\u043d\u044b\u0439_\u0441\u0435\u0440\u0432\u0435\u0440")
    server, token = create_server(
        tmp_path, **{"\u043f\u043e\u0440\u0442": 0, "\u0442\u043e\u043a\u0435\u043d": "steam-profile-ipc-scope-read-only-token"},
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/accounts",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        by_name = {item["\u0438\u043c\u044f"]: item for item in payload["\u0430\u043a\u043a\u0430\u0443\u043d\u0442\u044b"]}
        assert by_name["main"]["asf_ipc_scope"] == "per-profile"
        assert by_name["backup"]["asf_ipc_scope"] == "shared"
        assert by_name["partial"]["asf_ipc_scope"] == "not-configured"
        serialized = json.dumps(payload)
        assert "private-primary-secret" not in serialized
        assert "private-partial-secret" not in serialized
        assert "127.0.0.1" not in serialized
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dotnet_runtime_check_is_authorized_and_runs_only_on_explicit_get(tmp_path, monkeypatch):
    import dashboard_local

    calls = []

    def provider():
        calls.append("called")
        return {
            "проверено": True,
            "версии": ["8.0.12", "11.0.0"],
            "net_11_установлен": True,
            "версии_aspnet": ["11.0.0"],
            "пара_11_найдена": True,
        }

    monkeypatch.setattr(dashboard_local, "прочитать_состояние_dotnet", provider)
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="dotnet-runtime-dashboard-test-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/system/dotnet-runtime"
    try:
        with pytest.raises(urllib.error.HTTPError) as unauthorized:
            urllib.request.urlopen(url, timeout=2)
        assert unauthorized.value.code == 401
        assert calls == []

        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert payload == {
            "проверено": True,
            "версии": ["8.0.12", "11.0.0"],
            "net_11_установлен": True,
            "версии_aspnet": ["11.0.0"],
            "пара_11_найдена": True,
        }
        assert calls == ["called"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_log_diagnostics_is_authorized_and_runs_only_on_explicit_get(tmp_path, monkeypatch):
    import dashboard_local

    calls = []
    payload = {
        "состояние": "ошибка_загрузки_типов",
        "изменен": "2026-12-09T12:00:00Z",
        "версия_asf": "7.0.1.0",
        "этап": "Инициализация плагинов",
        "ошибки": ["TypeLoadException"],
        "плагины": ["ASFEnhance"],
        "сводка": "Bearer private-token-123 SteamID64 76561198000000000 произвольный текст",
    }

    def provider():
        calls.append("called")
        return payload

    monkeypatch.setattr(
        dashboard_local, "прочитать_сводку_последнего_журнала_asf", provider, raising=False,
    )
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="asf-log-dashboard-test-token-00001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/system/asf-log-diagnostics"
    try:
        status_request = urllib.request.Request(
            f"http://127.0.0.1:{server.server_port}/api/status",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(status_request, timeout=2):
            pass
        assert calls == []

        with pytest.raises(urllib.error.HTTPError) as unauthorized:
            urllib.request.urlopen(url, timeout=2)
        assert unauthorized.value.code == 401
        assert calls == []

        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            result = json.loads(response.read().decode("utf-8"))
        assert result == {
            **payload,
            "сводка": "В последнем журнале есть ошибка загрузки типов при инициализации плагинов. Это не подтверждает, что ASF работает сейчас.",
        }
        assert "private-token" not in json.dumps(result, ensure_ascii=False)
        assert "76561198000000000" not in json.dumps(result, ensure_ascii=False)
        assert calls == ["called"]

        query_request = urllib.request.Request(
            f"{url}?path=private.log",
            headers={"Authorization": f"Bearer {token}"},
        )
        with pytest.raises(urllib.error.HTTPError) as bad_query:
            urllib.request.urlopen(query_request, timeout=2)
        assert bad_query.value.code == 400
        assert calls == ["called"]

        post_request = urllib.request.Request(
            url, data=b"{}", method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        with pytest.raises(urllib.error.HTTPError) as wrong_method:
            urllib.request.urlopen(post_request, timeout=2)
        assert wrong_method.value.code == 405
        assert calls == ["called"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_log_diagnostics_without_provider_returns_503():
    from system_status import собрать_снимок
    from web_dashboard import создать_сервер

    token = "asf-log-no-provider-dashboard-token-00001"
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/system/asf-log-diagnostics",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as unavailable:
            urllib.request.urlopen(request, timeout=2)
        assert unavailable.value.code == 503
        assert unavailable.value.read() == "Проверка журнала ASF временно недоступна".encode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_latest_asf_log_summary_reads_only_newest_detected_install_and_hides_path(tmp_path, monkeypatch):
    import dashboard_local

    old_install = tmp_path / "ASF-win-x64 (1)"
    new_install = tmp_path / "ASF-win-x64 (3)"
    old_install.mkdir()
    new_install.mkdir()
    (old_install / "log.txt").write_text(
        "2026-12-17 10:00:00|ArchiSteamFarm-11111|INFO|ASF|InitCore() "
        "ArchiSteamFarm V7.0.0.11 in [old-private-path]\n"
        "RegisterBots()\n",
        encoding="utf-8",
    )
    (new_install / "log.txt").write_text(
        "2026-12-18 09:13:00|ArchiSteamFarm-22222|INFO|ASF|InitCore() "
        "ArchiSteamFarm V7.0.1.0 (.NET 11.0.0) in [new-private-path]\n"
        "2026-12-18 09:13:15|ArchiSteamFarm-22222|INFO|ASF|InitGlobalDatabaseAndServices() "
        "Initializing GlobalDatabase...\n",
        encoding="utf-8",
    )
    import os
    os.utime(old_install / "log.txt", (time.time() - 120, time.time() - 120))
    os.utime(new_install / "log.txt", (time.time(), time.time()))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(
        dashboard_local,
        "read_asf_installations",
        lambda: {
            "проверено": True,
            "установки": [
                {"каталог": str(old_install), "версия": "7.0.0.11", "состояние": "остановлен"},
                {"каталог": str(new_install), "версия": "7.0.1.0", "состояние": "остановлен"},
            ],
        },
    )

    result = dashboard_local.прочитать_сводку_последнего_журнала_asf()

    assert result["состояние"] == "инициализация_глобальной_базы"
    assert result["версия_asf"] == "7.0.1.0"
    serialized = json.dumps(result, ensure_ascii=False)
    assert str(old_install) not in serialized
    assert str(new_install) not in serialized
    assert "new-private-path" not in serialized


def test_asf_plugins_endpoint_requires_auth_and_exact_profile_query():
    from system_status import собрать_снимок
    from web_dashboard import создать_сервер

    calls = []

    def provider(profile):
        calls.append(profile)
        return [{"название": "ASFEnhance", "версия": "3.0.0.4"}]

    token = "asf-plugins-dashboard-token-00000001"
    server = создать_сервер(
        lambda: собрать_снимок([]),
        token,
        поставщик_плагинов_asf=provider,
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugins"
    try:
        unauthorized = urllib.request.Request(f"{base}?profile=primary")
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(unauthorized, timeout=2)
        assert denied.value.code == 401
        assert calls == []

        request = urllib.request.Request(
            f"{base}?profile=primary",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert payload == {
            "режим": "local_read_only",
            "только_чтение": True,
            "плагины": [{"название": "ASFEnhance", "версия": "3.0.0.4"}],
        }
        assert calls == ["primary"]

        for query in ("", "profile=", "profile=primary&profile=secondary", "profile=primary&extra=1"):
            malformed = urllib.request.Request(
                f"{base}?{query}",
                headers={"Authorization": f"Bearer {token}"},
            )
            with pytest.raises(urllib.error.HTTPError) as rejected:
                urllib.request.urlopen(malformed, timeout=2)
            assert rejected.value.code == 400
        assert calls == ["primary"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_plugins_endpoint_without_provider_returns_503_without_profile_leak():
    from system_status import собрать_снимок
    from web_dashboard import создать_сервер

    token = "asf-plugins-no-provider-token-000001"
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugins?profile=primary",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as unavailable:
            urllib.request.urlopen(request, timeout=2)
        assert unavailable.value.code == 503
        assert unavailable.value.read() == "Список плагинов ASF временно недоступен".encode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_reads_asf_plugins_only_for_selected_profile(tmp_path, monkeypatch):
    import steam_asf

    path = tmp_path / "steam_accounts.json"
    path.write_text(json.dumps({
        "active": "main",
        "accounts": {"main": {
            "display_name": "Основной",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
            "password": "synthetic-private-account-password",
        }},
    }), encoding="utf-8")
    before = hashlib.sha256(path.read_bytes()).digest()
    calls = []

    def get_plugins(bot_name):
        calls.append(bot_name)
        return [{"название": "ASFEnhance", "версия": "3.0.0.4"}]

    monkeypatch.setattr(steam_asf, "get_plugins_for_dashboard", get_plugins, raising=False)
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="asf-plugins-local-profile-token-00001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugins?profile=main",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert payload["плагины"] == [{"название": "ASFEnhance", "версия": "3.0.0.4"}]
        assert calls == ["primary-asf"]
        assert "synthetic-private-account-password" not in json.dumps(payload)
        assert hashlib.sha256(path.read_bytes()).digest() == before
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_asf_plugins_endpoint_returns_only_synthetic_records():
    from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер

    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugins?profile=demo-primary",
        headers={"Authorization": f"Bearer {_ДЕМО_ТОКЕН}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert payload["режим"] == "demo"
        assert payload["только_чтение"] is True
        assert payload["плагины"] == [
            {"название": "ДЕМО ASFEnhance", "версия": "3.0.0.4"},
            {"название": "ДЕМО ItemsMatcher", "версия": "7.0.1.0"},
            {"название": "ASFEnhance", "версия": "3.0.0.6"},
            {"название": "ASFFreeGames", "версия": "1.9.0.0"},
        ]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("unsafe_name", [
    r"C:\private\credential.json",
    "Bearer synthetic-private-token",
    "0123456789abcdef0123456789abcdef",
])
def test_asf_plugins_endpoint_hides_path_or_secret_like_names(unsafe_name):
    from system_status import собрать_снимок
    from web_dashboard import создать_сервер

    token = "asf-plugin-redaction-test-token-00001"
    server = создать_сервер(
        lambda: собрать_снимок([]),
        token,
        поставщик_плагинов_asf=lambda _profile: [
            {"название": unsafe_name, "версия": "1.0"},
        ],
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugins?profile=primary",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as rejected:
            urllib.request.urlopen(request, timeout=2)
        assert rejected.value.code == 503
        body = rejected.value.read().decode("utf-8")
        assert unsafe_name not in body
        assert "synthetic-private-token" not in body
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_plugins_endpoint_hides_token_like_version():
    from system_status import собрать_снимок
    from web_dashboard import создать_сервер

    token = "asf-plugin-redaction-test-token-00001"
    secret_version = "0123456789abcdef0123456789abcdef"
    server = создать_сервер(
        lambda: собрать_снимок([]),
        token,
        поставщик_плагинов_asf=lambda _profile: [
            {"название": "ASFEnhance", "версия": secret_version},
        ],
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}/api/steam/asf-plugins?profile=primary",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        with pytest.raises(urllib.error.HTTPError) as rejected:
            urllib.request.urlopen(request, timeout=2)
        assert rejected.value.code == 503
        assert secret_version not in rejected.value.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
