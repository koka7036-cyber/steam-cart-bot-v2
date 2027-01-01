"""Browser acceptance checks for the isolated manager dashboard."""
from __future__ import annotations

from browser_navigation import navigation_link
import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер
from plugin_manager import МенеджерМодулей
from plugin_registry import МанифестМодуля
from services.plugin_staging import plugin_manifest_message
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, ТорговоеСобытие
from web_dashboard import _HTML, создать_сервер


def test_order_actions_wrap_without_overflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            expect(page.locator("#статус-заказов")).to_contain_text("Найдено заказов:")
            actions = page.locator(".действия-заказа").first
            expect(actions.get_by_role("button")).to_have_count(4)
            buttons = actions.get_by_role("button")
            # Снимок двух прямоугольников берётся за один кадр после перерисовки.
            positions = page.wait_for_function("""() => {
              const group = document.querySelector('.действия-заказа');
              const buttons = group?.querySelectorAll('button');
              if (!buttons || buttons.length !== 4) return false;
              const a = buttons[0].getBoundingClientRect(), b = buttons[1].getBoundingClientRect();
              return a.width && a.height && b.width && b.height ? [a.y, b.y] : false;
            }""").json_value()
            assert abs(positions[0] - positions[1]) <= 1
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert actions.evaluate("el => el.scrollWidth <= el.clientWidth")
            buttons.first.click()
            expect(buttons.first).to_have_attribute("aria-expanded", "true")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_order_registry_precedes_manual_tools():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            registry = page.get_by_role("heading", name="Реестр заказов")
            tools = page.locator("#связь-резерва-funpay-steam")
            expect(registry).to_be_visible()
            expect(page.get_by_role("table", name="Список заказов")).to_be_visible()
            assert registry.bounding_box()["y"] < tools.bounding_box()["y"]
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_local_order_registry_loads_after_access_confirmation(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    store.сохранить_снимок_заказа(
        Заказ("FunPay", "FP42", "STEAM-SET", 1, СостояниеЗаказа.ОПЛАЧЕН, "synthetic-fp42"),
        ожидаемая_ревизия=None,
    )
    token = "local-order-navigation-test-token"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#состояние-снимка")).to_have_attribute("data-state", "ok")
            requests = []
            page.on("request", lambda request: requests.append(request.url)
                    if urlsplit(request.url).path == "/api/orders" else None)
            navigation_link(page, "Заказы").click()
            expect(page.locator("#строки-заказов tr").filter(has_text="FP42")).to_be_visible()
            assert len(requests) == 1
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_shop_playground_out_of_order_payment_after_cancellation():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 1250})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Тестовый магазин").click()
            select = page.locator("#действие-песочницы")
            status = page.locator("#статус-песочницы")
            for index, action in enumerate(("stock", "order", "process", "pay", "cancel", "process_latest", "process"), 1):
                select.select_option(action)
                if action in ("stock", "order"):
                    page.locator("#количество-песочницы").fill("1")
                if action == "process_latest":
                    expect(page.locator("#номер-песочницы-поле")).to_be_hidden()
                page.locator("#добавить-действие-песочницы").click()
                expect(status).to_contain_text(f"Действий в сценарии: {index}")
            expect(page.locator("#склад-песочницы")).to_contain_text("Доступно: 1")
            expect(page.locator("#склад-песочницы")).to_contain_text("использовано: 0")
            expect(page.locator("#шаги-песочницы li").last).to_contain_text("Требуется ручная проверка")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.locator("#песочница-магазина").evaluate(
                    "element => window.scrollTo(0, element.getBoundingClientRect().top + window.scrollY - 100)"
                )
                page.screenshot(path=str(target / "late-payment-overview.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_supplier_report_recalculates_without_purchase():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda req: requests.append((req.method, urlsplit(req.url).path)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.locator("#количество-отчёта-поставщиков").fill("3")
            page.get_by_role("button", name="Рассчитать рекомендации").click()
            rows = page.locator("#строки-отчёта-поставщиков")
            expect(rows.locator("tr")).to_have_count(2)
            expect(rows).to_contain_text("Рекомендация DRY RUN")
            expect(rows).to_contain_text("Недостаточно товара")
            page.locator("#количество-отчёта-поставщиков").fill("9")
            expect(page.locator("#таблица-отчёта-поставщиков")).to_be_hidden()
            page.get_by_role("button", name="Рассчитать рекомендации").click()
            expect(rows).to_contain_text("Недостаточно товара")
            expect(rows.locator("tr")).to_have_count(2)
            assert "Рекомендация DRY RUN" not in rows.inner_text()
            assert all(method == "GET" for method, _ in requests)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_queue_explorer_filters_states_without_mutation():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda req: requests.append((req.method, urlsplit(req.url).path)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Очереди").click()
            page.locator("#queue-review-state").select_option("all")
            page.locator("#queue-review-load").click()
            expect(page.locator("#queue-review-rows tr")).to_have_count(7)
            expect(page.locator("#queue-review-state-heading")).to_be_visible()
            page.locator("#queue-review-state").select_option("expired")
            page.locator("#queue-review-load").click()
            expect(page.locator("#queue-review-rows tr")).to_have_count(1)
            expect(page.locator("#queue-review-rows")).to_contain_text("Аренда истекла")
            page.locator("#queue-review-state").select_option("unknown_lease")
            page.locator("#queue-review-load").click()
            expect(page.locator("#queue-review-rows")).to_contain_text("Аренда не подтверждена")
            page.locator("#queue-review-source").select_option("playerok")
            expect(page.locator("#queue-review-table")).to_be_hidden()
            page.locator("#queue-review-state").select_option("delayed")
            page.locator("#queue-review-load").click()
            expect(page.locator("#queue-review-rows tr")).to_have_count(1)
            page.get_by_role("button", name="Открыть заказ DEMO-READY-3001").click()
            expect(page.locator("#поиск-заказов")).to_have_value("DEMO-READY-3001")
            assert all(method == "GET" for method, path in requests if path.startswith(("/api/queues/", "/api/orders")))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_review_queue_opens_exact_local_order_without_mutation():
    from urllib.parse import parse_qs

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda req: requests.append((req.method, urlsplit(req.url))))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            for source, platform, order_id in (("funpay", "FunPay", "DEMO1001"),
                                                ("playerok", "Playerok", "DEMO-READY-3001")):
                navigation_link(page, "Очереди").click()
                page.locator("#queue-review-source").select_option(source)
                page.locator("#queue-review-load").click()
                page.get_by_role("button", name="Открыть заказ " + order_id).click()
                expect(page.locator("#фильтр-площадки-заказов")).to_have_value(platform)
                expect(page.locator("#фильтр-состояния-заказов")).to_have_value("")
                expect(page.locator("#поиск-заказов")).to_have_value(order_id)
                expect(page.locator("#строки-заказов")).to_contain_text(order_id)
                order_requests = [url for method, url in requests if url.path == "/api/orders"]
                assert parse_qs(order_requests[-1].query)["order_id"] == [order_id]
                assert parse_qs(order_requests[-1].query)["platform"] == [platform]
            navigation_link(page, "Очереди").click()
            page.locator("#queue-review-source").select_option("funpay")
            page.route("**/api/queues/funpay/review", lambda route: route.fulfill(json={
                "события": [{"номер": 1, "заказ": None, "тип": "paid", "попытки": 1, "причина": None}], "до": None,
            }))
            page.locator("#queue-review-load").click()
            expect(page.locator("#queue-review-rows")).to_contain_text("Не указан")
            expect(page.locator("#queue-review-rows").get_by_role("button", name="Открыть заказ")).to_have_count(0)
            page.unroute("**/api/queues/funpay/review")
            page.route("**/api/queues/funpay/review", lambda route: route.fulfill(json={
                "события": [{"номер": 1, "заказ": "MISSING123", "тип": "paid", "попытки": 1, "причина": None}], "до": None,
            }))
            page.route("**/api/orders?**", lambda route: route.fulfill(json={"заказы": [], "лимит": 100}))
            page.locator("#queue-review-load").click()
            page.get_by_role("button", name="Открыть заказ MISSING123").click()
            expect(page.locator("#статус-заказов")).to_contain_text("не найден в локальных источниках")
            assert all(method == "GET" for method, url in requests if url.path.startswith(("/api/queues/", "/api/orders")))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_marketplace_review_queue_demo_is_read_only():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda req: requests.append((req.method, urlsplit(req.url).path)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Очереди").click()
            expect(page.locator("#queue-review-status")).to_have_text("События ещё не загружены.")
            expect(page.locator("#queue-review-table")).to_be_hidden()
            screenshot_folder = None
            queue_review_card = page.locator("section", has=page.locator("#queue-review-title")).last
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                screenshot_folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "queue-review-empty-state"
                screenshot_folder.mkdir(parents=True, exist_ok=True)
                queue_review_card.screenshot(path=str(screenshot_folder / "очередь-до-загрузки.png"))
            page.locator("#queue-review-load").click()
            expect(page.locator("#queue-review-rows")).to_contain_text("DEMO1001")
            expect(page.locator("#queue-review-rows")).to_contain_text("Исчерпаны попытки сверки")
            expect(page.locator("#queue-review-table")).to_be_visible()
            if screenshot_folder:
                queue_review_card.screenshot(path=str(screenshot_folder / "очередь-загружена.png"))
            page.locator("#queue-review-source").select_option("playerok")
            expect(page.locator("#queue-review-rows tr")).to_have_count(0)
            expect(page.locator("#queue-review-table")).to_be_hidden()
            page.locator("#queue-review-load").click()
            expect(page.locator("#queue-review-rows")).to_contain_text("Оплата")
            expect(page.locator("#queue-review-table")).to_be_visible()
            expect(page.locator("#queue-review-next")).to_be_disabled()
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            review_cells = page.locator("#queue-review-rows tr").filter(has_text="DEMO-READY-3001").locator("td")
            expect(review_cells).to_have_count(6)
            expect(review_cells.nth(4)).to_have_text("Связь события со сделкой не подтверждена")
            assert review_cells.nth(3).evaluate(
                "cell => getComputedStyle(cell, '::before').content"
            ) == '"Попытки"'
            expect(review_cells.nth(3)).to_have_text("2")
            if screenshot_folder:
                queue_review_card.screenshot(path=str(screenshot_folder / "очередь-загружена-мобильный.png"))
            page.route("**/api/queues/playerok/review", lambda route: route.fulfill(status=503, body="{}"))
            page.locator("#queue-review-load").click()
            expect(page.locator("#queue-review-status")).to_have_text("Локальная очередь недоступна.")
            expect(page.locator("#queue-review-table")).to_be_hidden()
            if screenshot_folder:
                queue_review_card.screenshot(path=str(screenshot_folder / "очередь-ошибка-503.png"))
            assert [(method, path) for method, path in requests if path.startswith("/api/queues/")] == [
                ("GET", "/api/queues/funpay/review"), ("GET", "/api/queues/playerok/review"),
                ("GET", "/api/queues/playerok/review")]
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_listing_backup_panel_demo_workflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Резервные копии").click()
            phrase = page.locator("#пароль-копий-лотов")
            phrase.fill("test-only-passphrase-32-characters-long")
            page.get_by_role("button", name="Создать копию", exact=True).click()
            expect(page.locator("#статус-копий-лотов")).to_contain_text("Копия создана")
            expect(phrase).to_have_value("")
            phrase.fill("test-only-passphrase-32-characters-long")
            page.get_by_role("button", name="Проверить копию", exact=True).click()
            expect(page.locator("#статус-копий-лотов")).to_contain_text("Целостность")
            phrase.fill("test-only-passphrase-32-characters-long")
            page.get_by_role("button", name="Проверить восстановление", exact=True).click()
            expect(page.locator("#статус-копий-лотов")).to_contain_text("в памяти")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_supplier_batch_staging_demo_workflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.get_by_role("button", name="Загрузить настройки и подготовленные товары").click()
            expect(page.locator("#источник-импорта option")).to_have_count(2)
            page.get_by_role("button", name="Прочитать каталог поставщика").click()
            expect(page.locator("#товар-импорта option")).to_have_count(2)
            expect(page.locator("#товар-импорта option")).to_contain_text(["₽", "₽"])
            assert all("RUB" not in text for text in page.locator("#товар-импорта option").all_text_contents())
            page.get_by_text("Пакетная подготовка товаров", exact=True).click()
            page.locator("#товары-пакета-импорта").select_option(["demo-subscription", "demo-key"])
            rows = page.locator(".строка-пакета-импорта")
            expect(rows).to_have_count(2)
            for index in range(2):
                row = rows.nth(index)
                for field, value in (("product_id", f"local-{index}"), ("category", "Товары"),
                                     ("sale_price", "150"), ("delivery_method", "Вручную"), ("risk_level", "Низкий")):
                    row.locator(f'[data-field="{field}"]').fill(value)
            page.get_by_role("button", name="Проверить пакет").click()
            expect(page.locator("#предпросмотр-пакета-импорта")).to_contain_text("local-1")
            expect(page.locator("#предпросмотр-пакета-импорта")).to_contain_text("₽")
            expect(page.locator("#предпросмотр-пакета-импорта")).not_to_contain_text("RUB")
            rows.first.locator('[data-field="sale_price"]').fill("160")
            expect(page.get_by_role("button", name="Сохранить пакет")).to_be_disabled()
            page.get_by_role("button", name="Проверить пакет").click()
            page.get_by_role("button", name="Сохранить пакет").click()
            expect(page.locator("#статус-пакета-импорта")).to_contain_text("Пакет сохранён")
            expect(page.locator("#подготовленные-товары li")).to_have_count(2)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_supplier_staging_demo_workflow(tmp_path):
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            staging_payloads = []
            page.on(
                "request",
                lambda request: staging_payloads.append(json.loads(request.post_data))
                if request.url.endswith("/api/suppliers/staging")
                and request.method == "POST" and request.post_data else None,
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            expect(page.locator("#статус-импорта")).to_be_visible()
            expect(page.locator("#статус-импорта")).to_have_text(
                "Подготовка ещё не загружена. Сначала загрузите настройки поставщиков."
            )
            expect(page.locator("#область-подготовки-поставщика")).to_be_hidden()
            page.get_by_role("button", name="Загрузить настройки и подготовленные товары").click()
            expect(page.locator("#источник-импорта option")).to_have_count(2)
            expect(page.locator("#область-подготовки-поставщика")).to_be_visible()
            expect(page.locator("#область-каталога-поставщика")).to_be_hidden()
            currency = page.locator("#валюта-баланса-поставщика")
            expect(currency.locator("option")).to_have_text(
                ["Российский рубль (₽)", "Доллар США ($)"]
            )
            assert currency.locator("option").evaluate_all(
                "options => options.map(option => option.value)"
            ) == ["RUB", "USD"]
            assert page.evaluate("formatPricingCurrencyLabel('RUB')") == "Российский рубль (₽)"
            assert page.evaluate("formatPricingCurrencyLabel('USD')") == "Доллар США ($)"
            assert page.evaluate("formatPricingCurrencyLabel('XYZ')") == "XYZ"
            import_form = page.locator("#форма-импорта-поставщика")
            screenshot_dir = (
                Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
                / "supplier-currency-display-20261220"
            )
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.evaluate("document.activeElement?.blur(); window.scrollTo(0, 0)")
            page.screenshot(
                path=str(screenshot_dir / "suppliers-settings-loaded-1920.png"), full_page=True
            )
            page.set_viewport_size({"width": 2560, "height": 1440})
            expect(page.locator("#статус-импорта")).to_have_text(
                "Выберите поставщика и прочитайте каталог."
            )
            page.get_by_role("button", name="Проверить баланс и лимит").click()
            expect(page.locator("#баланс-поставщика")).to_contain_text("Лимит запросов в минуту · 60")
            expect(page.locator("#баланс-поставщика")).to_contain_text("₽")
            expect(page.locator("#баланс-поставщика")).not_to_contain_text("RUB")
            page.get_by_text("История поставщика", exact=True).click()
            page.get_by_role("button", name="Загрузить историю").click()
            expect(page.locator("#записи-истории-поставщика")).to_contain_text("DEMO-ORDER-1")
            expect(page.locator("#записи-истории-поставщика")).to_contain_text("₽")
            expect(page.locator("#записи-истории-поставщика")).not_to_contain_text("RUB")
            page.locator("#вид-истории-поставщика").select_option("transactions")
            page.get_by_role("button", name="Загрузить историю").click()
            expect(page.locator("#записи-истории-поставщика")).to_contain_text("Покупка")
            expect(page.locator("#записи-истории-поставщика")).to_contain_text("₽")
            expect(page.locator("#записи-истории-поставщика")).not_to_contain_text("RUB")
            page.get_by_role("button", name="Прочитать каталог поставщика").click()
            expect(page.locator("#товар-импорта option")).to_have_count(2)
            expect(page.locator("#товар-импорта option")).to_contain_text(["₽", "₽"])
            assert all("RUB" not in text for text in page.locator("#товар-импорта option").all_text_contents())
            expect(page.locator("#отображаемая-валюта-импорта")).to_have_value("Российский рубль (₽)")
            expect(page.locator("#валюта-импорта")).to_have_value("RUB")
            expect(page.locator("#область-каталога-поставщика")).to_be_visible()
            page.set_viewport_size({"width": 1920, "height": 1080})
            assert import_form.bounding_box()["width"] <= 920
            page.evaluate("document.activeElement?.blur(); window.scrollTo(0, 0)")
            page.screenshot(
                path=str(screenshot_dir / "suppliers-catalog-loaded-1920.png"), full_page=True
            )
            page.set_viewport_size({"width": 2560, "height": 1440})
            assert import_form.bounding_box()["width"] <= 920
            page.evaluate("document.activeElement?.blur(); window.scrollTo(0, 0)")
            page.screenshot(
                path=str(screenshot_dir / "suppliers-catalog-loaded-2560.png"), full_page=True
            )
            page.get_by_text("Сведения о выбранном товаре поставщика", exact=True).click()
            expect(page.locator("#категория-источника-импорта")).to_contain_text("Подписки")
            expect(page.locator("#описание-источника-импорта")).to_contain_text("цифровая подписка")
            page.locator("#id-импорта").fill("local-1")
            page.locator("#категория-импорта").fill("Подписки")
            page.locator("#цена-импорта").fill("100")
            page.locator("#выдача-импорта").fill("manual")
            page.locator("#риск-импорта").fill("low")
            page.get_by_role("button", name="Проверить сопоставление").click()
            preview_payload = next(payload for payload in reversed(staging_payloads)
                                   if payload.get("action") == "preview")
            assert preview_payload["mapping"]["currency"] == "RUB"
            expect(page.locator("#предпросмотр-импорта")).to_contain_text("Локальный остаток · 0")
            expect(page.locator("#предпросмотр-импорта")).to_contain_text("₽")
            expect(page.locator("#предпросмотр-импорта")).not_to_contain_text("RUB")
            page.get_by_role("button", name="Сохранить в подготовленный каталог").click()
            expect(page.locator("#подготовленные-товары")).to_contain_text("local-1")
            page.get_by_text("Пакетная подготовка черновиков лотов", exact=True).click()
            batch = page.locator("#пакет-черновиков-поставщика")
            batch.get_by_label("Товары (до 50)").select_option("local-1")
            batch.get_by_role("button", name="Проверить черновики").click()
            expect(batch.get_by_role("status")).to_contain_text("FunPay")
            expect(batch.get_by_role("status")).to_contain_text("Playerok")
            batch.get_by_role("button", name="Сохранить пакет черновиков").click()
            expect(batch.get_by_role("status")).to_contain_text("Пакет сохранён")
            batch.get_by_label("Единиц в лоте").fill("2")
            expect(batch.get_by_role("button", name="Сохранить пакет черновиков")).to_be_disabled()
            page.get_by_text("Предпросмотр лотов поставщика", exact=True).click()
            funpay_price = page.get_by_label("Цена черновика FunPay", exact=False)
            assert "₽" in funpay_price.evaluate("field => field.closest('label').textContent")
            assert "RUB" not in funpay_price.evaluate("field => field.closest('label').textContent")
            funpay_price.fill("110")
            page.get_by_label("Цена черновика Playerok", exact=False).fill("125")
            page.get_by_role("button", name="Проверить тексты лотов").click()
            expect(page.locator("#подготовленные-товары pre[role=status]")).to_contain_text("FunPay")
            expect(page.locator("#подготовленные-товары pre[role=status]")).to_contain_text("Playerok")
            expect(page.locator("#подготовленные-товары pre[role=status]")).to_contain_text("склад не подтверждён")
            expect(page.locator("#подготовленные-товары pre[role=status]")).to_contain_text("110,00 ₽")
            expect(page.locator("#подготовленные-товары pre[role=status]")).to_contain_text("125,00 ₽")
            page.get_by_role("button", name="Сохранить предварительные лоты").click()
            expect(page.locator("#подготовленные-товары pre[role=status]")).to_contain_text("сохранены")
            page.get_by_role("button", name="История предварительных лотов").click()
            expect(page.locator("#подготовленные-товары")).to_contain_text("№1")
            expect(page.locator("#подготовленные-товары")).to_contain_text("110,00 ₽")
            expect(page.locator("#подготовленные-товары")).to_contain_text("125,00 ₽")
            page.get_by_text("Сведения поставщика при импорте", exact=True).click()
            expect(page.locator(".история-подготовленного").first).to_contain_text("цифровая подписка")
            page.get_by_role("button", name="Создать снимок каталога").click()
            expect(page.locator("#статус-импорта")).to_contain_text("Демо, снимок в памяти")
            page.get_by_text("Изменить подготовленный товар", exact=True).click()
            page.locator('.форма-правки-товара [data-field="sale_price"]').fill("125")
            page.evaluate("""() => {
              const original = window.fetch;
              window.fetch = async (...args) => {
                const response = await original(...args);
                if (args[0] === '/api/suppliers/staging' && JSON.parse(args[1].body).action === 'change') {
                  window.fetch = original;
                  document.documentElement.dataset.changeWaiting = 'true';
                  await new Promise(resolve => { window.releaseChange = resolve; });
                }
                return response;
              };
            }""")
            page.get_by_role("button", name="Сохранить изменения").click()
            expect(page.locator("html")).to_have_attribute("data-change-waiting", "true")
            expect(page.get_by_role("button", name="В архив", exact=True)).to_be_disabled()
            page.evaluate("window.releaseChange()")
            expect(page.locator("#подготовленные-товары > li > strong")).to_contain_text("125,00 ₽")
            expect(page.locator("#подготовленные-товары > li > strong")).not_to_contain_text("RUB")
            page.get_by_role("button", name="В архив", exact=True).click()
            expect(page.locator("#подготовленные-товары")).to_contain_text("Архив")
            page.get_by_role("button", name="История", exact=True).click()
            expect(page.locator(".история-подготовленного").last).to_contain_text("Изменён")
            expect(page.locator(".история-подготовленного").last).to_contain_text("₽")
            expect(page.locator(".история-подготовленного").last).not_to_contain_text("RUB")
            page.get_by_role("button", name="Восстановить", exact=True).click()
            expect(page.get_by_role("button", name="В архив", exact=True)).to_be_visible()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_demo_asf_command_center_preview_execute_and_history():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            expect(page.locator("#сообщение")).to_have_attribute("data-state", "success")
            message_style = page.locator("#сообщение").evaluate("""element => {
              const style = getComputedStyle(element);
              return {borderLeftWidth: style.borderLeftWidth,
                      backgroundColor: style.backgroundColor};
            }""")
            assert message_style["borderLeftWidth"] == "0px"
            assert message_style["backgroundColor"] == "rgba(0, 0, 0, 0)"
            navigation_link(page, "Команды ASF", exact=False).click()
            page.get_by_role("button", name="Загрузить команды и профили").click()
            expect(page.locator("#команды-asf-команда option")).to_have_count(8)
            page.locator("#команды-asf-поиск").fill("фарм")
            expect(page.locator("#команды-asf-команда option")).to_have_count(2)
            page.locator("#команды-asf-поиск").fill("")
            page.locator("#команды-asf-команда").select_option("status")
            page.locator("#команды-asf-профиль").select_option("profile:demo-primary")
            page.locator("#фарм-asf-действие").select_option("pause_timed")
            page.locator("#фарм-asf-секунды").fill("120")
            page.get_by_role("button", name="Проверить план фарма").click()
            expect(page.locator("#фарм-asf-план")).to_contain_text("120 сек.")
            expect(page.locator("#фарм-asf-план")).to_contain_text("Исполнение отключено")
            page.locator("#фарм-asf-действие").select_option("resume")
            expect(page.locator("#фарм-asf-план")).not_to_contain_text("120 сек.")
            page.get_by_role("button", name="Предпросмотр").click()
            expect(page.locator("#команды-asf-план")).to_contain_text("demo-primary")
            page.get_by_role("button", name="Выполнить проверку").click()
            expect(page.locator("#команды-asf-результат")).to_contain_text("успех")
            expect(page.locator("#команды-asf-история")).to_contain_text("demo-primary")
            page.locator("#команды-asf-команда").select_option("farming_queue")
            page.get_by_role("button", name="Предпросмотр").click()
            page.get_by_role("button", name="Выполнить проверку").click()
            expect(page.locator("#команды-asf-результат")).to_contain_text("AppID: 10, 20, 30")
            page.locator("#команды-asf-команда").select_option("freepackages")
            page.get_by_role("button", name="Предпросмотр").click()
            page.get_by_role("button", name="Выполнить проверку").click()
            expect(page.locator("#команды-asf-результат")).to_contain_text(
                "Версия FreePackages: 1.7.2.4."
            )
            page.locator("#команды-asf-команда").select_option("freepackages_queue")
            page.get_by_role("button", name="Предпросмотр").click()
            page.get_by_role("button", name="Выполнить проверку").click()
            expect(page.locator("#команды-asf-результат")).to_contain_text(
                "Пакетов FreePackages в очереди: 2; активаций использовано 1 из 25."
            )
            assert "Активируйте" not in page.locator("#команды-asf-результат").inner_text()
            page.locator("#форма-доступа > summary").click()
            page.locator("#токен").fill("")
            page.locator("#обновить-снимок").click()
            expect(page.locator("#сообщение")).to_have_attribute("data-state", "warning")
            warning_style = page.locator("#сообщение").evaluate(
                "element => getComputedStyle(element).borderLeftWidth"
            )
            assert warning_style == "3px"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_refund_review_requires_explicit_confirmation_in_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            posts = []
            page.on("request", lambda req: posts.append(urlsplit(req.url).path) if req.method == "POST" else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            for source in ("funpay", "playerok"):
                navigation_link(page, "Очереди").click()
                page.locator("#queue-review-source").select_option(source)
                page.locator("#queue-review-load").click()
                retry = page.get_by_role("button", name="Повторить сверку возврата")
                expect(retry).to_be_visible()
                assert page.locator("#queue-review-table").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                before = len(posts)
                retry.click()
                if source == "playerok" and os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                    folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                    folder.mkdir(parents=True, exist_ok=True)
                    page.locator("section[aria-labelledby='queue-review-title']").screenshot(
                        path=str(folder / "refund-review-confirmation.png"), animations="disabled")
                page.get_by_role("button", name="Отмена", exact=True).click()
                assert len(posts) == before
                retry.click()
                page.get_by_role("button", name="Подтвердить повтор").click()
                expect(page.locator("#queue-review-status")).to_have_text("Возврат поставлен на повторную сверку.")
                expect(retry).to_have_count(0)
            assert posts == ["/api/queues/funpay/retry-refund", "/api/queues/playerok/retry-refund"]
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_steam_account_selection_hands_exact_profiles_to_asf_preview(tmp_path):
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    preview_requests = []
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path)) / "steam-profile-multiselect"
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("request", lambda request: preview_requests.append(request.post_data_json)
                    if urlsplit(request.url).path == "/api/steam/asf-command-preview" else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Профили Steam").click()
            page.get_by_role("button", name="Загрузить профили").click()
            checks = page.locator("#строки-профилей-steam input[type=checkbox]")
            expect(checks).to_have_count(2)
            checks.nth(0).check()
            checks.nth(1).check()
            expect(page.locator("#статус-выбора-профилей-steam")).to_have_text(
                "Выбрано профилей: 2; максимум — 16.")
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=str(screenshot_dir / "selected-profiles.png"), full_page=True)
            page.get_by_role("button", name="Команды для выбранных").click()
            expect(page.locator('[data-page="раздел-steam-команды-asf"]')).to_be_visible()
            page.get_by_role("button", name="Загрузить команды и профили").click()
            page.locator("#команды-asf-команда").select_option("status")
            expect(page.locator("#команды-asf-профиль")).to_have_value("selected")
            page.get_by_role("button", name="Предпросмотр").click()
            expect(page.locator("#команды-asf-план")).to_contain_text("demo-primary")
            expect(page.locator("#команды-asf-план")).to_contain_text("demo-secondary")
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=str(screenshot_dir / "command-preview.png"), full_page=True)
            assert preview_requests == [{"command": "status", "profiles": [
                "demo-primary", "demo-secondary"]}]
            navigation_link(page, "Профили Steam").click()
            page.get_by_role("button", name="Снять выбор").click()
            navigation_link(page, "Команды ASF", exact=False).click()
            expect(page.locator("#команды-asf-профиль option[value=selected]")).to_have_count(0)
            expect(page.get_by_role("button", name="Выполнить проверку")).to_be_disabled()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_steam_account_selection_limits_and_resets_on_reload():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})

            def many_accounts(route):
                response = route.fetch()
                payload = response.json()
                template = payload["аккаунты"][0]
                payload["аккаунты"] = [
                    {**template, "имя": f"profile-{index}",
                     "отображаемое_имя": f"Профиль {index}"}
                    for index in range(17)
                ]
                route.fulfill(response=response, json=payload)

            page.route("**/api/steam/accounts", many_accounts)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Профили Steam").click()
            page.get_by_role("button", name="Загрузить профили").click()
            checks = page.locator("#строки-профилей-steam input[type=checkbox]")
            expect(checks).to_have_count(17)
            for index in range(16):
                checks.nth(index).check()
            checks.nth(16).click()
            expect(checks.nth(16)).not_to_be_checked()
            expect(page.locator("#статус-выбора-профилей-steam")).to_contain_text(
                "не более 16 профилей")
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#статус-выбора-профилей-steam")).to_have_text(
                "Выбрано профилей: 0; максимум — 16.")
            expect(page.get_by_role("button", name="Команды для выбранных")).to_be_disabled()
            expect(page.locator("#строки-профилей-steam input[type=checkbox]:checked")).to_have_count(0)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


@pytest.mark.parametrize("old_status", [200, 503])
def test_orders_keep_latest_filter_result(old_status):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Заказы").click()
            page.locator("#строки-заказов tr").first.wait_for()
            page.route("**/api/orders?*platform=FunPay*", lambda route: pending.append(route))
            button = page.get_by_role("button", name="Загрузить заказы")
            platform = page.locator("#фильтр-площадки-заказов")
            platform.fill("FunPay")
            with page.expect_request(lambda request: "platform=FunPay" in request.url):
                button.click()
            platform.fill("Несуществующая")
            button.click()
            status = page.locator("#статус-заказов")
            expect(status).to_have_text("Заказы по заданным фильтрам не найдены.")
            route = pending.pop()
            with page.expect_response(lambda response: "platform=FunPay" in response.url):
                if old_status == 200:
                    route.fulfill(response=route.fetch())
                else:
                    route.fulfill(status=503, json={})
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(status).to_have_text("Заказы по заданным фильтрам не найдены.")
            expect(page.locator("#строки-заказов tr")).to_have_count(0)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_explains_funpay_quantity_conflict(tmp_path):
    store = SQLiteТорговоеХранилище(tmp_path / "trading_core.sqlite3")
    store.сохранить_снимок_заказа(
        Заказ("FunPay", "FP42", "STEAM-SET", 1, СостояниеЗаказа.ОПЛАЧЕН, "synthetic-fp42"),
        ожидаемая_ревизия=None,
    )
    (tmp_path / "funpay_orders.json").write_text(json.dumps({"orders": {
        "fp-order-FP42": {"funpay_order_number": "FP42", "status": "awaiting_input", "quantity": 2},
    }}), encoding="utf-8")
    token = "local-dashboard-quantity-conflict-test-token"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            navigation_link(page, "Заказы").click()
            page.locator("#фильтр-состояния-заказов").select_option("manual_review")
            page.get_by_role("button", name="Загрузить заказы").click()
            row = page.locator("#строки-заказов tr").filter(has_text="FP42")
            expect(row).to_contain_text("Ручная проверка")
            expect(row).to_contain_text("Количество в торговом ядре и журнале FunPay расходится")
            expect(row.locator(".ячейка-товара small")).to_have_text("Количество не подтверждено")
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "funpay-quantity-conflict.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_dashboard_renders_and_adapts_to_mobile(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    browser_errors: list[str] = []

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1440, "height": 1000},
                timezone_id="Asia/Krasnoyarsk",
            )
            page = context.new_page()
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            expect(page.locator("#обзор-статус-автовыдачи")).to_have_text("Выключена")
            expect(page.locator("#обзор-статус-автовыдачи")).to_have_attribute("data-state", "off")
            expect(page.locator("#обзор-статус-публикации")).to_have_text("Выключено")
            expect(page.locator("#обзор-статус-публикации")).to_have_attribute("data-state", "off")
            expect(page.locator("#режим-режима")).to_have_text("Демо режим")
            navigation_link(page, "Склад").click()
            page.get_by_role("button", name="Загрузить историю").click()
            expect(page.locator("#статус-истории-склада")).to_have_text("Показано операций: 1.")
            expect(page.locator("#строки-истории-склада tr").first).to_contain_text(
                "Поступление на склад"
            )
            expect(page.locator(".таблица-истории-склада thead th").first).to_have_text("Время (UTC)")
            expect(page.locator("#строки-истории-склада tr:first-child td:first-child")).to_have_text(
                "06.12.2026, 00:00:00"
            )
            expect(navigation_link(page, "Журналы")).to_be_visible()
            expect(navigation_link(page, "Система")).to_be_visible()
            expect(navigation_link(page, "Аналитика")).to_be_visible()
            expect(navigation_link(page, "Настройки")).to_be_visible()
            navigation_link(page, "Система").click()
            expect(page.locator("#статус-последней-копии")).to_contain_text(
                "Последняя найденная резервная копия: неизвестно. Демо: последний архив не проверялся."
            )
            expect(page.locator("#статус-восстановления-обновлений")).to_contain_text(
                "Восстановление обновления: неизвестно. Демо: маркер восстановления не проверялся."
            )
            page.screenshot(path=str(screenshot_dir / "dashboard-system-health.png"), full_page=True)
            navigation_link(page, "Настройки").click()
            expect(page.locator("#настройки-режима")).to_contain_text("Демонстрационный режим")
            expect(page.locator("#настройки-режима")).to_contain_text("Синтетические данные")
            expect(page.locator("#настройки-режима")).to_contain_text("Автовыдача: Выключена")
            expect(page.locator("#настройки-режима")).to_contain_text(
                "Изменение реальных цен и лотов: Выключено"
            )
            expect(page.locator("#статус-журналов")).to_have_text(
                "Журналы загружены. Данные не изменялись."
            )
            expect(page.locator("#список-журналов pre")).to_contain_text(
                "внешние подключения и торговые операции отключены"
            )

            for platform in ("FunPay", "Playerok", "Steam"):
                expect(navigation_link(page, platform)).to_be_visible(
                    timeout=2000
                )
            expect(page.locator("#состояние-funpay")).to_have_text("ок")
            expect(page.locator("#сводка-funpay")).to_have_text("1")
            expect(page.locator("#состояние-playerok")).to_have_text("ок")
            expect(page.locator("#счётчик-playerok-готово")).to_have_text("1")
            expect(page.locator("#состояние-steam")).to_have_text("неизвестно")
            expect(page.locator("#сводка-steam")).to_have_text(
                "Доступные Steam-сеты: 12."
            )

            steam_overview = page.locator('[data-page="раздел-steam"]')
            navigation_link(page, "Steam").click()
            expect(steam_overview.get_by_role("heading", name="Обзор Steam и ASF")).to_be_visible()
            expect(steam_overview.locator("#состояние-steam")).to_have_text("неизвестно")
            expect(steam_overview.locator("#сводка-steam")).to_have_text(
                "Доступные Steam-сеты: 12."
            )
            expect(steam_overview.locator(".подсказка-режима")).to_contain_text(
                "последний локальный снимок"
            )
            shortcuts = {
                "Открыть профили Steam": "раздел-steam-аккаунты",
                "Открыть инвентарь Steam": "раздел-steam-инвентарь",
                "Открыть систему ASF": "раздел-steam-asf-система",
                "Открыть фарм ASF": "раздел-steam-фарм",
                "Открыть плагины ASF": "раздел-steam-плагины-asf",
                "Открыть команды ASF": "раздел-steam-команды-asf",
            }
            for label, target in shortcuts.items():
                shortcut = steam_overview.get_by_role("link", name=label, exact=True)
                expect(shortcut).to_be_visible()
                shortcut.click()
                expect(page.locator(f'[data-page="{target}"]')).to_be_visible()
                navigation_link(page, "Steam").click()
                expect(steam_overview).to_be_visible()
            for label, viewport in (
                ("1920", {"width": 1920, "height": 1080}),
                ("2560", {"width": 2560, "height": 1440}),
                ("effective-1707", {"width": 1707, "height": 960}),
                ("mobile-390", {"width": 390, "height": 844}),
            ):
                page.set_viewport_size(viewport)
                expect(steam_overview).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                    f"Обзор Steam выходит за ширину окна {viewport['width']}px"
                )
                columns = page.locator(".steam-обзор-метрики").evaluate(
                    "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
                )
                assert columns == (1 if viewport["width"] <= 760 else 2), (
                    f"Неожиданное число колонок обзора Steam при {viewport['width']}px: {columns}"
                )
                page.screenshot(
                    path=str(screenshot_dir / f"steam-overview-{label}.png"),
                    full_page=True,
                )
            page.set_viewport_size({"width": 1440, "height": 1000})

            navigation_link(page, "Заказы").click()
            expect(page.locator(".подсказка-таблиц")).to_be_hidden()
            sources = page.locator("#подробности-источников-заказов")
            expect(sources).to_be_visible()
            expect(sources).not_to_have_attribute("open", "")
            summary = page.locator("#сводка-источников-заказов")
            expect(summary).to_have_text(
                "Только чтение: список показывает доступные сведения о заказах и не изменяет их состояние."
            )
            expect(summary).not_to_contain_text("SQLite")
            expect(summary).not_to_contain_text("журнал")
            sources.locator("summary").click()
            expect(sources).to_contain_text("точные ID SQLite")
            expect(sources).to_contain_text("локальных журналов FunPay/Playerok")
            expect(sources).to_contain_text(
                "Покупатель, чат, резерв и ссылка на сделку в этой сводной таблице не отображаются"
            )
            sources.locator("summary").click()
            page.locator("#строки-заказов tr").first.wait_for()
            expect(page.locator("#строки-заказов tr").first).to_contain_text("Локальный реестр")
            expect(page.locator("#строки-заказов tr").first).not_to_contain_text("ядро")
            expect(page.locator("[data-page='раздел-заказы'] table thead")).to_contain_text(
                "Состояние"
            )
            expect(page.locator("[data-page='раздел-заказы'] table thead")).to_contain_text(
                "Проверка"
            )
            expect(page.locator("#строки-заказов tr").first.locator("td").nth(3)).to_contain_text(
                "Получатель Steam не подтверждён"
            )
            for label, viewport in (
                ("1920", {"width": 1920, "height": 1080}),
                ("2560", {"width": 2560, "height": 1440}),
                ("effective-1707", {"width": 1707, "height": 960}),
                ("mobile-390", {"width": 390, "height": 844}),
            ):
                page.set_viewport_size(viewport)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                    f"Страница заказов выходит за ширину окна {viewport['width']}px"
                )
                page.screenshot(
                    path=str(screenshot_dir / f"orders-copy-{label}.png"),
                    full_page=True,
                )
            page.set_viewport_size({"width": 1440, "height": 1000})
            page.locator("#поиск-заказов").fill("Получатель Steam")
            expect(page.locator("#строки-заказов tr")).to_have_count(1)
            page.locator("#поиск-заказов").fill("")
            page.get_by_role("button", name="История заказа DEMO1001").click()
            expect(page.locator(".строка-истории-заказа")).to_contain_text(
                "Результат выдачи не подтверждён"
            )
            page.get_by_role("button", name="История заказа DEMO1001").click()
            expect(page.locator(".строка-истории-заказа")).to_have_count(0)
            # Очистка токена сбрасывает каталог. Для снимка достаточно закрытой формы.
            expect(page.locator("#токен")).to_be_hidden()
            page.evaluate("document.activeElement?.blur()")
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=str(screenshot_dir / "dashboard-orders.png"))
            orders_scroller = page.locator("[data-page='раздел-заказы'] .таблица-прокрутка")
            orders_scroller.evaluate("element => { element.scrollLeft = element.scrollWidth; }")
            expect(page.locator("#строки-заказов tr").first.locator("td").nth(3)).to_contain_text(
                "Получатель Steam не подтверждён"
            )
            orders_scroller.screenshot(path=str(screenshot_dir / "dashboard-orders-reasons.png"))
            orders_scroller.evaluate("element => { element.scrollLeft = 0; document.activeElement?.blur(); }")
            navigation_link(page, "Каталог").click()
            page.locator("#строки-каталога tr").first.wait_for()
            navigation_link(page, "Склад").click()
            page.locator("#строки-остатков-склада tr").first.wait_for()
            navigation_link(page, "Финансы").click()
            page.locator("#строки-финансов tr").first.wait_for()
            page.locator("#финансовая-диаграмма svg").wait_for(timeout=2000)
            assert page.locator("#финансовая-диаграмма svg").get_attribute("aria-label") == (
                "Прибыль по площадкам"
            )
            chart_total = page.locator("#финансовая-диаграмма svg text").all_text_contents()[-1]
            assert "25" in chart_total
            assert "₽" in chart_total
            navigation_link(page, "Поставщики").click()
            page.get_by_text("ДЕМО: поставщик А", exact=False).wait_for()

            desktop = page.evaluate("""() => ({
              overflow: document.documentElement.scrollWidth > window.innerWidth,
              navigationPosition: getComputedStyle(document.querySelector('nav')).position,
              financeRows: document.querySelectorAll('#строки-финансов tr').length,
              orderRows: document.querySelectorAll('#строки-заказов tr').length,
            })""")
            assert desktop["overflow"] is False
            assert desktop["navigationPosition"] == "sticky"
            assert desktop["financeRows"] >= 5
            assert desktop["orderRows"] == 3
            navigation_link(page, "Главная").click()
            expect(page.locator(".подсказка-таблиц")).to_be_hidden()
            assert page.locator("#обзор-заказы .таблица-прокрутка").evaluate(
                "element => element.scrollWidth <= element.clientWidth + 1"
            )
            # Очистка токена сбрасывает каталог. Для снимка достаточно закрытой формы.
            expect(page.locator("#токен")).to_be_hidden()
            page.evaluate("document.activeElement?.blur()")
            page.evaluate("window.scrollTo(0, 0)")
            expect(page.get_by_role("link", name="Главная", exact=True)).to_have_attribute(
                "aria-current", "page"
            )
            page.screenshot(path=str(screenshot_dir / "dashboard-desktop.png"), full_page=True)

            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("window.scrollTo(0, 0)")
            expect(page.get_by_role("link", name="Главная", exact=True)).to_be_visible()
            mobile = page.evaluate("""() => ({
              overflow: document.documentElement.scrollWidth > window.innerWidth,
              navigationDisplay: getComputedStyle(document.querySelector('nav')).display,
              navigationOverflow: getComputedStyle(document.querySelector('nav')).overflowX,
            })""")
            assert mobile["overflow"] is False
            assert mobile["navigationDisplay"] == "flex"
            assert mobile["navigationOverflow"] == "visible"
            navigation = page.locator('nav[aria-label="Основная навигация"]')
            scroll_cue = navigation.locator(".подсказка-прокрутки-навигации")
            expect(scroll_cue).to_be_hidden()
            group_selector = page.get_by_label("Группа разделов")
            expect(group_selector).to_be_visible()
            expect(group_selector).to_have_value("основное")
            expect(page.get_by_role("link", name="Сообщения покупателей", exact=True)).to_be_visible()
            group_selector.select_option("настройки")
            expect(group_selector).to_have_value("настройки")
            expect(page.get_by_role("link", name="Журналы", exact=True)).to_be_visible()
            expect(page.get_by_role("link", name="Главная", exact=True)).to_be_hidden()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(path=str(screenshot_dir / "dashboard-mobile-viewport.png"))
            expect(page.locator(".подсказка-таблиц")).to_be_visible()
            page.screenshot(path=str(screenshot_dir / "dashboard-mobile.png"), full_page=True)
            assert browser_errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_displays_manifest_from_explicit_data_directory(tmp_path):
    (tmp_path / "plugin_manager.py").touch()
    manifests_path = tmp_path / "plugins.json"
    manifests_path.write_text(json.dumps([{
        "название": "Локальный пример модуля",
        "версия": "1.0.0",
        "автор_источник": "synthetic-local-source",
        "контрольная_сумма": "0" * 64,
        "права": ["catalog.read"],
        "зависимости": [],
        "совместимая_версия_проекта": ">=3.0",
        "лицензия": "MIT",
    }]), encoding="utf-8")
    original_digest = hashlib.sha256(manifests_path.read_bytes()).digest()
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-plugin-catalog-browser-token-0001", каталог_проекта=tmp_path,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    browser_errors: list[str] = []

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            expect(page.locator("#режим-режима")).to_have_text("Локально · только чтение")
            expect(page.locator(".подсказка-таблиц")).to_be_hidden()
            page.locator("#форма-доступа > summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#сообщение")).to_have_text("Снимок состояния обновлён.")
            navigation_link(page, "Модули").click()

            modules_page = page.locator("[data-page='раздел-модули']")
            expect(modules_page.locator("#импорт-подписанного-модуля")).to_be_visible()
            expect(page.locator(".подсказка-таблиц")).to_be_hidden()
            expect(modules_page.locator("#статус-модулей")).to_have_text(
                "Только просмотр манифестов; код не запускается."
            )
            local_module = modules_page.locator("#модули > .карточка-манифеста").first
            expect(local_module.get_by_role("heading", name="Локальный пример модуля")).to_be_visible()
            expect(local_module.get_by_text("Версия 1.0.0", exact=True)).to_be_visible()
            expect(local_module.locator(".карточка-манифеста-статус")).to_have_text(
                "Только манифест"
            )
            expect(local_module.locator("dd")).to_have_text(
                ["Требует проверки", "Catalog.read", "Нет"]
            )
            expect(modules_page.locator("#статус-установленных-модулей")).to_have_text(
                "Пока нет подключённых модулей."
            )
            assert "synthetic-local-source" not in page.locator("#модули").inner_text()
            package = b"synthetic package uploaded through local dashboard"
            manifest = МанифестМодуля(
                "browser-upload", "1.0.0", "synthetic-local-test", hashlib.sha256(package).hexdigest(),
                лицензия="MIT", совместимая_версия_проекта="3.0.0",
            )
            private_key = Ed25519PrivateKey.generate()
            public_key = private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            modules_page.locator("#список-доверенных-издателей > summary").click()
            modules_page.locator("#название-доверенного-издателя").fill("Локальный тестовый издатель")
            modules_page.locator("#источник-проверки-издателя").fill("Синтетический ключ создан в изолированном тесте")
            modules_page.locator("#ключ-доверенного-издателя").fill(public_key.hex())
            modules_page.locator("#подтвердить-доверие-издателю").check()
            modules_page.get_by_role("button", name="Закрепить ключ").click()
            expect(modules_page.locator("#список-издателей")).to_contain_text("Локальный тестовый издатель")
            expect(modules_page.locator("#список-издателей")).to_contain_text(hashlib.sha256(public_key).hexdigest())
            modules_page.get_by_role("button", name="Показать журнал доверия").click()
            expect(modules_page.locator("#аудит-доверенных-издателей")).to_contain_text("доверие добавлено")
            manifest_file = tmp_path / "signed-module-manifest.json"
            package_file = tmp_path / "signed-module-package.bin"
            signature_file = tmp_path / "signed-module-signature.sig"
            manifest_file.write_text(МенеджерМодулей._manifest_json(manifest), encoding="utf-8")
            package_file.write_bytes(package)
            signature_file.write_bytes(private_key.sign(plugin_manifest_message(manifest)))
            modules_page.locator("#импорт-подписанного-модуля > summary").click()
            modules_page.locator("#манифест-подписанного-модуля").set_input_files(str(manifest_file))
            modules_page.locator("#файл-пакета-модуля").set_input_files(str(package_file))
            modules_page.locator("#подпись-пакета-модуля").set_input_files(str(signature_file))
            modules_page.locator("#ключ-издателя-модуля").fill(public_key.hex())
            modules_page.get_by_role("button", name="Проверить подпись и сохранить").click()
            expect(modules_page.locator("#статус-импорта-подписанного-модуля")).to_have_text(
                "Подпись проверена. Пакет сохранён в проекте; код не запускался."
            )
            expect(modules_page.locator("#подготовленные-модули")).to_contain_text("browser-upload 1.0.0")
            navigation_link(page, "Заказы").click()
            expect(page.locator(".подсказка-таблиц")).to_be_hidden()
            assert not browser_errors, f"Ошибки JavaScript: {browser_errors}"
            navigation_link(page, "Модули").click()
            page.screenshot(path=str(screenshot_dir / "dashboard-local-plugin-catalog.png"), full_page=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert hashlib.sha256(manifests_path.read_bytes()).digest() == original_digest


def test_order_filters_use_compact_desktop_grid_and_stack_on_mobile():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Заказы").click()

            filters = page.locator("#панель-фильтров-заказов")
            fields = filters.locator(".поле-фильтра-заказов")
            expect(fields).to_have_count(3)
            desktop_columns = filters.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            )
            assert desktop_columns == 3
            expect(page.locator("label[for='фильтр-площадки-заказов']")).to_be_visible()
            expect(page.locator("label[for='фильтр-состояния-заказов']")).to_be_visible()
            expect(page.locator("label[for='поиск-заказов']")).to_be_visible()

            page.set_viewport_size({"width": 1024, "height": 768})
            tablet_columns = filters.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            )
            assert tablet_columns == 2
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )

            page.set_viewport_size({"width": 390, "height": 844})
            mobile_columns = filters.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            )
            assert mobile_columns == 1
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("marketplace", ["FunPay", "Playerok"])
def test_marketplace_summary_opens_uncertain_deliveries(marketplace):
    with создать_демо_сервер(порт=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright_driver:
                browser = playwright_driver.chromium.launch()
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                navigation_link(page, marketplace).click()
                with page.expect_response(
                    lambda response: "/api/orders?" in response.url
                    and f"platform={marketplace}" in response.url
                    and "state=delivery_uncertain" in response.url,
                    timeout=3000,
                ) as results:
                    page.get_by_role("button", name="Неподтверждённые выдачи", exact=True).click(timeout=1500)
                assert results.value.ok
                expect(page.locator("#фильтр-площадки-заказов")).to_have_value(marketplace)
                expect(page.locator("#фильтр-состояния-заказов")).to_have_value("delivery_uncertain")
                browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=2)


def test_playerok_summary_opens_manual_review_orders():
    with создать_демо_сервер(порт=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright_driver:
                browser = playwright_driver.chromium.launch()
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                navigation_link(page, "Playerok").click()
                with page.expect_response(
                    lambda response: "/api/orders?" in response.url
                    and "platform=Playerok" in response.url
                    and "state=manual_review" in response.url,
                    timeout=3000,
                ) as results:
                    page.get_by_role("button", name="Заказы на ручной проверке", exact=True).click(timeout=1500)
                assert results.value.ok
                expect(page.locator("#фильтр-площадки-заказов")).to_have_value("Playerok")
                expect(page.locator("#фильтр-состояния-заказов")).to_have_value("manual_review")
                expect(page.locator("#строки-заказов")).to_contain_text("DEMO-PO-2001")
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


def test_funpay_summary_opens_the_filtered_unified_order_list():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "FunPay").click()
            expect(page.locator("#сводка-funpay")).to_have_text("1")
            with page.expect_response(
                lambda response: "/api/orders?" in response.url and "state=manual_review" in response.url
            ) as review_response:
                page.get_by_role("button", name="Заказы на ручной проверке", exact=True).click(timeout=1000)
            assert review_response.value.ok
            expect(page.locator("[data-page='раздел-заказы']")).to_be_visible()
            expect(page.locator("#фильтр-площадки-заказов")).to_have_value("FunPay")
            expect(page.locator("#фильтр-состояния-заказов")).to_have_value("manual_review")
            navigation_link(page, "FunPay").click()
            page.get_by_role("button", name="Показать заказы FunPay", exact=True).click(timeout=1000)

            expect(page.locator("[data-page='раздел-заказы']")).to_be_visible()
            expect(page.locator("#фильтр-площадки-заказов")).to_have_value("FunPay")
            expect(page.locator("#фильтр-состояния-заказов")).to_have_value("")
            rows = page.locator("#строки-заказов tr")
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("DEMO1001")
            expect(rows.first).to_contain_text("FunPay")
            время_обновления = rows.first.locator("time")
            значение_времени = время_обновления.get_attribute("datetime")
            assert значение_времени is not None
            время_снимка = datetime.fromisoformat(значение_времени.replace("Z", "+00:00"))
            assert abs((datetime.now(timezone.utc) - время_снимка).total_seconds()) < 300
            expect(время_обновления).to_contain_text("UTC")
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                папка_снимка = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "fresh-demo-order-date"
                папка_снимка.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(папка_снимка / "dashboard-orders-current-demo-1440x900.png"), full_page=True)
            page.locator("#поиск-заказов").fill("DEMO1001")
            with page.expect_response(
                lambda response: "/api/orders?" in response.url and "order_id=DEMO1001" in response.url
            ) as exact_order:
                page.get_by_role("button", name="Найти по точному ID").click()
            assert exact_order.value.ok
            expect(rows.first).to_contain_text("DEMO1001")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_mobile_overflowing_tables_show_local_scroll_direction(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            # На планшете таблица шире окна. На телефоне вместо прокрутки показаны карточки.
            page = browser.new_page(viewport={"width": 800, "height": 844})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Каталог").click()
            page.locator("#строки-каталога tr").first.wait_for()

            catalog_scroller = page.locator(
                "[data-page='раздел-каталог'] .таблица-прокрутка"
            )
            sizes = catalog_scroller.evaluate(
                "element => ({client: element.clientWidth, scroll: element.scrollWidth})"
            )
            assert sizes["scroll"] > sizes["client"]
            expect(catalog_scroller).to_have_attribute("data-scroll-position", "start")
            assert "inset" in catalog_scroller.evaluate(
                "element => getComputedStyle(element).boxShadow"
            )
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )

            catalog_scroller.evaluate(
                "element => { element.scrollLeft = Math.floor((element.scrollWidth - element.clientWidth) / 2); }"
            )
            expect(catalog_scroller).to_have_attribute("data-scroll-position", "middle")
            catalog_scroller.evaluate("element => { element.scrollLeft = element.scrollWidth; }")
            expect(catalog_scroller).to_have_attribute("data-scroll-position", "end")
            catalog_scroller.evaluate("element => { element.scrollLeft = 0; }")
            expect(catalog_scroller).to_have_attribute("data-scroll-position", "start")
            page.screenshot(path=str(screenshot_dir / "dashboard-table-scroll-cue-mobile.png"))

            catalog_scroller.evaluate("element => { element.style.width = '100px'; }")
            expect(catalog_scroller).to_have_attribute("data-scroll-position", "start")
            catalog_scroller.evaluate("element => { element.style.width = '1200px'; }")
            expect(catalog_scroller).to_have_attribute("data-scroll-position", "none")
            catalog_scroller.evaluate("element => { element.style.width = ''; }")
            expect(catalog_scroller).to_have_attribute("data-scroll-position", "start")

            page.set_viewport_size({"width": 390, "height": 844})
            expect(catalog_scroller).to_have_attribute("data-scroll-position", "none")
            navigation_link(page, "Заказы").click()
            orders_scroller = page.locator(
                "[data-page='раздел-заказы'] .таблица-прокрутка"
            )
            expect(orders_scroller).to_have_attribute("data-scroll-position", "none")

            orders_scroller.evaluate("""element => {
              const content = document.createElement('div');
              content.dataset.testOverflow = 'true';
              content.style.width = '900px';
              content.style.height = '2px';
              element.append(content);
            }""")
            expect(orders_scroller).to_have_attribute("data-scroll-position", "start")
            orders_scroller.locator("[data-test-overflow]").evaluate("element => element.remove()")
            expect(orders_scroller).to_have_attribute("data-scroll-position", "none")

            page.set_viewport_size({"width": 1100, "height": 844})
            navigation_link(page, "Каталог").click()
            catalog_scroller = page.locator(
                "[data-page='раздел-каталог'] .таблица-прокрутка"
            )
            before_collapse_width = catalog_scroller.evaluate("element => element.clientWidth")
            page.locator("#переключить-меню").click()
            page.wait_for_function(
                "width => document.querySelector('[data-page=\\\"раздел-каталог\\\"] .таблица-прокрутка').clientWidth !== width",
                arg=before_collapse_width,
            )
            page.wait_for_function("""element => {
              const maxScroll = element.scrollWidth - element.clientWidth;
              const position = maxScroll <= 1 ? 'none'
                : element.scrollLeft <= 1 ? 'start'
                  : element.scrollLeft >= maxScroll - 1 ? 'end' : 'middle';
              return element.dataset.scrollPosition === position;
            }""", arg=catalog_scroller.element_handle())
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_order_rows_are_scannable_without_desktop_horizontal_scroll(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Заказы").click()

            table = page.locator("[data-page='раздел-заказы'] table")
            expect(table).to_have_attribute("aria-label", "Список заказов")
            row = page.locator("#строки-заказов tr").first
            expect(row).to_be_visible()
            expect(table.locator("thead th")).to_have_text(
                ["Заказ", "Товар", "Состояние", "Проверка"]
            )
            expect(row.locator("td").nth(0)).to_contain_text("DEMO1001")
            expect(row.locator("td").nth(0)).to_contain_text("FunPay")
            expect(row.locator("td").nth(1)).to_contain_text("DEMO-CARD-001")
            expect(row.locator("td").nth(1)).to_contain_text("1 шт.")
            expect(row.locator("td").nth(2)).to_contain_text(
                "Результат выдачи не подтверждён"
            )
            expect(row.locator("td").nth(3)).to_contain_text(
                "Получатель Steam не подтверждён"
            )
            expect(row.locator("td").nth(3)).to_contain_text(
                "Ожидаемый профиль не подтверждён"
            )
            expect(row.get_by_role("button", name="История заказа DEMO1001")).to_be_visible()

            desktop_widths = page.locator(
                "[data-page='раздел-заказы'] .таблица-прокрутка"
            ).evaluate("element => ({client: element.clientWidth, scroll: element.scrollWidth})")
            assert desktop_widths["scroll"] <= desktop_widths["client"]
            page.screenshot(path=str(screenshot_dir / "dashboard-orders-summary-dark.png"))

            page.emulate_media(reduced_motion="reduce")

            def table_colors():
                return table.evaluate("""element => ['th', '.ячейка-проверки span', '.ячейка-заказа strong']
                    .map(selector => getComputedStyle(element.querySelector(selector)).color)""")

            dark = table_colors()
            expect(table).to_have_css("transition-duration", "0s")
            page.get_by_role("button", name="Светлая тема").click()
            light = table_colors()
            assert len(set(light)) == 1 and light != dark
            page.screenshot(path=str(screenshot_dir / "dashboard-orders-summary-light.png"))
            page.get_by_role("button", name="Тёмная тема").click()
            assert table_colors() == dark

            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            mobile_widths = page.locator(
                "[data-page='раздел-заказы'] .таблица-прокрутка"
            ).evaluate("element => ({client: element.clientWidth, scroll: element.scrollWidth})")
            assert mobile_widths["scroll"] <= mobile_widths["client"]
            mobile_order_cell = page.locator("#строки-заказов tr").first.locator("td").first
            expect(mobile_order_cell).to_have_attribute("data-label", "Заказ")
            assert mobile_order_cell.evaluate("element => getComputedStyle(element).display") == "grid"
            page.screenshot(
                path=str(screenshot_dir / "dashboard-orders-summary-mobile.png"),
                full_page=True,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    ("status", "label"),
    [
        ("operator_attested", "Ожидаемый профиль отмечен оператором"),
        ("mismatch_recorded", "В журнале записано несовпадение получателя"),
    ],
)
def test_orders_render_safe_recipient_attestation_status_with_caveat(status, label):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/orders?*", lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"лимит": 100, "заказы": [{
                    "площадка": "FunPay", "заказ_id": "FP-SYNTHETIC-1",
                    "товар_id": None, "количество": 1,
                    "состояние": "reserved", "ревизия": None,
                    "источник": "funpay_ledger", "состояние_площадки": None,
                    "состояние_выдачи": "reserved", "обновлено": None,
                    "причина": None, "проверка_получателя": status,
                }]}),
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Заказы").click()
            row = page.locator("#строки-заказов tr").first
            expect(row).to_contain_text(label)
            page.locator("#подробности-источников-заказов summary").click()
            expect(page.locator("#подробности-источников-заказов")).to_contain_text(
                "не проверяет текущую ссылку обмена или Steam Trade Offer"
            )
            assert "76561197960265851" not in row.inner_text()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_warehouse_tables_become_labeled_cards_on_mobile(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Склад").click()
            page.get_by_role("button", name="Загрузить остатки", exact=True).click()
            page.locator("#строки-остатков-склада tr").first.wait_for()
            expect(page.locator("#статус-остатков-склада")).to_contain_text("Найдено товаров:")
            history_table = page.locator(".таблица-истории-склада")
            expect(page.locator("#статус-истории-склада")).to_have_text("История не загружена.")
            expect(history_table).to_be_hidden()
            page.screenshot(
                path=str(screenshot_dir / "dashboard-warehouse-history-not-loaded.png"),
                full_page=True,
            )
            page.get_by_role("button", name="Загрузить историю", exact=True).click()
            page.locator("#строки-истории-склада tr").first.wait_for()
            expect(history_table).to_be_visible()

            inventory_table = page.locator(".таблица-остатков-склада table")
            history_table = page.locator(".таблица-истории-склада table")
            expect(inventory_table).to_have_attribute("aria-label", "Остатки склада по товарам")
            expect(history_table).to_have_attribute("aria-label", "История складских операций")

            page.screenshot(
                path=str(screenshot_dir / "dashboard-warehouse-history-loaded-1920.png"),
                full_page=True,
            )
            page.set_viewport_size({"width": 2560, "height": 1440})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            page.screenshot(
                path=str(screenshot_dir / "dashboard-warehouse-history-loaded-2560.png"),
                full_page=True,
            )

            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            for scroller, body, labels in (
                (
                    ".таблица-остатков-склада",
                    "#строки-остатков-склада",
                    ["Товар", "Доступно", "Зарезервировано", "Использовано", "Ручная проверка"],
                ),
                (
                    ".таблица-истории-склада",
                    "#строки-истории-склада",
                    ["Время (UTC)", "Операция", "Товар", "Количество"],
                ),
            ):
                widths = page.locator(scroller).evaluate(
                    "element => ({client: element.clientWidth, scroll: element.scrollWidth})"
                )
                assert widths["scroll"] <= widths["client"]
                cells = page.locator(body).locator("tr").first.locator("td")
                assert cells.evaluate_all("elements => elements.map(element => element.dataset.label)") == labels
                assert cells.evaluate_all(
                    "elements => elements.every(element => getComputedStyle(element).display === 'grid')"
                )

            page.screenshot(
                path=str(screenshot_dir / "dashboard-warehouse-mobile.png"),
                full_page=True,
            )
            page.route(
                "**/api/inventory/history*",
                lambda route: route.fulfill(status=503, json={}),
            )
            page.locator("#загрузить-историю-склада").click()
            expect(page.locator("#статус-истории-склада")).to_have_text(
                "История торгового ядра временно недоступна."
            )
            expect(page.locator(".таблица-истории-склада")).to_be_hidden()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_funpay_status_summary_is_clear_on_desktop_and_mobile(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "FunPay").click()
            summary = page.locator("#сводка-funpay")
            expect(summary).to_be_visible()
            expect(page.locator("#состояние-funpay")).to_have_text("ок")
            expect(summary).to_have_text("1")

            metrics = page.locator(".сводка-funpay-метрики")
            expect(page.get_by_role("region", name="Сводка FunPay")).to_be_visible()
            expect(metrics.get_by_text("Состояние из снимка", exact=True)).to_be_visible()
            expect(metrics.get_by_text("Записи журнала заказов", exact=True)).to_be_visible()
            expect(metrics.locator("dt")).to_have_count(2)
            assert metrics.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            ) == 2

            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert metrics.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            ) == 1
            expect(page.locator("#подробности-funpay")).to_have_count(1)
            page.screenshot(
                path=str(screenshot_dir / "dashboard-funpay-status-mobile.png"),
                full_page=True,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_playerok_queue_metrics_are_readable_without_live_polling(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            page.on("request", lambda request: requests.append(request.url) if "/api/" in request.url else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            expect(page.locator("#состояние-playerok")).to_have_text("ок")
            expect(page.locator("#обзор-снимок")).not_to_have_text("Ожидает загрузки")
            expect(page.locator("#обзор-выручка")).not_to_have_text("Загрузка…")
            expect(page.locator("#статус-заказов")).not_to_have_text("Список не загружен.")
            expect(page.locator("#статус-каталога")).not_to_have_text("Каталог не загружен.")
            expect(page.locator("#статус-остатков-склада")).not_to_have_text("Остатки не загружены.")
            expect(page.locator("#статус-финансов")).not_to_have_text("Финансовый отчёт не загружен.")
            expect(page.locator("#статус-рынка")).not_to_have_text("Рыночные данные не загружены.")
            expect(page.locator("#статус-рынка")).not_to_contain_text("Загружаю сохранённые снимки рынка")
            expect(page.locator("#сравнение-поставщиков")).not_to_have_text("Сравнение ещё не загружено.")
            requests.clear()
            navigation_link(page, "Playerok").click()

            summary = page.get_by_role("region", name="Сводка Playerok")
            expect(summary).to_be_visible()
            heading = page.get_by_role("heading", name="Playerok", exact=True, level=2)
            confirmations = page.locator("#подтверждения-playerok")
            expect(heading).to_be_visible()
            assert heading.bounding_box()["y"] < summary.bounding_box()["y"] < confirmations.bounding_box()["y"]
            expect(summary).to_contain_text("Сбор событий Playerok не запущен.")
            expect(summary).not_to_contain_text("Listener")
            expect(page.locator("#состояние-playerok")).to_have_text("ок")
            metrics = page.locator(".сводка-playerok-метрики")
            notification_metrics = page.locator(".сводка-playerok-уведомления")
            labels = ["Состояние из снимка", "Готово", "Отложено", "Обрабатывается", "Ручная проверка", "Завершено"]
            values = ["ок", "1", "0", "0", "1", "3"]
            expect(metrics.locator("dt")).to_have_count(len(labels))
            for label, value in zip(labels, values):
                metric = metrics.locator("div").filter(has=page.get_by_text(label, exact=True))
                expect(metric.locator("dt")).to_have_text(label)
                expect(metric.locator("dd")).to_have_text(value)
            assert metrics.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            ) == 3
            expect(page.locator("#сводка-playerok")).to_contain_text("агрегированные числа событий")
            expect(page.locator("#счётчик-уведомлений-playerok-pending")).to_have_text("2")
            expect(page.locator("#счётчик-уведомлений-playerok-sending")).to_have_text("0")
            expect(page.locator("#счётчик-уведомлений-playerok-manual-review")).to_have_text("1")
            expect(summary).to_contain_text("Тексты, ID чатов и отправка из панели недоступны.")
            assert notification_metrics.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            ) == 3
            assert not requests, requests
            page.screenshot(
                path=str(screenshot_dir / "dashboard-playerok-russian-summary-1440x900.png"),
                full_page=True,
            )

            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert metrics.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            ) == 2
            assert notification_metrics.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            ) == 2
            page.set_viewport_size({"width": 350, "height": 844})
            assert metrics.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            ) == 1
            assert notification_metrics.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            ) == 1
            page.screenshot(
                path=str(screenshot_dir / "dashboard-playerok-queue-mobile.png"),
                full_page=True,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_visual_notice_and_table_hint_follow_viewport_and_theme(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            expect(page).to_have_title("Steam Cart Manager 3.0 — панель управления")
            page.locator("#сводка").wait_for(state="visible")

            notice = page.locator(".режим-просмотра")
            expect(notice).to_be_visible()
            page.set_viewport_size({"width": 1707, "height": 960})
            effective_layout = page.evaluate("""() => {
              const notice = document.querySelector('.режим-просмотра');
              const rect = notice.getBoundingClientRect();
              return {
                viewportWidth: window.innerWidth,
                documentWidth: document.documentElement.scrollWidth,
                noticeRight: rect.right,
                noticeClientWidth: notice.clientWidth,
                noticeScrollWidth: notice.scrollWidth,
              };
            }""")
            assert effective_layout["documentWidth"] <= effective_layout["viewportWidth"]
            assert effective_layout["noticeRight"] <= effective_layout["viewportWidth"]
            assert effective_layout["noticeScrollWidth"] <= effective_layout["noticeClientWidth"] + 1
            page.screenshot(
                path=str(screenshot_dir / "dashboard-effective-4k-225-percent-viewport.png"),
                full_page=True,
            )
            page.set_viewport_size({"width": 1920, "height": 1080})
            hint = page.locator(".подсказка-таблиц")
            table_overflows = page.locator(
                ".страница[data-page='главная'] .таблица-прокрутка"
            ).evaluate_all(
                "elements => elements.map(element => element.scrollWidth > element.clientWidth + 1)"
            )
            assert table_overflows
            if any(table_overflows):
                expect(hint).to_be_visible()
            else:
                expect(hint).to_be_hidden()

            dark_style = notice.evaluate(
                """element => ({
                  borderWidth: getComputedStyle(element).borderLeftWidth,
                  background: getComputedStyle(element).backgroundColor,
                  pageBackground: getComputedStyle(document.body).backgroundImage,
                })"""
            )
            assert dark_style["borderWidth"] == "3px"
            assert dark_style["background"] != "rgba(0, 0, 0, 0)"
            assert dark_style["pageBackground"] != "none"
            page.screenshot(path=str(screenshot_dir / "dashboard-visual-refresh-dark.png"), full_page=True)

            page.get_by_role("button", name="Светлая тема").click()
            light_style = notice.evaluate(
                """element => ({
                  borderWidth: getComputedStyle(element).borderLeftWidth,
                  background: getComputedStyle(element).backgroundColor,
                  pageBackground: getComputedStyle(document.body).backgroundImage,
                })"""
            )
            assert light_style["borderWidth"] == "3px"
            assert light_style["background"] != "rgba(0, 0, 0, 0)"
            assert light_style["pageBackground"] == "none"
            page.screenshot(path=str(screenshot_dir / "dashboard-visual-refresh-light.png"), full_page=True)

            page.set_viewport_size({"width": 2560, "height": 1440})
            wide_table_overflows = page.locator(
                ".страница[data-page='главная'] .таблица-прокрутка"
            ).evaluate_all(
                "elements => elements.map(element => element.scrollWidth > element.clientWidth + 1)"
            )
            assert wide_table_overflows
            assert not any(wide_table_overflows), wide_table_overflows
            expect(hint).to_be_hidden()
            page.screenshot(
                path=str(screenshot_dir / "dashboard-table-hint-wide.png"), full_page=True
            )

            page.set_viewport_size({"width": 390, "height": 844})
            expect(hint).to_be_visible()
            mobile_table_overflows = page.locator(
                ".страница[data-page='главная'] .таблица-прокрутка"
            ).evaluate_all(
                "elements => elements.map(element => element.scrollWidth > element.clientWidth + 1)"
            )
            assert any(mobile_table_overflows), mobile_table_overflows
            hint_style = hint.evaluate(
                """element => ({
                  display: getComputedStyle(element).display,
                  borderWidth: getComputedStyle(element).borderWidth,
                  fontSize: Number.parseFloat(getComputedStyle(element).fontSize),
                })"""
            )
            assert hint_style["display"] == "inline-flex"
            assert hint_style["borderWidth"] != "0px"
            assert hint_style["fontSize"] <= 13
            page.screenshot(
                path=str(screenshot_dir / "dashboard-table-hint-mobile.png"), full_page=True
            )
            page.set_viewport_size({"width": 1920, "height": 1080})
            returned_table_overflows = page.locator(
                ".страница[data-page='главная'] .таблица-прокрутка"
            ).evaluate_all(
                "elements => elements.map(element => element.scrollWidth > element.clientWidth + 1)"
            )
            assert returned_table_overflows
            if any(returned_table_overflows):
                expect(hint).to_be_visible()
            else:
                expect(hint).to_be_hidden()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    ("failure_mode", "error_message"),
    [
        ("http_error", "Состояние временно недоступно."),
        ("connection_lost", "Не удалось подключиться к локальной панели."),
    ],
)
def test_table_hint_hides_when_status_refresh_fails(tmp_path, failure_mode, error_message):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    status_requests = 0

    def fail_second_status_request(route):
        nonlocal status_requests
        status_requests += 1
        if status_requests == 1:
            route.continue_()
            return
        if failure_mode == "http_error":
            route.fulfill(status=503, content_type="application/json", body="{}")
            return
        route.abort()

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page()
            page.route("**/api/status", fail_second_status_request)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            hint = page.locator(".подсказка-таблиц")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(hint).to_be_visible()

            page.locator("#форма-доступа > summary").click()
            page.get_by_role("button", name="Обновить состояние").click()

            expect(page.locator("#сводка")).to_be_hidden()
            expect(hint).to_be_hidden()
            expect(page.locator("#сообщение")).to_have_text(error_message)
            expect(page.locator("#сообщение")).to_have_attribute("data-state", "error")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_faq_staging_edits_exports_and_preserves_active_demo():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Сообщения покупателей").click()
            page.locator("#faq-stage-load").click()
            expect(page.locator("#faq-stage-status")).to_have_text("Черновик загружен.")
            page.locator("#faq-stage-id").fill("demo-new")
            page.locator("#faq-stage-product").fill("DEMO-CARD-001")
            page.locator("#faq-stage-ru-q").fill("Как связаться?\nГде связаться?")
            page.locator("#faq-stage-ru-a").fill("Обратитесь в чат площадки.")
            page.locator("#faq-stage-save").click()
            expect(page.locator("#faq-stage-status")).to_contain_text("Подтвердите")
            page.locator("#faq-stage-approved").check()
            page.locator("#faq-stage-save").click()
            expect(page.locator("#faq-stage-status")).to_contain_text("Черновик обновлён")
            expect(page.locator("#faq-stage-list")).to_have_value("demo-new")
            page.locator("#faq-stage-export").click()
            expect(page.locator("#faq-stage-json")).not_to_have_value("")
            exported = json.loads(page.locator("#faq-stage-json").input_value())
            assert len(exported["entries"]) == 2
            assert next(item for item in exported["entries"] if item["id"] == "demo-new")["questions"]["ru"] == [
                "Как связаться?", "Где связаться?"]
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "faq-staging"
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("section", has=page.locator("#faq-staging-title")).last.screenshot(
                    path=str(folder / "dashboard-faq-staging.png"),
                    style=".верхняя-панель, .ссылка-пропуска { position:static !important; }")
            def changed_base(route):
                response = route.fetch()
                data = response.json()
                data["comparison"] = "changed"
                route.fulfill(response=response, json=data)
            page.route("**/api/catalog/faq-staging", changed_base)
            page.locator("#faq-stage-load").click()
            expect(page.locator("#faq-stage-comparison")).to_contain_text("Рабочая база изменилась")
            expect(page.locator("#faq-stage-export")).to_be_disabled()
            page.unroute("**/api/catalog/faq-staging", changed_base)
            page.locator("#faq-stage-list").select_option("demo-new")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#faq-stage-rebase").click()
            expect(page.locator("#faq-stage-comparison")).to_contain_text("совпадает")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#faq-stage-list").select_option("demo-new")
            page.locator("#faq-stage-delete").click()
            expect(page.locator("#faq-stage-list option[value='demo-new']")).to_have_count(0)
            expect(page.locator("#faq-stage-status")).to_contain_text("Черновик обновлён")
            page.locator("#faq-stage-export").click()
            expect(page.locator("#faq-stage-json")).not_to_have_value("")
            assert len(json.loads(page.locator("#faq-stage-json").input_value())["entries"]) == 1
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_buyer_message_page_refreshes_synthetic_playerok_inbox_and_keeps_faq_local(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    request_log = []
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path)) / "buyer-question-textarea"
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("request", lambda request: request_log.append((request.method, request.url)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Сообщения покупателей").click()

            assert not any("/api/playerok/inbox/" in url for _method, url in request_log)
            page.get_by_role("button", name="Обновить список", exact=True).click()
            expect(page.locator("#статус-чатов-playerok")).to_have_text("Показано чатов: 1.")
            chat_button = page.get_by_role("button", name="Открыть чат ДЕМО: Покупатель")
            expect(chat_button).to_have_attribute("aria-pressed", "false")
            unselected_style = chat_button.evaluate("""element => ({
              background: getComputedStyle(element).backgroundColor,
              preview: getComputedStyle(element.querySelector('.playerok-chat-preview')).color,
            })""")
            chat_button.focus()
            page.keyboard.press("Enter")
            expect(chat_button).to_have_attribute("aria-pressed", "true")
            selected_style = chat_button.evaluate("""element => ({
              background: getComputedStyle(element).backgroundColor,
              preview: getComputedStyle(element.querySelector('.playerok-chat-preview')).color,
            })""")
            assert selected_style["background"] != unselected_style["background"]
            assert selected_style["preview"] == unselected_style["preview"]
            expect(page.locator("#сообщения-чата-playerok")).to_contain_text(
                "Это синтетический пример; ответ не отправлялся."
            )
            expect(page.locator(".playerok-message-date").first).to_have_css("display", "block")
            page.screenshot(path=str(screenshot_dir / "dashboard-playerok-inbox-demo.png"), full_page=True)
            assert [
                (method, urlsplit(url).path)
                for method, url in request_log if "/api/playerok/inbox/" in url
            ] == [
                ("GET", "/api/playerok/inbox/chats"),
                ("GET", "/api/playerok/inbox/messages"),
            ]

            product = page.get_by_label("Товар для черновика ответа")
            expect(product).to_have_value("DEMO-CARD-001")
            question = page.get_by_label("Вопрос покупателя")
            message_text = page.locator(".playerok-message p").first.inner_text()
            transfer = page.get_by_role("button", name="Перенести текст в черновик").first
            transfer.click()
            expect(question).to_have_value(message_text)
            expect(page.locator("#faq-preview-status")).to_contain_text("Сообщение не отправлено")
            question.fill("Сохранённый вопрос")
            transfer.click()
            expect(question).to_have_value("Сохранённый вопрос")
            page.get_by_role("button", name="Отменить замену").click()
            expect(question).to_have_value("Сохранённый вопрос")
            transfer.click()
            page.get_by_role("button", name="Подтвердить замену вопроса").click()
            expect(question).to_have_value(message_text)
            assert question.evaluate("element => element.getBoundingClientRect().height") >= 120
            page.set_viewport_size({"width": 390, "height": 844})
            assert question.evaluate("element => element.getBoundingClientRect().height") >= 120
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.set_viewport_size({"width": 1440, "height": 900})
            question.fill("Сколько стоит?")
            page.get_by_role("button", name="Составить черновик", exact=True).click()
            expect(page.locator("#faq-preview-answer")).to_have_text(
                "В локальном каталоге указана цена: 100.00 RUB."
            )
            expect(page.locator("#faq-preview-status")).to_contain_text(
                "Черновик составлен только по полям локального каталога"
            )
            expect(page.locator("#faq-preview-status")).to_contain_text("не отправлен")
            page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            page.screenshot(path=str(screenshot_dir / "dashboard-buyer-message-drafts.png"), full_page=True)
            page.locator("#faq-preview-language").select_option("en")
            expect(page.locator("#faq-preview-answer")).to_have_text("")
            question.fill("How much does it cost?")
            page.get_by_role("button", name="Составить черновик", exact=True).click()
            expect(page.locator("#faq-preview-answer")).to_have_text(
                "The local catalog lists the price as 100.00 RUB."
            )
            page.locator("section", has=page.locator("#faq-preview-form")).last.screenshot(
                path=str(screenshot_dir / "dashboard-catalog-faq-english.png")
            )
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(screenshot_dir / "dashboard-buyer-message-drafts-mobile.png"), full_page=True)
            page.set_viewport_size({"width": 1440, "height": 900})

            question.fill("Есть в наличии?")
            page.get_by_role("button", name="Составить черновик", exact=True).click()
            expect(page.locator("#faq-preview-answer")).to_have_text("")
            expect(page.locator("#faq-preview-status")).to_contain_text(
                "Наличие на площадке не подтверждено"
            )
            expect(page.locator("#faq-preview-status")).to_contain_text("оператору")
            assert all(method == "GET" for method, url in request_log if "/api/playerok/inbox/" in url)
            assert all(method != "GET" for method, url in request_log if "faq-preview" in url)
            assert sum(method == "POST" and "faq-preview" in url for method, url in request_log) == 3
            page.evaluate("""() => {
              const original = window.fetch;
              window.fetch = async (...args) => {
                const response = await original(...args);
                if (args[0] === '/api/catalog/faq-preview') {
                  document.documentElement.dataset.faqWaiting = 'true';
                  await new Promise(resolve => { window.releaseFaq = resolve; });
                  document.documentElement.dataset.faqReleased = 'true';
                }
                return response;
              };
            }""")
            question.fill("Сколько стоит?")
            page.get_by_role("button", name="Составить черновик", exact=True).click()
            expect(page.locator("html")).to_have_attribute("data-faq-waiting", "true")
            question.fill("Новый вопрос")
            page.evaluate("window.releaseFaq()")
            expect(page.locator("html")).to_have_attribute("data-faq-released", "true")
            expect(page.locator("#faq-preview-answer")).to_have_text("")
            expect(page.locator("#faq-preview-status")).to_contain_text("Проверьте товар и вопрос")
            expect(page.locator("[data-page='раздел-сообщения']")).to_be_visible()
            expect(page.locator("[data-page='раздел-сообщения']")).to_contain_text(
                "перенесите текст из чата Playerok"
            )
            navigation_link(page, "Каталог").click()
            expect(page.locator("[data-page='раздел-каталог']")).to_be_visible()
            expect(page.locator("[data-page='раздел-каталог'] #faq-preview-form")).to_have_count(0)
            navigation_link(page, "Сообщения покупателей").click()
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            expect(page.locator("#faq-preview-form")).to_be_visible()
            page.screenshot(
                path=str(screenshot_dir / "dashboard-buyer-message-drafts-mobile.png"),
                full_page=True,
            )
            page.evaluate("""() => {
              const original = window.fetch;
              let count = 0;
              window.fetch = async (...args) => {
                const response = await original(...args);
                if (typeof args[0] === 'string' && args[0].startsWith('/api/playerok/inbox/messages') && ++count === 1) {
                  const data = await response.json();
                  data.сообщения[0].текст = 'Устаревшее сообщение';
                  document.documentElement.dataset.chatWaiting = 'true';
                  await new Promise(resolve => { window.releaseChat = resolve; });
                  document.documentElement.dataset.chatReleased = 'true';
                  return new Response(JSON.stringify(data), {status:200, headers:{'Content-Type':'application/json'}});
                }
                return response;
              };
            }""")
            chat_button.click()
            expect(page.locator("html")).to_have_attribute("data-chat-waiting", "true")
            chat_button.click()
            expect(page.locator("#сообщения-чата-playerok")).to_contain_text("Как получить товар?")
            page.evaluate("window.releaseChat()")
            expect(page.locator("html")).to_have_attribute("data-chat-released", "true")
            expect(page.locator("#сообщения-чата-playerok")).not_to_contain_text("Устаревшее сообщение")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_buyer_message_forms_use_wide_columns_and_stack_on_narrow_screens(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Сообщения покупателей").click()

            layout = page.locator(".faq-редактор-сетка")
            draft = page.locator("section.card[aria-labelledby='faq-preview-title']")
            staging = page.locator("section.card[aria-labelledby='faq-staging-title']")
            expect(layout).to_be_visible()
            expect(draft).to_be_visible()
            expect(staging).to_be_visible()

            for width, height in ((1645, 907), (1920, 1080), (2560, 1440)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                draft_box = draft.bounding_box()
                staging_box = staging.bounding_box()
                assert draft_box and staging_box
                assert abs(draft_box["y"] - staging_box["y"]) <= 2
                assert draft_box["x"] < staging_box["x"]
            page.screenshot(path=str(screenshot_dir / "buyer-message-layout-wide.png"), full_page=True)

            for width, height in ((1180, 900), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                draft_box = draft.bounding_box()
                staging_box = staging.bounding_box()
                assert draft_box and staging_box
                assert staging_box["y"] >= draft_box["y"] + draft_box["height"] - 1
            page.screenshot(path=str(screenshot_dir / "buyer-message-layout-narrow.png"), full_page=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_desktop_header_brand_and_mode_badges_do_not_overlap(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            for width in (1024, 1280, 1366, 1440, 1536, 1920):
                page.set_viewport_size({"width": width, "height": 900})
                version_box = page.locator("#версия-приложения").bounding_box()
                mode_box = page.locator("#режим-режима").bounding_box()
                services_box = page.locator("#состояние-сервисов").bounding_box()
                settings_box = page.locator("#быстрые-настройки").bounding_box()
                header_box = page.locator(".верхняя-панель").bounding_box()
                controls_box = page.locator(".кнопки-панели").bounding_box()

                assert version_box is not None
                assert mode_box is not None
                assert services_box is not None
                assert settings_box is not None
                assert header_box is not None
                assert controls_box is not None
                version_right = version_box["x"] + version_box["width"]
                mode_right = mode_box["x"] + mode_box["width"]
                version_bottom = version_box["y"] + version_box["height"]
                mode_bottom = mode_box["y"] + mode_box["height"]
                assert (
                    version_right <= mode_box["x"]
                    or mode_right <= version_box["x"]
                    or version_bottom <= mode_box["y"]
                    or mode_bottom <= version_box["y"]
                )
                assert controls_box["x"] + controls_box["width"] <= header_box["x"] + header_box["width"]
                assert services_box["x"] + services_box["width"] <= header_box["x"] + header_box["width"]
                assert settings_box["x"] + settings_box["width"] <= header_box["x"] + header_box["width"]
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if width == 1440:
                    page.screenshot(path=str(screenshot_dir / "dashboard-header-spacing-desktop.png"), full_page=True)

            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator("#состояние-сервисов")).to_be_visible()
            expect(page.locator("#быстрые-настройки")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(path=str(screenshot_dir / "dashboard-header-spacing-mobile.png"), full_page=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_compact_desktop_header_keeps_controls_accessible():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            for width in (1320, 1366, 1440, 1536, 1600, 1628, 1650, 1651, 1750):
                page.set_viewport_size({"width": width, "height": 900})
                header = page.locator(".верхняя-панель").bounding_box()
                brand = page.locator(".бренд-приложения").bounding_box()
                controls = page.locator(".кнопки-панели").bounding_box()
                assert header and brand and controls
                assert brand["x"] + brand["width"] <= controls["x"]
                assert controls["height"] <= 40, (width, controls)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                expect(page.get_by_role("button", name="Открыть настройки")).to_be_visible()
                expect(page.get_by_role("button", name="Открыть уведомления")).to_be_visible()
            # Невысокие окна WebView2 при масштабе Windows 225%.
            # Увеличенный интервал имитирует более широкие системные шрифты.
            page.add_style_tag(content="#режим-режима, #состояние-снимка, #состояние-сервисов { letter-spacing: 0.75px }")
            for width, height in ((761, 480), (853, 480), (1138, 640), (1280, 720)):
                page.set_viewport_size({"width": width, "height": height})
                header = page.locator(".верхняя-панель").bounding_box()
                assert header and header["height"] <= 100, (width, header)
                expect(page.locator("#режим-режима")).to_be_visible()
                expect(page.locator("#состояние-сервисов")).to_be_visible()
                for trigger, popup in (("#форма-доступа summary", "#форма"),
                                       ("#кнопка-уведомлений", "#центр-уведомлений")):
                    page.locator(trigger).click()
                    expect(page.locator(popup)).to_be_in_viewport(ratio=0.99)
                    assert page.locator(popup).evaluate(
                        "node => node.getBoundingClientRect().left >= "
                        "document.querySelector('.верхняя-панель').getBoundingClientRect().left")
                    page.locator(trigger).click()
                    expect(page.locator(popup)).to_be_hidden()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.locator("#быстрые-настройки").click()
            expect(page.locator('[data-page="раздел-настройки"]')).to_be_visible()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_mobile_navigation_restores_selected_section_into_view():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.add_init_script("localStorage.setItem('steam-cart-page', 'раздел-журналы')")
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            navigation = page.locator('nav[aria-label="Основная навигация"]')
            active_link = page.get_by_role("link", name="Журналы", exact=True)
            expect(active_link).to_have_attribute("aria-current", "page")
            expect(page.get_by_label("Группа разделов")).to_have_value("настройки")
            expect(navigation.locator(".подсказка-прокрутки-навигации")).to_be_hidden()
            menu_geometry = navigation.evaluate("""element => {
              const link = element.querySelector('[aria-current="page"]');
              const menu = element.getBoundingClientRect().toJSON();
              const item = link.getBoundingClientRect().toJSON();
              const cue = element.querySelector('.подсказка-прокрутки-навигации');
              return {
                menu,
                item,
                scrollLeft: element.scrollLeft,
                scrollWidth: element.scrollWidth,
                clientWidth: element.clientWidth,
                cueHidden: cue.hidden,
                viewportWidth: window.innerWidth,
              };
            }""")
            assert (
                menu_geometry["item"]["left"] >= menu_geometry["menu"]["left"]
                and menu_geometry["item"]["right"] <= menu_geometry["menu"]["right"]
            ), menu_geometry
            assert navigation.evaluate("element => element.scrollLeft == 0") is True
            assert page.evaluate("window.scrollY") == 0
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_mobile_single_page_group_opens_page_without_duplicate_navigation_link(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            navigation_group = page.get_by_label("Группа разделов")
            navigation_group.select_option("поставщики")

            supplier_page = page.locator("[data-page='раздел-поставщики']")
            expect(supplier_page).to_be_visible()
            expect(supplier_page.locator("h2")).to_have_text("Поставщики")
            expect(page.get_by_role("link", name="Поставщики", exact=True)).to_be_hidden()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "dashboard-mobile-singleton-navigation.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_navigation_groups_collapse_persist_and_reveal_active_page(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            group_toggle = page.get_by_role(
                "button", name="Развернуть группу Площадки", exact=True
            )
            expect(group_toggle).to_have_attribute("aria-expanded", "false")
            group_links = page.locator("#содержимое-группы-площадки")
            expect(group_links).to_be_hidden()
            expect(page.get_by_role("link", name="Главная", exact=True)).to_be_visible()
            group_toggle.click()
            group_toggle = page.get_by_role("button", name="Свернуть группу Площадки", exact=True)
            expect(group_toggle).to_have_attribute("aria-expanded", "true")
            expect(group_links.get_by_role("link", name="FunPay", exact=True)).to_be_visible()
            page.reload(wait_until="domcontentloaded")
            expect(group_toggle).to_have_attribute("aria-expanded", "true")

            group_toggle.focus()
            page.keyboard.press("Enter")
            expect(page.get_by_role(
                "button", name="Развернуть группу Площадки", exact=True
            )).to_have_attribute("aria-expanded", "false")
            expect(group_links).to_be_hidden()

            page.reload(wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            expect(page.get_by_role(
                "button", name="Развернуть группу Площадки", exact=True
            )).to_have_attribute("aria-expanded", "false")

            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-funpay",
                wait_until="domcontentloaded",
            )
            expect(page.get_by_role("link", name="FunPay", exact=True)).to_have_attribute(
                "aria-current", "page"
            )
            expect(page.get_by_role(
                "button", name="Свернуть группу Площадки", exact=True
            )).to_have_attribute("aria-expanded", "true")

            page.get_by_role("button", name="Свернуть меню").click()
            expect(page.get_by_role(
                "button", name="Свернуть группу Площадки", exact=True
            )).to_be_visible()
            page.screenshot(path=str(tmp_path / "dashboard-navigation-groups.png"))
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.get_by_label("Группа разделов")).to_have_value("площадки")
            mobile_label = page.locator('nav a[href="#раздел-funpay"] .название-ссылки')
            expect(mobile_label).to_be_visible()
            expect(mobile_label).to_have_text("FunPay")
            assert mobile_label.bounding_box()["width"] > 10
            assert mobile_label.bounding_box()["height"] > 10
            funpay_link = page.get_by_role("link", name="FunPay", exact=True)
            expect(funpay_link).to_be_visible()
            active_link_is_in_view = funpay_link.evaluate("""link => {
              const linkBounds = link.getBoundingClientRect();
              const menu = link.closest('nav');
              const menuBounds = menu.getBoundingClientRect();
              return linkBounds.left >= menuBounds.left && linkBounds.right <= menuBounds.right;
            }""")
            assert active_link_is_in_view
            page.get_by_label("Группа разделов").select_option("основное")
            expect(page.get_by_role("link", name="Главная", exact=True)).to_be_visible()
            expect(funpay_link).to_be_hidden()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(path=str(tmp_path / "dashboard-navigation-groups-mobile.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("viewport", [
    {"width": 1440, "height": 900},
    {"width": 390, "height": 844},
])
def test_global_navigation_search_filters_and_activates_page(viewport, tmp_path):
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport=viewport)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            page.keyboard.press("Control+k")
            dialog = page.get_by_role("dialog", name="Быстрый переход")
            expect(dialog).to_be_visible()
            search = dialog.get_by_role("searchbox", name="Найти раздел")
            expect(search).to_be_focused()
            search_label = dialog.locator("label[for='поиск-разделов']")
            expect(search_label).to_have_css("position", "absolute")
            assert search_label.bounding_box()["width"] <= 1
            assert search_label.bounding_box()["height"] <= 1
            search.fill("профили steam")
            result = dialog.get_by_role("button", name="Steam и ASF · Профили Steam", exact=True)
            expect(result).to_be_visible()
            expect(dialog.locator("[data-search-result]")).to_have_count(1)

            search.fill("несуществующий раздел")
            expect(dialog.get_by_text("Разделы не найдены.", exact=True)).to_be_visible()
            search.fill("профили steam")
            page.screenshot(
                path=str(screenshot_dir / f"dashboard-navigation-search-{viewport['width']}.png")
            )
            result.click()

            expect(dialog).to_be_hidden()
            expect(page.locator("[data-page='раздел-steam-аккаунты']")).to_be_visible()
            expect(page.locator("nav a[href='#раздел-steam-аккаунты']")).to_have_attribute(
                "aria-current", "page"
            )

            page.keyboard.press("Control+k")
            expect(dialog).to_be_visible()
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()
            if viewport["width"] >= 761:
                page.get_by_role("button", name="Светлая тема", exact=True).click()
                expect(page.locator("html")).to_have_attribute("data-theme", "light")
                page.locator("#открыть-поиск-разделов").click()
                expect(dialog).to_be_visible()
                search.fill("профили steam")
                light_surface = dialog.evaluate("element => getComputedStyle(element).backgroundColor")
                expected_surface = page.locator("html").evaluate("""element => {
                  const probe = document.createElement('span');
                  probe.style.color = getComputedStyle(element).getPropertyValue('--фон-карточки').trim();
                  document.body.append(probe);
                  const color = getComputedStyle(probe).color;
                  probe.remove();
                  return color;
                }""")
                assert light_surface == expected_surface
                page.screenshot(
                    path=str(screenshot_dir / "dashboard-navigation-search-light-1440.png")
                )
                page.get_by_role("button", name="Закрыть поиск").click()
                expect(dialog).to_be_hidden()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_global_navigation_search_supports_arrow_and_enter_keys():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            page.keyboard.press("Control+k")
            dialog = page.get_by_role("dialog", name="Быстрый переход")
            search = dialog.get_by_role("searchbox", name="Найти раздел")
            search.fill("steam")
            results = dialog.locator("[data-search-result]")
            expect(results).to_have_count(7)
            expect(results.filter(has_text="Команды ASF")).to_have_count(1)
            expect(results.filter(has_text="Плагины ASF")).to_have_count(1)
            expect(results.filter(has_text="Фарм ASF")).to_have_count(1)
            first_result = results.nth(0)
            second_result = results.nth(1)

            page.keyboard.press("ArrowDown")
            expect(first_result).to_be_focused()
            page.keyboard.press("ArrowDown")
            expect(second_result).to_be_focused()
            page.keyboard.press("ArrowUp")
            expect(first_result).to_be_focused()
            page.keyboard.press("ArrowUp")
            expect(search).to_be_focused()

            page.keyboard.press("Enter")
            expect(dialog).to_be_hidden()
            expect(page.locator("nav a[href='#раздел-steam']")).to_have_attribute(
                "aria-current", "page"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("viewport", [
    {"width": 1440, "height": 900},
    {"width": 390, "height": 844},
])
def test_first_keyboard_tab_offers_skip_link_to_main_content(viewport):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport=viewport)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            page.keyboard.press("Tab")
            skip_link = page.get_by_role("link", name="К содержимому")
            expect(skip_link).to_be_focused()
            expect(skip_link).to_be_visible()
            page.wait_for_function("""() => {
              const rect = document.querySelector('.пропустить-к-содержимому').getBoundingClientRect();
              return rect.top >= 0 && rect.bottom <= window.innerHeight;
            }""")

            page.keyboard.press("Enter")
            expect(page.locator("#основное-содержимое")).to_be_focused()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_navigation_icons_are_consistent_and_accessible(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("nav[aria-label='Основная навигация']").wait_for(state="visible")

            navigation = page.locator("nav[aria-label='Основная навигация']")
            links = navigation.locator("a")
            count = links.count()
            assert count > 0
            for index in range(count):
                link = links.nth(index)
                name = link.locator(".название-ссылки").inner_text()
                assert link.get_attribute("aria-label") == name
                assert link.get_attribute("title") == name
                icon = link.locator("svg")
                assert icon.get_attribute("viewBox") == "0 0 24 24"
                assert icon.get_attribute("aria-hidden") == "true"
                assert icon.locator("path, circle, rect, line, polyline, polygon").count() > 0

            page.get_by_role("button", name="Свернуть меню").click()
            collapsed = page.evaluate("""() => ({
              state: document.body.dataset.sidebar,
              labels: [...document.querySelectorAll('nav a')].map(link => link.getAttribute('aria-label')),
              namesVisuallyHidden: [...document.querySelectorAll('nav a .название-ссылки')]
                .every(name => getComputedStyle(name).position === 'absolute'
                  && getComputedStyle(name).width === '1px'),
            })""")
            assert collapsed["state"] == "collapsed"
            assert collapsed["labels"] == [
                links.nth(index).locator(".название-ссылки").inner_text() for index in range(count)
            ]
            assert collapsed["namesVisuallyHidden"] is True
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "dashboard-navigation-collapsed.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_asf_status_is_requested_on_click_and_rendered_as_text():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/steam/asf-status", lambda route: (
                requests.append(route.request.post_data_json)
                or route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "сообщение_asf": "DemoPrimary: <img src=x onerror=alert(1)>",
                        "связь_steamid64": "не подтверждена",
                    }, ensure_ascii=False),
                )
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/#steam", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            assert requests == []
            navigation_link(page, "Профили Steam").click()
            page.locator("#загрузить-профили-steam").click()
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#проверить-статус-asf").click()
            expect(page.locator("#статус-asf")).to_contain_text(
                "DemoPrimary: <img src=x onerror=alert(1)>"
            )
            assert requests == [{"профиль": "demo-primary"}]
            assert page.locator("#статус-asf img").count() == 0
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_status_for_previous_profile_is_cleared_on_profile_change():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/steam/asf-status", lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "сообщение_asf": "Состояние только первого профиля",
                    "связь_steamid64": "не подтверждена",
                }, ensure_ascii=False),
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#загрузить-профили-инвентаря-steam").click()
            selector = page.locator("#выбор-профиля-инвентаря-steam")
            selector.select_option("demo-primary")
            page.locator("#проверить-статус-asf").click()
            expect(page.locator("#статус-asf")).to_contain_text("Состояние только первого профиля")

            selector.select_option("demo-secondary")
            expect(page.locator("#статус-asf")).to_contain_text("Статус ASF ещё не запрашивался")
            expect(page.locator("#статус-asf")).not_to_contain_text("первого профиля")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_late_asf_status_for_previous_profile_cannot_replace_new_profile_state():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("""
              const originalFetch = window.fetch.bind(window);
              window.__asfStatusFetchSettled = 0;
              window.fetch = (...args) => {
                const pending = originalFetch(...args);
                if (String(args[0]).includes('/api/steam/asf-status')) {
                  pending.then(
                    () => { window.__asfStatusFetchSettled += 1; },
                    () => { window.__asfStatusFetchSettled += 1; }
                  );
                }
                return pending;
              };
            """)
            page.route("**/api/steam/asf-status", lambda route: pending.append(route))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#загрузить-профили-инвентаря-steam").click()
            selector = page.locator("#выбор-профиля-инвентаря-steam")
            selector.select_option("demo-primary")
            with page.expect_request(lambda request: "/api/steam/asf-status" in request.url):
                page.locator("#проверить-статус-asf").click()
            expect(page.locator("#статус-asf")).to_contain_text("Запрашиваю статус ASF")
            selector.select_option("demo-secondary")
            expect(page.locator("#статус-asf")).to_contain_text("Статус ASF ещё не запрашивался")
            assert len(pending) == 1
            pending[0].fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "сообщение_asf": "Запоздалый ответ первого профиля",
                    "связь_steamid64": "не подтверждена",
                }, ensure_ascii=False),
            )
            page.wait_for_function("window.__asfStatusFetchSettled === 1")
            expect(page.locator("#статус-asf")).not_to_contain_text("Запоздалый")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_status_is_cleared_when_profile_reload_fails():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    account_requests = []

    def account_route(route):
        account_requests.append(route.request.url)
        if len(account_requests) == 1:
            route.continue_()
        else:
            route.fulfill(status=503, content_type="text/plain", body="недоступно")

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/steam/accounts", account_route)
            page.route("**/api/steam/asf-status", lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "сообщение_asf": "Старое состояние ASF",
                    "связь_steamid64": "не подтверждена",
                }, ensure_ascii=False),
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#загрузить-профили-инвентаря-steam").click()
            page.locator("#проверить-статус-asf").click()
            expect(page.locator("#статус-asf")).to_contain_text("Старое состояние ASF")

            page.locator("#загрузить-профили-инвентаря-steam").click()
            expect(page.locator("#статус-загрузки-профилей-инвентаря")).to_contain_text(
                "Список профилей временно недоступен"
            )
            expect(page.locator("#статус-asf")).to_contain_text("Статус ASF ещё не запрашивался")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_process_demo_requires_confirmation_for_each_operation():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-asf-система")
            instance = page.locator("#экземпляр-процесса-asf")
            action = page.locator("#действие-процесса-asf")
            prepare = page.locator("#подготовить-операцию-asf")
            confirm = page.locator("#подтвердить-операцию-asf")
            result = page.locator("#итог-операции-asf")
            expect(confirm).to_be_disabled()
            expect(instance.locator("option")).to_have_count(2)
            expect(instance).to_contain_text("Основной экземпляр")
            expect(instance).to_contain_text("Резервный экземпляр")

            instance.select_option("demo-primary")
            for operation in ("start", "restart"):
                action.select_option(operation)
                prepare.click()
                expect(result).to_contain_text("ДЕМО: Основной экземпляр")
                confirm.click()
                expect(result).to_contain_text("Демо: процесс ASF обнаружен.")
                expect(result).to_contain_text("Готовность ASF и IPC не проверялись.")
                expect(confirm).to_be_disabled()

            instance.select_option("demo-reserve")
            action.select_option("start")
            prepare.click()
            expect(result).to_contain_text("ДЕМО: Резервный экземпляр")
            confirm.click()
            expect(result).to_contain_text("Демо: процесс ASF обнаружен.")
            expect(result).to_contain_text("Готовность ASF и IPC не проверялись.")

            instance.select_option("demo-primary")
            action.select_option("stop")
            prepare.click()
            expect(result).to_contain_text("ДЕМО: Основной экземпляр")
            confirm.click()
            expect(result).to_contain_text("Демо: процесс ASF остановлен.")
            expect(result).to_contain_text("Готовность ASF и IPC не проверялись.")

            instance.select_option("demo-reserve")
            action.select_option("start")
            prepare.click()
            expect(result).to_contain_text("Действие недоступно для текущего состояния")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_installations_demo_checks_only_after_click():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            page.on("request", lambda request: requests.append(request.url))
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-asf-система")
            runtime_help = page.locator("#справка-dotnet-asf")
            expect(runtime_help).to_contain_text("общий пакет Generic требует установленный .NET 11.0")
            expect(runtime_help).to_contain_text("Windows-пакет включает runtime")
            expect(runtime_help).to_contain_text("не запускает ASF")
            expect(page.locator("#сводка-установок-asf")).to_contain_text("ещё не выполнялась")
            assert not any("/api/system/asf-installations" in url for url in requests)
            assert not any("/api/system/dotnet-runtime" in url for url in requests)
            page.locator("#каталог-установки-asf").fill(r"C:\synthetic-asf-directory")
            page.locator("#проверить-установки-asf").click()
            result = page.locator("#список-установок-asf")
            expect(result).to_contain_text("Демонстрационная установка · версия файла 7.0.1.0 · остановлен")
            expect(result).not_to_contain_text("synthetic-asf-directory")
            assert not any("/api/system/asf-update-preview" in url for url in requests)
            page.locator("#предпросмотр-обновления-asf").click()
            preview = page.locator("#сводка-обновления-asf")
            expect(preview).to_contain_text("Установленная версия новее стабильной")
            expect(preview).to_contain_text("ASF-win-x64.zip")
            expect(preview).to_contain_text("7.0.0.11")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_farming_page_shares_selected_profile_without_automatic_asf_request():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            page.on("request", lambda request: requests.append(request.url))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Фарм ASF").click(timeout=3000)
            farm = page.locator('[data-page="раздел-steam-фарм"]')
            expect(farm).to_be_visible()
            button = farm.locator("#проверить-фарм-asf")
            expect(button).to_be_disabled()
            farm.locator("#загрузить-профили-инвентаря-steam").click()
            farm.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
            assert not any("/api/steam/asf-instance?" in url for url in requests)
            farm.locator("#проверить-экземпляр-asf").click()
            expect(farm.locator("#состояние-экземпляра-asf")).to_contain_text(
                "Демо: пример ответа IPC · версия ASF 7.0.1.0 · проверено в"
            )
            farm.locator("#выбор-профиля-инвентаря-steam").select_option("demo-primary")
            expect(farm.locator("#состояние-экземпляра-asf")).to_contain_text("ещё не проверялся")
            farm.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
            expect(page.locator("#снять-снимок-инвентаря-steam")).to_be_hidden()
            assert not any(url.endswith("/api/steam/asf-farming-status") for url in requests)
            button.click()
            expect(farm.locator("#состояние-фарма-asf")).to_contain_text("Демо режим")
            expect(farm.locator("#состояние-фарма-asf")).to_contain_text("Демонстрационная игра (App ID 440)")
            navigation_link(page, "Инвентарь Steam").click()
            expect(page.locator("#выбор-профиля-инвентаря-steam")).to_have_value("demo-secondary")
            expect(page.locator("#снять-снимок-инвентаря-steam")).to_be_visible()
            assert sum(url.endswith("/api/steam/asf-farming-status") for url in requests) == 1
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_profile_change_clears_identity_farming_and_inventory_snapshots():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#загрузить-профили-инвентаря-steam").click()
            selector = page.locator("#выбор-профиля-инвентаря-steam")
            selector.select_option("demo-primary")
            page.locator("#проверить-привязку-steamid-asf").click()
            page.locator("#проверить-фарм-asf").click()
            page.locator("#снять-снимок-инвентаря-steam").click()
            expect(page.locator("#статус-привязки-steam-asf")).to_contain_text("Демо режим")
            expect(page.locator("#состояние-фарма-asf")).to_contain_text("Демо режим")
            expect(page.locator("#статус-инвентаря-steam")).to_contain_text("Профиль ASF")
            expect(page.locator("#строки-наборов-asf li")).to_have_text(["ДЕМО: набор: 2"])

            selector.select_option("demo-secondary")
            expect(page.locator("#статус-привязки-steam-asf")).to_contain_text("ещё не проверялась")
            expect(page.locator("#состояние-фарма-asf")).to_contain_text("ещё не запрашивалось")
            expect(page.locator("#статус-инвентаря-steam")).to_contain_text("ещё не запрашивался")
            expect(page.locator("#строки-инвентаря-steam tr")).to_have_count(0)
            expect(page.locator("#строки-наборов-asf li")).to_have_count(0)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("endpoint,button,status,reset_text", [
    ("/api/steam/asf-identity-check", "#проверить-привязку-steamid-asf",
     "#статус-привязки-steam-asf", "ещё не проверялась"),
    ("/api/steam/asf-farming-status", "#проверить-фарм-asf",
     "#состояние-фарма-asf", "ещё не запрашивалось"),
    ("/api/steam/inventory", "#снять-снимок-инвентаря-steam",
     "#статус-инвентаря-steam", "ещё не запрашивался"),
])
def test_late_steam_profile_response_does_not_restore_old_snapshot(
    endpoint, button, status, reset_text,
):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script(f"""
              const originalFetch = window.fetch.bind(window);
              window.__profileFetchSettled = 0;
              window.fetch = (...args) => {{
                const request = originalFetch(...args);
                if (String(args[0]).includes({json.dumps(endpoint)})) {{
                  request.then(
                    () => {{ window.__profileFetchSettled += 1; }},
                    () => {{ window.__profileFetchSettled += 1; }}
                  );
                }}
                return request;
              }};
            """)
            page.route(f"**{endpoint}", lambda route: pending.append(route))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#загрузить-профили-инвентаря-steam").click()
            selector = page.locator("#выбор-профиля-инвентаря-steam")
            selector.select_option("demo-primary")
            with page.expect_request(lambda request: endpoint in request.url):
                page.locator(button).click()
            assert len(pending) == 1
            selector.select_option("demo-secondary")
            expect(page.locator(status)).to_contain_text(reset_text)
            pending[0].continue_()
            page.wait_for_function("() => window.__profileFetchSettled === 1")
            expect(page.locator(status)).to_contain_text(reset_text)
            if endpoint == "/api/steam/inventory":
                expect(page.locator("#строки-инвентаря-steam tr")).to_have_count(0)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("endpoint,button,status,first_data,second_data,new_text,old_text", [
    (
        "/api/steam/asf-identity-check", "#проверить-привязку-steamid-asf",
        "#статус-привязки-steam-asf",
        {"подключено": False, "состояние": "не_подключен", "совпадает": None},
        {"подключено": False, "состояние": "демо", "совпадает": None},
        "Демо режим", "Профиль ASF не подключён",
    ),
    (
        "/api/steam/asf-farming-status", "#проверить-фарм-asf",
        "#состояние-фарма-asf",
        {"профиль_asf": "DemoPrimary", "подключено": True, "состояние_фарма": "активен",
         "игр_сейчас": 1, "игр_в_очереди": 2},
        {"профиль_asf": "DemoPrimary", "подключено": False, "состояние_фарма": "демо",
         "игр_сейчас": 0, "игр_в_очереди": 0},
        "Демо режим", "Фарм активен",
    ),
    (
        "/api/steam/inventory", "#снять-снимок-инвентаря-steam",
        "#статус-инвентаря-steam",
        {"профиль": "demo-primary", "профиль_asf": "DemoPrimary", "связь_steamid64": "не подтверждена",
         "карточки": [], "количество_карточек": 0},
        {"профиль": "demo-primary", "профиль_asf": "DemoPrimary", "связь_steamid64": "не подтверждена",
         "карточки": [{"игра": "Демо", "карточка": "Карта", "количество": 1}], "количество_карточек": 1},
        "Карточек: 1.", "Карточек: 0.",
    ),
])
def test_older_same_profile_response_cannot_replace_newer_snapshot(
    endpoint, button, status, first_data, second_data, new_text, old_text,
):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = []
    requests = []

    def request_route(route):
        requests.append(route.request.url)
        if len(requests) == 1:
            pending.append(route)
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(second_data, ensure_ascii=False))

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script(f"""
              const originalFetch = window.fetch.bind(window);
              window.__sameProfileFetchSettled = 0;
              window.fetch = (...args) => {{
                const request = originalFetch(...args);
                if (String(args[0]).includes({json.dumps(endpoint)})) {{
                  request.then(
                    () => {{ window.__sameProfileFetchSettled += 1; }},
                    () => {{ window.__sameProfileFetchSettled += 1; }}
                  );
                }}
                return request;
              }};
            """)
            page.route(f"**{endpoint}", request_route)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#загрузить-профили-инвентаря-steam").click()
            page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-primary")
            with page.expect_request(lambda request: endpoint in request.url):
                page.locator(button).click()
            with page.expect_response(lambda response: endpoint in response.url):
                page.locator(button).click()
            expect(page.locator(status)).to_contain_text(new_text)
            assert len(pending) == 1
            pending[0].fulfill(status=200, content_type="application/json",
                               body=json.dumps(first_data, ensure_ascii=False))
            page.wait_for_function("window.__sameProfileFetchSettled === 2")
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(page.locator(status)).to_contain_text(new_text)
            expect(page.locator(status)).not_to_contain_text(old_text)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_inventory_page_has_explicit_read_only_inventory_action():
    assert 'data-page="раздел-steam-инвентарь"' in _HTML
    assert 'id="снять-снимок-инвентаря-steam"' in _HTML
    assert "Снимок не изменяет общий склад" in _HTML
    assert "ответ ASF сам по себе не подтверждает личность аккаунта" in _HTML


def test_asf_system_diagnostics_have_a_separate_navigation_page(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Система ASF").click()
            system_page = page.locator('[data-page="раздел-steam-asf-система"]')
            expect(system_page).to_be_visible()
            for control in (
                "#проверить-установки-asf", "#предпросмотр-обновления-asf",
                "#подготовить-операцию-asf", "#проверить-dotnet-asf", "#проверить-журнал-asf",
            ):
                expect(system_page.locator(control)).to_be_attached()
            inventory_page = page.locator('[data-page="раздел-steam-инвентарь"]')
            for control in (
                "#проверить-установки-asf", "#проверить-dotnet-asf", "#проверить-журнал-asf",
            ):
                assert inventory_page.locator(control).count() == 0
            expect(page.locator("#сводка-установок-asf")).to_have_text("Проверка ещё не выполнялась.")
            page.set_viewport_size({"width": 1707, "height": 960})
            layout = page.evaluate("""() => ({
              viewport: document.documentElement.clientWidth,
              document: document.documentElement.scrollWidth,
              main: document.querySelector('[data-page="раздел-steam-asf-система"]').getBoundingClientRect().right,
            })""")
            assert layout["document"] <= layout["viewport"]
            assert layout["main"] <= layout["viewport"]
            screenshot_root = (
                Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                if os.environ.get("DASHBOARD_SCREENSHOT_DIR") else tmp_path
            )
            screenshot_dir = screenshot_root / "asf-system-1707x960"
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            screenshot_path = screenshot_dir / "asf-system-1707x960.png"
            page.screenshot(path=str(screenshot_path), full_page=True)
            if not os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                assert screenshot_path.is_relative_to(tmp_path)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_farming_status_is_requested_on_click_and_updates_profile_summary(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.route("**/api/steam/asf-farming-status", lambda route: (
                requests.append(route.request.post_data_json)
                or route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "профиль_asf": "DemoSecondary",
                        "подключено": True,
                        "состояние_фарма": "активен",
                        "игр_сейчас": 1,
                        "игр_в_очереди": 2,
                    }, ensure_ascii=False),
                )
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/#steam", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            expect(page.locator("#сообщение")).to_have_text("Снимок состояния обновлён.")
            assert requests == []
            navigation_link(page, "Профили Steam").click()
            page.get_by_role("button", name="Загрузить профили").click()
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
            button_layout = page.locator(".профили-действия .профили-кнопки")
            desktop_columns = button_layout.evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            )
            assert desktop_columns == 2
            button_rows = button_layout.locator("button").evaluate_all(
                "buttons => buttons.map(button => Math.round(button.getBoundingClientRect().top))"
            )
            assert button_rows[0] == button_rows[1]
            assert button_rows[2] == button_rows[3]
            assert button_rows[0] < button_rows[2]
            button = page.get_by_role("button", name="Проверить состояние фарма")
            expect(button).to_be_enabled()
            assert requests == []
            button.click()
            expect(page.locator("#состояние-фарма-asf")).to_contain_text(
                "Фарм активен · игр сейчас: 1 · в очереди: 2"
            )
            expect(page.locator("#статус-asf")).to_contain_text("Статус ASF ещё не запрашивался.")
            expect(page.locator("#строки-профилей-steam tr:nth-child(2) td[data-label='Фарм и уровень']"))\
                .to_have_text("Фарм активен · игр сейчас: 1 · в очереди: 2 · уровень не получен")
            assert requests == [{"профиль": "demo-secondary"}]
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "dashboard-asf-farming-readonly.png"), full_page=True)
            navigation_link(page, "Профили Steam").click()
            page.screenshot(path=str(screenshot_dir / "dashboard-asf-profile-farming-status.png"), full_page=True)
            mobile_page = browser.new_page(viewport={"width": 390, "height": 844})
            mobile_page.goto(f"http://127.0.0.1:{server.server_port}/#steam", wait_until="domcontentloaded")
            mobile_page.locator("#сводка").wait_for(state="visible")
            mobile_page.get_by_label("Группа разделов").select_option("steam-asf")
            navigation_link(mobile_page, "Профили Steam").click()
            mobile_page.get_by_role("button", name="Загрузить профили").click()
            navigation_link(mobile_page, "Инвентарь Steam").click()
            mobile_page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
            expect(mobile_page.get_by_role("button", name="Проверить состояние фарма")).to_be_enabled()
            mobile_columns = mobile_page.locator(".профили-действия .профили-кнопки").evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            )
            assert mobile_columns == 1
            assert mobile_page.locator(".страница[data-page='раздел-steam-инвентарь']").evaluate(
                "element => element.scrollWidth <= element.clientWidth"
            )
            mobile_page.screenshot(
                path=str(screenshot_dir / "dashboard-asf-farming-readonly-mobile.png"),
                full_page=True,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_runtime_and_log_diagnostics_are_checked_only_on_click(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("request", lambda request: requests.append((request.method, request.url)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Система ASF").click()
            system_page = page.locator('[data-page="раздел-steam-asf-система"]')
            expect(system_page).to_be_visible()
            assert system_page.evaluate(
                "element => getComputedStyle(element.querySelector('.сетка-системы-asf')).gridTemplateColumns.split(' ').length"
            ) == 2
            expect(page.locator("#состояние-dotnet-asf")).to_have_text(
                "Среда .NET ещё не проверялась."
            )
            expect(page.locator("#сводка-журнала-asf")).to_have_text(
                "Журнал ASF ещё не проверялся."
            )
            assert not any("/api/system/dotnet-runtime" in url for _method, url in requests)
            assert not any("/api/system/asf-log-diagnostics" in url for _method, url in requests)

            button = page.get_by_role("button", name="Проверить .NET 11.0")
            button.click()
            expect(page.locator("#состояние-dotnet-asf")).to_contain_text(
                "Демо: пример установленного .NET — 11.0.0"
            )
            expect(page.locator("#состояние-dotnet-asf")).to_contain_text("ASP.NET Core — 11.0.0")
            expect(page.locator("#состояние-dotnet-asf")).to_contain_text(
                "Система пользователя не сканировалась"
            )
            runtime_requests = [
                (method, url) for method, url in requests
                if "/api/system/dotnet-runtime" in url
            ]
            assert len(runtime_requests) == 1
            assert runtime_requests[0][0] == "GET"

            page.get_by_role("button", name="Проверить последний журнал ASF").click()
            expect(page.locator("#сводка-журнала-asf")).to_have_text(
                "В демо режиме системные файлы не читаются; проверка журнала недоступна."
            )
            log_requests = [
                (method, url) for method, url in requests
                if "/api/system/asf-log-diagnostics" in url
            ]
            assert len(log_requests) == 1
            assert log_requests[0][0] == "GET"
            assert "TypeLoadException" not in page.locator("body").inner_text()
            assert "private-secret" not in page.locator("body").inner_text()
            assert page.locator("body").evaluate(
                "element => element.scrollWidth <= document.documentElement.clientWidth"
            )
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "asf-dotnet-runtime-desktop.png"), full_page=True)

            mobile_page = browser.new_page(viewport={"width": 390, "height": 844})
            mobile_page.goto(
                f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded",
            )
            mobile_page.locator("#сводка").wait_for(state="visible")
            mobile_page.get_by_label("Группа разделов").select_option("steam-asf")
            navigation_link(mobile_page, "Система ASF").click()
            mobile_system = mobile_page.locator('[data-page="раздел-steam-asf-система"]')
            expect(mobile_system).to_be_visible()
            assert mobile_system.evaluate(
                "element => getComputedStyle(element.querySelector('.сетка-системы-asf')).gridTemplateColumns.split(' ').length"
            ) == 1
            mobile_page.get_by_role("button", name="Проверить .NET 11.0").click()
            expect(mobile_page.locator("#состояние-dotnet-asf")).to_contain_text(
                "Система пользователя не сканировалась"
            )
            assert mobile_page.locator("body").evaluate(
                "element => element.scrollWidth <= document.documentElement.clientWidth"
            )
            mobile_page.get_by_role("button", name="Проверить последний журнал ASF").click()
            expect(mobile_page.locator("#сводка-журнала-asf")).to_contain_text(
                "системные файлы не читаются"
            )
            assert mobile_page.locator("body").evaluate(
                "element => element.scrollWidth <= document.documentElement.clientWidth"
            )
            mobile_page.screenshot(
                path=str(screenshot_dir / "asf-dotnet-runtime-mobile.png"), full_page=True,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    ("state", "plugin", "stage", "summary"),
    [
        ("ошибка_загрузки_типов", "FreePackages", "Инициализация плагинов", "ошибка загрузки типов при инициализации плагинов"),
        ("интерфейс_ibotcommand2_недоступен", "ASFEnhance", "Инициализация плагинов", "недоступный интерфейс IBotCommand2"),
        ("инициализация_глобальной_базы", None, "Инициализация базы ASF", "не доказывает, что запуск продолжается"),
    ],
)
def test_local_asf_log_diagnostics_shows_only_allowlisted_summary(state, plugin, stage, summary):
    from system_status import собрать_снимок

    token = "asf-log-local-browser-test-token-00001"
    provider_payload = {
        "состояние": state,
        "изменен": "2026-12-09T12:00:00Z",
        "версия_asf": "7.0.1.0",
        "этап": stage,
        "ошибки": ["TypeLoadException"] if plugin else [],
        "плагины": [plugin] if plugin else [],
        "сводка": "private-token SteamID64 76561198000000000 raw-log-line",
    }
    server = создать_сервер(
        lambda: собрать_снимок([]),
        token,
        поставщик_сводки_журнала_asf=lambda: provider_payload,
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("request", lambda request: requests.append((request.method, request.url)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            assert not any("/api/system/asf-log-diagnostics" in url for _method, url in requests)

            navigation_link(page, "Система ASF").click()
            page.get_by_role("button", name="Проверить последний журнал ASF").click()
            expect(page.locator("#сводка-журнала-asf")).to_contain_text(summary)
            expect(page.locator("#сводка-журнала-asf")).to_contain_text(
                "Журнал устарел — это не отражает текущее состояние ASF."
            )
            if plugin:
                expect(page.locator("#сводка-журнала-asf")).to_contain_text("TypeLoadException")
                expect(page.locator("#сводка-журнала-asf")).to_contain_text(plugin)
            expect(page.locator("#сводка-журнала-asf")).to_contain_text("Версия ASF в журнале: 7.0.1.0")
            expect(page.locator("#сводка-журнала-asf")).to_contain_text(
                "Время изменения файла:"
            )
            visible_text = page.locator("body").inner_text()
            assert "private-token" not in visible_text
            assert "76561198000000000" not in visible_text
            assert "raw-log-line" not in visible_text
            log_requests = [
                (method, url) for method, url in requests
                if "/api/system/asf-log-diagnostics" in url
            ]
            assert len(log_requests) == 1
            assert log_requests[0][0] == "GET"
            provider_payload.update(
                состояние="dotnet_не_найден", этап="Запуск среды .NET", ошибки=[], плагины=[], версия_asf=None,
            )
            page.get_by_role("button", name="Проверить последний журнал ASF").click()
            expect(page.locator("#сводка-журнала-asf")).to_contain_text("отсутствии совместимой среды .NET")
            expect(page.locator("#сводка-журнала-asf")).to_contain_text("Запуск среды .NET")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_plugins_page_queries_only_on_click_and_renders_plugin_names_as_text():
    from system_status import собрать_снимок

    token = "asf-plugins-browser-test-token-00000001"
    requested_plugins = []
    server = создать_сервер(
        lambda: собрать_снимок([]),
        token,
        поставщик_аккаунтов_steam=lambda: {
            "accounts": {"primary": {
                "display_name": "Основной",
                "steam_id": "76561198000000001",
                "asf_bot": "PrimaryBot",
                "asf_ipc_scope": "shared",
            }},
        },
        поставщик_плагинов_asf=lambda profile: (
            requested_plugins.append(profile)
            or [{"название": "ASFEnhance", "версия": "1.2.3"}]
        ),
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("request", lambda request: requests.append((request.method, request.url)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            assert not any("/api/steam/asf-plugins" in url for _method, url in requests)

            navigation_link(page, "Плагины ASF").click()
            assert requested_plugins == []
            page.get_by_role("button", name="Загрузить профили ASF").click()
            page.locator("#выбор-профиля-плагинов-asf").select_option("primary")
            assert requested_plugins == []

            page.get_by_role("button", name="Загрузить список плагинов").click()
            expect(page.locator("#строки-плагинов-asf tr")).to_have_count(1)
            expect(page.locator("#статус-плагинов-asf")).to_contain_text("Показано плагинов: 1")
            assert page.locator("#строки-плагинов-asf img").count() == 0
            assert "ASFEnhance" in page.locator("#строки-плагинов-asf").inner_text()
            plugin_requests = [
                (method, url) for method, url in requests
                if "/api/steam/asf-plugins" in url
            ]
            assert len(plugin_requests) == 1
            assert plugin_requests[0][0] == "GET"
            assert "profile=primary" in plugin_requests[0][1]
            assert requested_plugins == ["primary"]
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.locator("body").evaluate(
                "element => element.scrollWidth <= document.documentElement.clientWidth"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_asf_plugins_page_shows_synthetic_list_after_explicit_click():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("request", lambda request: requests.append((request.method, request.url)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            assert not any("/api/steam/asf-plugins" in url for _method, url in requests)

            navigation_link(page, "Плагины ASF").click()
            page.get_by_role("button", name="Загрузить профили ASF").click()
            page.locator("#выбор-профиля-плагинов-asf").select_option("demo-primary")
            assert not any("/api/steam/asf-plugins" in url for _method, url in requests)
            page.get_by_role("button", name="Загрузить список плагинов").click()
            expect(page.locator("#строки-плагинов-asf tr")).to_have_count(4)
            expect(page.locator("#статус-плагинов-asf")).to_contain_text(
                "Демо · синтетический список"
            )
            expect(page.locator("#строки-плагинов-asf")).to_contain_text("ДЕМО ASFEnhance")
            plugin_requests = [
                (method, url) for method, url in requests
                if "/api/steam/asf-plugins" in url
            ]
            assert len(plugin_requests) == 1
            assert plugin_requests[0][0] == "GET"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_plugin_candidate_guide_is_static_and_separate_from_installed_plugins():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("request", lambda request: requests.append((request.method, request.url)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Плагины ASF").click()

            guide = page.locator("#сравнение-плагинов-asf")
            expect(guide).to_be_visible()
            expect(guide).to_contain_text("справка, не список установки")
            candidates = guide.locator(".карточка-кандидата-asf")
            assert candidates.count() == 3
            expect(candidates.nth(0)).to_contain_text("Загрузка: успешно")
            expect(candidates.nth(1)).to_contain_text("Совместимость: нет")
            expect(candidates.nth(2)).to_contain_text("3.0.0.7: предварительный выпуск")
            for candidate in candidates.all():
                details = candidate.locator("details")
                expect(details).to_have_count(1)
                expect(details.locator("summary")).to_be_visible()
                expect(details.locator("div")).to_be_hidden()
            expect(guide.locator("#кандидат-freepackages")).to_contain_text(
                "freepackages", ignore_case=True
            )
            expect(guide.locator("#кандидат-freepackages")).to_contain_text("queuestatus")
            expect(guide.locator("#кандидат-freepackages")).to_contain_text(
                "чтение очереди выбранного ASF-бота"
            )
            expect(guide.locator("#кандидат-asffreegames")).to_contain_text(
                "Совместимость: нет"
            )
            enhance = guide.locator("#кандидат-asfenhance")
            expect(enhance).to_contain_text("ASFEnhance 3.0.0.7: предварительный выпуск")
            expect(enhance).to_contain_text("18 декабря 2026")
            expect(enhance).to_contain_text("Автор не указал совместимую версию ASF")
            expect(enhance).to_contain_text("не проверялся в изоляции и не устанавливался")
            expect(enhance).to_contain_text("ASFEnhance 3.0.0.6")
            expect(enhance).to_contain_text("ASF 7.0.1.0 под .NET 11.0.0")
            expect(enhance).to_contain_text("только lite-версия без IPC")
            expect(enhance).to_contain_text("Журнал не подтверждает текущее состояние ASF")
            expect(enhance).to_contain_text("GNU AGPL-3.0")
            expect(enhance).to_contain_text("не заменяет файлы ASF автоматически")
            enhance_details = enhance.locator("details")
            enhance_details.locator("summary").click()
            expect(enhance_details.locator("div")).to_be_visible()
            enhance_details.locator("summary").click()
            assert guide.get_by_role("button").count() == 0
            links = guide.locator("a[href^='https://github.com/chr233/ASFEnhance']")
            assert links.count() == 3
            assert links.nth(0).get_attribute("href") == (
                "https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.7"
            )
            assert links.nth(1).get_attribute("href") == (
                "https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.6"
            )
            assert links.nth(2).get_attribute("href") == "https://github.com/chr233/ASFEnhance"
            assert guide.locator("a[href*='/download/3.0.0.7/']").count() == 0
            guide_width = guide.evaluate("element => element.getBoundingClientRect().width")
            enhance_width = enhance.evaluate("element => element.getBoundingClientRect().width")
            assert enhance_width >= guide_width * 0.95
            assert not any("/api/steam/asf-plugins" in url for _method, url in requests)

            page.set_viewport_size({"width": 390, "height": 844})
            assert page.locator("body").evaluate(
                "element => element.scrollWidth <= document.documentElement.clientWidth"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_plugins_profile_change_clears_and_discards_late_responses():
    from system_status import собрать_снимок

    token = "asf-plugin-profile-race-token-000001"
    profiles = {
        "accounts": {
            name: {
                "display_name": name.title(),
                "steam_id": steam_id,
                "asf_bot": bot,
                "asf_ipc_scope": "shared",
            }
            for name, steam_id, bot in (
                ("primary", "76561198000000001", "PrimaryBot"),
                ("secondary", "76561198000000002", "SecondaryBot"),
            )
        },
    }
    server = создать_сервер(
        lambda: собрать_снимок([]),
        token,
        поставщик_аккаунтов_steam=lambda: profiles,
        поставщик_плагинов_asf=lambda _profile: [],
        порт=0,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    routed_profiles = []
    pending = []

    def fulfill(route, plugin_name):
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "режим": "local_read_only",
                "только_чтение": True,
                "плагины": [{"название": plugin_name, "версия": "1.0"}],
            }, ensure_ascii=False),
        )

    def plugin_route(route):
        profile = route.request.url.split("profile=", 1)[1]
        routed_profiles.append(profile)
        if len(routed_profiles) in {2, 4}:
            pending.append(route)
            return
        fulfill(route, "Plugin B" if profile == "secondary" else "Plugin A")

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("""
              const originalFetch = window.fetch.bind(window);
              window.__asfPluginFetchSettled = 0;
              window.fetch = (...args) => {
                const isAsfPlugins = String(args[0]).includes('/api/steam/asf-plugins');
                const pending = originalFetch(...args);
                if (isAsfPlugins) {
                  pending.then(
                    () => { window.__asfPluginFetchSettled += 1; },
                    () => { window.__asfPluginFetchSettled += 1; }
                  );
                }
                return pending;
              };
            """)
            page.route("**/api/steam/asf-plugins*", plugin_route)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Плагины ASF").click()
            page.get_by_role("button", name="Загрузить профили ASF").click()
            selector = page.locator("#выбор-профиля-плагинов-asf")
            selector.select_option("primary")

            with page.expect_response(lambda response: "/api/steam/asf-plugins" in response.url):
                page.get_by_role("button", name="Загрузить список плагинов").click()
            expect(page.locator("#строки-плагинов-asf")).to_contain_text("Plugin A")

            selector.select_option("secondary")
            expect(page.locator("#строки-плагинов-asf tr")).to_have_count(0)
            expect(page.locator("#статус-плагинов-asf")).to_contain_text("Профиль изменён")

            selector.select_option("primary")
            with page.expect_request(lambda request: "/api/steam/asf-plugins" in request.url):
                page.get_by_role("button", name="Загрузить список плагинов").click()
            assert routed_profiles == ["primary", "primary"]
            assert len(pending) == 1
            selector.select_option("secondary")
            expect(page.locator("#строки-плагинов-asf tr")).to_have_count(0)
            with page.expect_response(lambda response: "profile=primary" in response.url):
                fulfill(pending.pop(), "Старый Plugin A")
            expect(page.locator("#строки-плагинов-asf tr")).to_have_count(0)
            expect(page.locator("#статус-плагинов-asf")).to_contain_text("Профиль изменён")

            with page.expect_response(lambda response: "profile=secondary" in response.url):
                page.get_by_role("button", name="Загрузить список плагинов").click()
            expect(page.locator("#строки-плагинов-asf")).to_contain_text("Plugin B")
            assert "Старый Plugin A" not in page.locator("#строки-плагинов-asf").inner_text()

            selector.select_option("primary")
            with page.expect_request(lambda request: "/api/steam/asf-plugins" in request.url):
                page.get_by_role("button", name="Загрузить список плагинов").click()
            assert routed_profiles == ["primary", "primary", "secondary", "primary"]
            assert len(pending) == 1
            selector.select_option("secondary")
            expect(page.locator("#статус-плагинов-asf")).to_contain_text("Профиль изменён")
            settled_before_failure = page.evaluate("window.__asfPluginFetchSettled")
            pending.pop().abort("failed")
            page.wait_for_function(
                "previous => window.__asfPluginFetchSettled > previous",
                arg=settled_before_failure,
            )
            page.evaluate("() => new Promise(resolve => setTimeout(resolve, 0))")
            expect(page.locator("#статус-плагинов-asf")).to_contain_text("Профиль изменён")
            expect(page.locator("#строки-плагинов-asf tr")).to_have_count(0)
            assert routed_profiles == ["primary", "primary", "secondary", "primary"]
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_plugin_profiles_failure_is_explained_on_plugins_page():
    from system_status import собрать_снимок

    token = "asf-plugin-profile-error-token-0001"
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/steam/accounts", lambda route: route.fulfill(
                status=401, content_type="text/plain", body="unauthorized",
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Плагины ASF").click()
            page.get_by_role("button", name="Загрузить профили ASF").click()
            expect(page.locator("#статус-плагинов-asf")).to_contain_text("Токен не принят")
            expect(page.get_by_role("button", name="Загрузить список плагинов")).to_be_disabled()
            expect(page.locator("#строки-плагинов-asf tr")).to_have_count(0)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_asf_plugin_names_are_rendered_as_text_even_for_untrusted_response():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/api/steam/asf-plugins*", lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "режим": "demo",
                    "только_чтение": True,
                    "плагины": [{
                        "название": "<img src=x onerror=alert(1)>",
                        "версия": "1.2.3",
                    }],
                }, ensure_ascii=False),
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Плагины ASF").click()
            page.get_by_role("button", name="Загрузить профили ASF").click()
            page.locator("#выбор-профиля-плагинов-asf").select_option("demo-primary")
            page.get_by_role("button", name="Загрузить список плагинов").click()
            expect(page.locator("#строки-плагинов-asf")).to_contain_text(
                "<img src=x onerror=alert(1)>"
            )
            assert page.locator("#строки-плагинов-asf img").count() == 0
            assert errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_identity_check_is_explicit_and_never_exposes_remote_account_id():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            browser_errors = []
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.route("**/api/steam/asf-identity-check", lambda route: (
                requests.append(route.request.post_data_json)
                or route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "состояние": "демо",
                        "подключено": False,
                        "совпадает": None,
                    }, ensure_ascii=False),
                )
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/#steam", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            assert requests == []
            navigation_link(page, "Профили Steam").click()
            page.get_by_role("button", name="Загрузить профили").click()
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
            button = page.get_by_role("button", name="Проверить SteamID64")
            expect(button).to_be_enabled()
            assert requests == []
            button.click()
            expect(page.locator("#статус-привязки-steam-asf")).to_contain_text(
                "Демо режим: реальная привязка не проверялась."
            )
            expect(page.locator("#строки-профилей-steam tr:nth-child(2) td:last-child")).to_have_text(
                "Демо: привязка не проверялась"
            )
            expect(page.locator("#строки-профилей-steam tr:first-child td:last-child")).to_have_text(
                "Связь не проверена"
            )
            assert requests == [{"профиль": "demo-secondary"}], browser_errors
            assert "76561198000000001" not in page.locator("#статус-привязки-steam-asf").inner_text()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_steam_inventory_is_synthetic_and_requested_only_on_click(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            inventory_requests = []
            page.on("request", lambda request: inventory_requests.append(request.url)
                    if request.url.endswith("/api/steam/inventory") else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            expect(page.locator("#статус-профилей-steam")).to_have_text("Список не загружен.")
            assert inventory_requests == []
            navigation_link(page, "Профили Steam").click()
            page.get_by_role("button", name="Загрузить профили").click()
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-primary")
            expect(page.locator("#статус-профилей-steam")).to_contain_text("Показано профилей: 2")
            expect(page.locator("#снять-снимок-инвентаря-steam")).to_be_enabled()
            account_inventory = page.locator(
                "tr[data-profile-key='demo-primary'] td[data-label='Инвентарь']"
            )
            expect(account_inventory).to_contain_text("Не загружен")
            assert inventory_requests == []
            page.get_by_role("button", name="Снимок инвентаря (только чтение)").click()
            expect(page.locator("#статус-инвентаря-steam")).to_contain_text("Связь со SteamID64 не подтверждена")
            expect(page.locator("#строки-инвентаря-steam")).to_contain_text("ДЕМО: Trading Card")
            expect(account_inventory).to_contain_text("Карточек в снимке: 2")
            expect(account_inventory).to_contain_text("SteamID64 не подтверждён")
            expect(account_inventory).to_contain_text("Резервов в ядре: 1")
            expect(page.locator("#строки-наборов-asf li")).to_have_text(["ДЕМО: набор: 2"])
            account_sync = page.locator(
                "tr[data-profile-key='demo-primary'] td[data-label='Синхронизация и ошибки']"
            )
            expect(account_sync).to_contain_text("Снимок получен:")
            expect(account_sync).to_contain_text("ошибки отдельно не проверялись")
            expect(account_sync).not_to_contain_text("Нет снимка")
            navigation_link(page, "Профили Steam").click()
            expect(page.locator("#состояние-инвентаря-профилей-steam")).to_have_text(
                "Карточек в последнем снимке: 2"
            )
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "steam-inventory-profile-summary.png"), full_page=True)
            navigation_link(page, "Инвентарь Steam").click()
            page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
            expect(page.locator("#статус-инвентаря-steam")).to_contain_text("ещё не запрашивался")
            expect(account_inventory).to_contain_text("Карточек в снимке: 2")
            expect(account_sync).to_contain_text("Снимок получен:")
            expect(page.locator(
                "tr[data-profile-key='demo-secondary'] td[data-label='Инвентарь']"
            )).to_contain_text("Не загружен")
            assert len(inventory_requests) == 1
            page.route("**/api/steam/inventory", lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "профиль_asf": "DemoSecondary",
                    "связь_steamid64": "не подтверждена",
                    "карточки": [],
                    "количество_карточек": -1,
                }, ensure_ascii=False),
            ))
            page.get_by_role("button", name="Снимок инвентаря (только чтение)").click()
            expect(page.locator("#статус-инвентаря-steam")).to_have_text(
                "Ответ ASF не прошёл проверку формата."
            )
            expect(page.locator(
                "tr[data-profile-key='demo-secondary'] td[data-label='Инвентарь']"
            )).to_contain_text("Не загружен")
            expect(page.locator("#состояние-инвентаря-профилей-steam")).to_have_text(
                "Не загружен"
            )
            assert len(inventory_requests) == 2
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_disabled_actions_use_muted_visual_state():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Инвентарь Steam").click()
            disabled_style = page.locator("#проверить-статус-asf").evaluate("""button => {
              const root = getComputedStyle(document.documentElement);
              const probe = document.createElement('span');
              document.body.appendChild(probe);
              probe.style.backgroundColor = root.getPropertyValue('--фон-поля').trim();
              const field = getComputedStyle(probe).backgroundColor;
              probe.style.color = root.getPropertyValue('--текст-вторичный').trim();
              const secondary = getComputedStyle(probe).color;
              probe.remove();
              return {
                background: getComputedStyle(button).backgroundColor,
                color: getComputedStyle(button).color,
                opacity: getComputedStyle(button).opacity,
                disabled: button.disabled,
                field,
                secondary,
              };
            }""")
            assert disabled_style["disabled"] is True
            assert disabled_style["background"] == disabled_style["field"]
            assert disabled_style["color"] == disabled_style["secondary"]
            assert disabled_style["opacity"] == "1"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_inventory_has_dedicated_read_only_page(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    inventory_requests = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.on("request", lambda request: inventory_requests.append(request.post_data_json)
                    if request.url.endswith("/api/steam/inventory") else None)
            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-steam-инвентарь",
                wait_until="domcontentloaded",
            )
            page.locator("#сводка").wait_for(state="visible")
            inventory_link = navigation_link(page, "Инвентарь Steam")
            inventory_link.click()
            expect(inventory_link).to_have_attribute("aria-current", "page")
            expect(page.locator("#раздел-steam-инвентарь")).to_be_visible()
            expect(page.locator("#выбор-профиля-инвентаря-steam")).to_be_disabled()
            expect(page.locator("#снять-снимок-инвентаря-steam")).to_be_disabled()
            expect(page.locator("#режим-инвентаря-steam")).to_contain_text(
                "Снимок не изменяет общий склад"
            )

            page.locator("#загрузить-профили-инвентаря-steam").click()
            profile = page.get_by_label("Профиль Steam/ASF")
            expect(profile).to_be_enabled()
            profile.select_option("demo-primary")
            assert inventory_requests == []
            page.get_by_role("button", name="Снимок инвентаря (только чтение)").click()
            expect(page.locator("#статус-инвентаря-steam")).to_contain_text(
                "Связь со SteamID64 не подтверждена"
            )
            expect(page.locator("#строки-инвентаря-steam")).to_contain_text("ДЕМО: Trading Card")
            assert inventory_requests == [{"профиль": "demo-primary"}]
            page.locator("#проверить-карту-товаров-steam").click()
            expect(page.locator("#статус-карты-товаров-steam")).to_contain_text("Привязано: 3")
            page.locator("#проверить-наборы-steam").click()
            expect(page.locator("#товары-наборов-steam")).to_contain_text("Полных наборов: 2")
            expect(page.locator("#сверка-наборов-steam")).to_contain_text("Единиц вне ядра: 6")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.locator("#сверка-наборов-steam").locator("xpath=..").screenshot(
                path=str(screenshot_dir / "steam-stock-reconciliation-mobile.png"),
            )
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-steam-inventory-mobile.png"),
                full_page=False,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_steam_stock_scenario_runs_only_on_request(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            for width, height in ((1440, 900), (390, 844)):
                page = browser.new_page(viewport={"width": width, "height": height})
                requests = []
                page.on("request", lambda request: requests.append(request.url)
                        if "/api/demo/steam-stock-scenario" in request.url else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-инвентарь", wait_until="domcontentloaded")
                page.locator("#сводка").wait_for(state="visible")
                navigation_link(page, "Инвентарь Steam").click()
                expect(page.locator("#демо-сценарий-склада-steam")).to_be_visible()
                assert requests == []
                page.locator("#запустить-сценарий-склада-steam").click()
                expect(page.locator("#статус-сценария-склада-steam")).to_contain_text("сценарий пройден")
                expect(page.locator("#шаги-сценария-склада-steam li")).to_have_count(4)
                assert len(requests) == 1
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if width == 1440 and os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                    folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                    folder.mkdir(parents=True, exist_ok=True)
                    page.locator("#демо-сценарий-склада-steam").screenshot(path=str(folder / "steam-sandbox-desktop.png"))
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_steam_route_preview_runs_only_on_request(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            for width, height in ((1440, 900), (390, 844)):
                page = browser.new_page(viewport={"width": width, "height": height})
                requests = []
                page.on("request", lambda request: requests.append(request.url)
                        if "/api/demo/steam-route-preview" in request.url else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-инвентарь",
                          wait_until="domcontentloaded")
                page.locator("#сводка").wait_for(state="visible")
                navigation_link(page, "Инвентарь Steam").click()
                expect(page.locator("#демо-сценарий-склада-steam")).to_be_visible()
                assert requests == []
                page.get_by_role("button", name="Предпросмотреть профиль").click()
                expect(page.locator("#статус-маршрута-steam")).to_contain_text(
                    "Рекомендован Демо-профиль №2"
                )
                expect(page.locator("#статус-маршрута-steam")).to_contain_text("Резерв не создан")
                expect(page.locator("#статус-маршрута-steam")).not_to_contain_text("765611")
                assert len(requests) == 1
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if width == 1440 and os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                    folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                    folder.mkdir(parents=True, exist_ok=True)
                    page.locator("#демо-сценарий-склада-steam").screenshot(
                        path=str(folder / "steam-route-preview.png")
                    )
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_steam_route_controls_are_read_only_and_request_only_on_click(tmp_path):
    from system_status import собрать_снимок

    calls = []
    server = создать_сервер(
        lambda: собрать_снимок([]),
        "local-steam-route-browser-test-token-00001",
        поставщик_товаров_маршрута_steam=lambda: [{"товар": "LOCAL-SET", "название": "Тестовый набор"}],
        поставщик_предпросмотра_маршрута_steam=lambda product, count: (
            calls.append((product, count)) or {
                "товар": "Тестовый набор", "профиль": "Профиль №2",
                "доступно_наборов": 2, "запрошено_наборов": count,
                "доступно_карт": 4, "требуется_карт": count * 2,
                "резерв_создан": False,
            }
        ),
        режим_панели="local_read_only",
        порт=0,
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            for width, height in ((1440, 900), (390, 844)):
                page = browser.new_page(viewport={"width": width, "height": height})
                requests = []
                page.on(
                    "request",
                    lambda request: requests.append((request.method, urlsplit(request.url).path))
                    if "/api/steam/route-" in request.url else None,
                )
                page.goto(
                    f"http://127.0.0.1:{server.server_port}/#раздел-steam-инвентарь",
                    wait_until="domcontentloaded",
                )
                page.locator("#форма-доступа summary").click()
                page.locator("#токен").fill("local-steam-route-browser-test-token-00001")
                page.get_by_role("button", name="Обновить состояние").click()
                page.locator("#сводка").wait_for(state="visible")
                navigation_link(page, "Инвентарь Steam").click()
                expect(page.locator("#локальный-маршрут-steam")).to_be_visible()
                expect(page.locator("#демо-сценарий-склада-steam")).to_be_hidden()
                assert requests == []

                page.locator("#загрузить-товары-маршрута-steam").click()
                expect(page.locator("#товар-маршрута-steam")).to_be_enabled()
                assert requests == [("GET", "/api/steam/route-products")]
                page.locator("#товар-маршрута-steam").select_option("LOCAL-SET")
                page.locator("#запросить-маршрут-steam").click()
                expect(page.locator("#статус-локального-маршрута-steam")).to_contain_text(
                    "рекомендован профиль Профиль №2"
                )
                expect(page.locator("#статус-локального-маршрута-steam")).to_contain_text(
                    "Резерв не создан"
                )
                assert requests == [
                    ("GET", "/api/steam/route-products"),
                    ("POST", "/api/steam/route-preview"),
                ]
                assert calls[-1] == ("LOCAL-SET", 1)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if width == 1440:
                    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
                    screenshot_dir.mkdir(parents=True, exist_ok=True)
                    page.locator("#локальный-маршрут-steam").screenshot(
                        path=str(screenshot_dir / "dashboard-steam-route-local.png"),
                    )
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_steam_inventory_page_loads_local_profiles_without_leaving_page(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api_requests: list[str] = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on(
                "request",
                lambda request: api_requests.append(urlsplit(request.url).path)
                if urlsplit(request.url).path.startswith("/api/steam/") else None,
            )
            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-steam-инвентарь",
                wait_until="domcontentloaded",
            )
            page.locator("#сводка").wait_for(state="visible")
            expect(page.locator("#выбор-профиля-инвентаря-steam")).to_be_disabled()
            page.locator("#загрузить-профили-инвентаря-steam").click()
            expect(page.locator("#выбор-профиля-инвентаря-steam")).to_be_enabled()
            expect(page.locator("#выбор-профиля-инвентаря-steam option")).to_have_count(2)
            assert (
                page.locator("#выбор-профиля-инвентаря-steam")
                .locator("option")
                .nth(0)
                .get_attribute("value")
                == "demo-primary"
            )
            assert api_requests == ["/api/steam/accounts"]
            expect(page.locator("#статус-загрузки-профилей-инвентаря")).to_have_text(
                "Показано профилей: 2."
            )
            expect(page.locator("#снять-снимок-инвентаря-steam")).to_be_enabled()
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "dashboard-steam-inventory-profile-loading.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_navigation_switches_independent_pages_without_scrolling():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            settings_link = navigation_link(page, "Настройки")
            page.locator("#сводка").wait_for(state="visible")
            expect(page.get_by_role("link", name="Главная", exact=True)).to_have_attribute(
                "aria-current", "page"
            )
            settings_link.click()
            expect(settings_link).to_have_attribute("aria-current", "page")
            expect(page.locator("#раздел-настройки").locator("xpath=ancestor::section[contains(@class,'страница')]")).to_be_visible()
            orders_link = navigation_link(page, "Заказы")
            orders_link.click()
            expect(orders_link).to_have_attribute("aria-current", "page")
            expect(page.locator("#раздел-заказы").locator("xpath=ancestor::section[contains(@class,'страница')]")).to_be_visible()
            expect(page.locator("#раздел-настройки").locator("xpath=ancestor::section[contains(@class,'страница')]")).to_be_hidden()
            assert page.locator('nav a[aria-current="page"]').count() == 1
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture
def steam_profile_page():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    errors = []
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты")
            expect(page.locator("#сообщение")).to_have_text("Снимок состояния обновлён.")
            page.locator("#загрузить-профили-steam").click()
            expect(page.locator("#строки-профилей-steam tr")).to_have_count(2)
            yield page
            browser.close()
            assert not errors
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def open_trial_labels(page):
    area = page.locator("#импорт-профилей-steam")
    area.locator("summary").click()
    area.get_by_role("button", name="Пробный импорт").click()
    area.get_by_role("button", name="Добавить 2 профиля").click()
    expect(area.get_by_role("button", name="Отменить импорт")).to_be_visible()
    return page.locator("#форма-меток-профиля-steam")


def test_steam_trial_labels_filter_sort_clear_restore_and_undo(steam_profile_page):
    page = steam_profile_page
    form = open_trial_labels(page)
    select = form.locator("#профиль-меток-steam")
    group = form.locator("#группа-профиля-steam")
    role = form.locator("#роль-профиля-steam")
    save = form.get_by_role("button", name="Сохранить в демо")
    status = form.get_by_role("status")
    row = page.locator('tr[data-profile-key="demo-showcase"]')
    row.get_by_role("button", name="Настроить метки").click(timeout=1800)
    expect(select).to_have_value("demo-showcase")
    expect(group).to_have_value("ДЕМО: Пробный импорт")
    group.fill("Альфа 12")
    role.fill("Витрина магазина")
    save.click()
    expect(status).to_contain_text("Сохранено в демо")
    expect(row).to_contain_text("Альфа 12 · Витрина магазина")
    page.locator("#сортировка-профилей-steam").select_option("group")
    expect(page.locator("#строки-профилей-steam tr").first).to_have_attribute("data-profile-key", "demo-showcase")
    groups = page.locator("#фильтр-группы-профилей-steam")
    groups.select_option(label="Альфа 12")
    expect(page.locator("#строки-профилей-steam tr:visible")).to_have_count(1)
    page.locator("#поиск-профилей-steam").fill("Витрина магазина")
    expect(row).to_be_visible()
    page.locator("#поиск-профилей-steam").fill("")
    form.get_by_role("button", name="Очистить поля").click()
    expect(group).to_have_value("")
    expect(role).to_have_value("")
    expect(row).to_contain_text("Альфа 12")
    save.click()
    expect(row).to_contain_text("Группа и роль не заданы")
    expect(groups).to_have_value("all")
    form.get_by_role("button", name="Вернуть исходные").click()
    expect(row).to_contain_text("ДЕМО: Пробный импорт")
    expect(group).to_have_value("ДЕМО: Пробный импорт")
    select.select_option("demo-primary")
    expect(group).to_be_disabled()
    expect(role).to_be_disabled()
    expect(save).to_be_hidden()
    page.locator('#импорт-профилей-steam [data-import="undo"]').click()
    expect(page.locator("#строки-профилей-steam tr")).to_have_count(2)
    expect(select.locator('option[value="demo-showcase"]')).to_have_count(0)


def test_steam_trial_labels_recover_after_lost_reply_and_reject_old_version(steam_profile_page):
    page = steam_profile_page
    form = open_trial_labels(page)
    select = form.locator("#профиль-меток-steam")
    select.select_option("demo-storage")
    group = form.locator("#группа-профиля-steam")
    save = form.get_by_role("button", name="Сохранить в демо")
    status = form.get_by_role("status")
    path = "**/api/steam/account-import-demo"
    attempts = []
    page.on("request", lambda r: attempts.append(r.url) if r.method == "POST" else None)
    for value in ("private-token", "https://example.test", "новая\u200bгруппа"):
        group.fill(value, timeout=1800)
        save.click()
        expect(status).to_contain_text("Проверьте")
        expect(status).not_to_contain_text(value)
    assert not attempts

    def lost_reply(route):
        assert route.fetch().status == 200
        route.abort()

    group.fill("Группа после сбоя")
    page.route(path, lost_reply, times=1)
    save.click()
    expect(status).to_contain_text("Список обновлён")
    expect(group).to_have_value("Группа после сбоя")
    expect(page.locator('tr[data-profile-key="demo-storage"]')).to_contain_text("Группа после сбоя")
    second = page.context.browser.new_page()
    try:
        second.goto(page.url)
        expect(second.locator("#сообщение")).to_have_text("Снимок состояния обновлён.")
        second.locator("#загрузить-профили-steam").click()
        second.locator("#профиль-меток-steam").select_option("demo-storage")
        second.locator("#группа-профиля-steam").fill("Соседняя вкладка")
        second.get_by_role("button", name="Сохранить в демо").click()
        expect(second.locator("#статус-меток-профиля-steam")).to_contain_text("Сохранено в демо")
        group.fill("Устаревшая группа")
        save.click()
        expect(status).to_contain_text("Профили изменились")
        expect(group).to_have_value("Соседняя вкладка")
        expect(select).to_have_value("demo-storage")
        assert all(url.endswith("/api/steam/account-import-demo") for url in attempts)
    finally:
        second.close()


def test_steam_trial_can_recover_after_lost_reply_and_reject_stale_preview(steam_profile_page):
    page = steam_profile_page
    area = page.locator("#импорт-профилей-steam")
    area.locator("summary").click()
    trial = area.get_by_role("button", name="Пробный импорт")
    add = area.get_by_role("button", name="Добавить 2 профиля")
    undo = area.get_by_role("button", name="Отменить импорт")
    rows = page.locator("#строки-профилей-steam tr")
    status = area.get_by_role("status")
    path = "**/api/steam/account-import-demo"

    def lost_reply(route):
        assert route.fetch().status == 200
        route.abort()

    trial.click()
    expect(add).to_be_visible()
    page.route(path, lost_reply, times=1)
    add.click()
    expect(status).to_contain_text("Не удалось подтвердить результат")
    expect(add).to_be_hidden()
    trial.click()
    expect(undo).to_be_visible()
    expect(rows).to_have_count(4)
    page.route(path, lambda route: route.fulfill(status=409), times=1)
    undo.click()
    expect(status).to_contain_text("Профили изменились")
    expect(undo).to_be_hidden()
    trial.click()
    undo.click()
    expect(rows).to_have_count(2)
    expect(add).to_be_visible()
    area.get_by_role("button", name="Проверить пример").click()
    expect(area.locator("tbody tr")).to_have_count(3)
    expect(add).to_be_hidden()
    expect(undo).to_be_hidden()


def test_steam_account_trial_import_adds_only_demo_profiles_and_reverts(steam_profile_page):
    page = steam_profile_page
    area = page.locator("#импорт-профилей-steam")
    area.locator("summary").click()
    trial = area.get_by_role("button", name="Пробный импорт")
    add = area.get_by_role("button", name="Добавить 2 профиля")
    undo = area.get_by_role("button", name="Отменить импорт")
    rows = page.locator("#строки-профилей-steam tr")
    previous = rows.all_text_contents()
    trial.click(timeout=2000)
    expect(area.get_by_role("status")).to_contain_text("Хранилище")
    expect(add).to_be_visible()
    area.get_by_role("button", name="Очистить").click()
    expect(add).not_to_be_visible()
    expect(rows).to_have_count(2)
    trial.click()
    add.click()
    expect(undo).to_be_visible()
    expect(rows).to_have_count(4)
    profile = page.locator('tr[data-profile-key="demo-storage"]')
    expect(profile).to_contain_text("ДЕМО: Хранилище")
    expect(profile.locator('input[type="checkbox"]')).to_be_disabled()
    expect(page.locator('#выбор-профиля-инвентаря-steam option[value="demo-storage"]')).to_have_count(0)
    page.locator("#поиск-профилей-steam").fill("Витрина")
    expect(page.locator("#строки-профилей-steam tr:visible")).to_have_count(1)
    page.locator("#поиск-профилей-steam").fill("")
    area.get_by_role("button", name="Очистить").click()
    trial.click()
    expect(undo).to_be_visible()
    undo.click()
    expect(area.get_by_role("status")).to_contain_text("Импорт отменён")
    expect(rows).to_have_count(2)
    assert rows.all_text_contents() == previous


def test_steam_account_import_preview_reports_conflicts_clears_and_keeps_profiles(steam_profile_page):
    page = steam_profile_page
    area = page.locator("#импорт-профилей-steam")
    profiles = page.locator("#строки-профилей-steam tr")
    previous = profiles.all_text_contents()
    area.locator("summary").click(timeout=1800)
    area.get_by_role("button", name="Проверить пример").click()
    results = area.locator("tbody tr")
    expect(results).to_have_count(3)
    expect(results.nth(0)).to_contain_text("Уже есть")
    expect(results.nth(1)).to_contain_text("Новый профиль")
    expect(results.nth(2)).to_contain_text("ASF")
    expect(area).not_to_contain_text("DEMO-STEAM-")
    for width in (320, 390, 1050, 1920, 2560):
        page.set_viewport_size({"width": width, "height": 900})
        assert area.evaluate("el => el.scrollWidth <= el.clientWidth && document.documentElement.scrollWidth <= innerWidth")
    area.get_by_role("button", name="Очистить").click()
    expect(results).to_have_count(0)
    assert profiles.all_text_contents() == previous
    area.get_by_role("button", name="Проверить пример").click()
    expect(results).to_have_count(3)
    navigation_link(page, "Инвентарь Steam").click()
    expect(results).to_have_count(0)


def test_steam_account_import_preview_filters_input_and_ignores_late_response(steam_profile_page):
    page = steam_profile_page
    area = page.locator("#импорт-профилей-steam")
    area.locator("summary").click(timeout=1800)
    pending = []
    path = "**/api/steam/account-import-preview"
    def pause(route):
        pending.append(route)
        page.evaluate("window.importWaiting = true")

    page.route(path, pause)
    upload = area.locator('input[type="file"]')
    status = area.get_by_role("status")
    sample = b'{"accounts":{"alpha":{"asf_bot":"DemoAlpha","steam_id":"DEMO-STEAM-012"}}}'
    for bad in (b'{"accounts":{},"accounts":{}}', b'{"accounts":', b'\xff', b' ' * 65537,
                sample.replace(b'DemoAlpha', b'private-token'),
                sample.replace(b'"asf_bot"', b'"cookie":"private-cookie","asf_bot"'),
                sample.replace(b'"asf_bot"', b'"asf_bot":"private-duplicate","asf_bot"')):
        upload.set_input_files({"name": "private-config.json", "mimeType": "application/json", "buffer": bad})
        expect(status).to_contain_text("Файл отклонён")
        expect(area).not_to_contain_text("private-")
        expect(upload).to_have_value("")
    assert not pending
    with page.expect_request(path, timeout=3000):
        upload.set_input_files({"name": "private-name.json", "mimeType": "application/json", "buffer": sample})
    expect(area.get_by_role("button", name="Очистить")).to_be_enabled()
    page.wait_for_function("window.importWaiting", timeout=3000)
    assert "private-name" not in pending[0].request.post_data
    area.get_by_role("button", name="Очистить").click()
    with page.expect_response(path, timeout=3000):
        pending.pop().fulfill(json={"режим": "demo", "источник": "загружен", "строки": [[]]})
    expect(status).to_contain_text("До 100 профилей")
    expect(area.locator("tbody tr")).to_have_count(0)
    page.unroute(path, pause)
    sample_button = area.get_by_role("button", name="Проверить пример")
    invalid = {"режим": "demo", "источник": "загружен", "строки": [[], [], ["private-value"]]}
    page.route(path, lambda route: route.fulfill(json=invalid), times=1)
    sample_button.click()
    expect(status).to_contain_text("Ответ не прошёл проверку")
    expect(area).not_to_contain_text("private-value")
    expect(area.locator("tbody tr")).to_have_count(0)
    page.route(path, lambda route: route.abort(), times=1)
    sample_button.click()
    expect(status).to_contain_text("Связь с панелью прервана")
    page.route(path, lambda route: route.fulfill(status=401), times=1)
    sample_button.click()
    expect(status).to_contain_text("Доступ")
    expect(area.locator("tbody tr")).to_have_count(0)
    expect(page.locator("#строки-профилей-steam tr")).to_have_count(0)


def test_steam_move_preview_requires_distinct_profiles_and_explicit_request(steam_profile_page):
    page = steam_profile_page
    requests = []
    page.on("request", lambda r: requests.append((urlsplit(r.url).path, r.post_data_json))
            if "/api/steam/" in r.url else None)
    navigation_link(page, "Инвентарь Steam").click()
    panel = page.locator("#перемещение-steam")
    target = panel.get_by_label("Получатель")
    source = panel.get_by_label("Отправитель")
    expect(source).to_have_value("demo-primary")
    button = panel.locator("button")
    values = panel.locator("[data-move]")
    expect(button).to_be_disabled(timeout=1500)
    expect(target.locator("option")).to_have_count(2)
    expect(target.locator("option[value=demo-primary]")).to_have_count(0)
    target.select_option("demo-secondary")
    expect(button).to_be_enabled()
    assert not requests
    button.click()
    expect(values).to_have_text(["2", "0", "2", "0", "0", "0", "0", "0"])
    expect(panel).to_contain_text("Нет подходящих карт")
    source.select_option("demo-secondary")
    expect(page.locator("#выбор-профиля-инвентаря-steam")).to_have_value("demo-secondary")
    expect(button).to_be_disabled()
    expect(values).to_have_text(["—"] * 8)
    expect(panel.locator("time")).to_be_empty()
    target.select_option("demo-primary")
    button.click()
    expect(values).to_have_text(["2", "1", "0", "0", "0", "1", "0", "0"])
    expect(panel).to_contain_text("Демо")
    for width in (320, 390, 1180, 1920, 2560):
        page.set_viewport_size({"width": width, "height": 865})
        assert panel.evaluate("p => p.scrollWidth <= p.clientWidth && document.documentElement.scrollWidth <= innerWidth")
    target.select_option("")
    expect(values).to_have_text(["—"] * 8)
    expect(button).to_be_disabled()
    page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-primary")
    expect(source).to_have_value("demo-primary")
    assert requests == [("/api/steam/move-preview", {"профиль": "demo-" + a, "получатель": "demo-" + b})
                        for a, b in (("primary", "secondary"), ("secondary", "primary"))]


def test_steam_move_preview_discards_late_invalid_and_denied_results(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    panel = page.locator("#перемещение-steam")
    button, target = panel.locator("button"), panel.get_by_label("Получатель")
    endpoint = "**/api/steam/move-preview"
    pending = []
    page.route(endpoint, lambda route: pending.append(route))
    payload = {"режим": "demo", "профиль": "demo-primary", "получатель": "demo-secondary",
               "итог": {"всего": 2, "кандидаты": 1, "резерв": 1, "проверка": 0, "ограничение": 0,
                        "нет_метки": 0, "не_учтены": 0, "исключены": 0}}

    def request():
        with page.expect_request(endpoint):
            button.click()
        expect(button).to_be_disabled()
        expect(panel.locator("[data-move]")).to_have_text(["—"] * 8)
        return pending.pop()

    target.select_option("demo-secondary", timeout=1400)
    late = request()
    target.select_option("")
    target.select_option("demo-secondary")
    second = request()
    late.fulfill(json=payload)
    expect(button).to_be_disabled()
    second.fulfill(json=dict(payload, итог=dict(payload["итог"], всего=1)))
    expect(panel).to_contain_text("Ответ не прошёл проверку")
    request().fulfill(json=dict(payload, получатель="wrong"))
    expect(panel).to_contain_text("Ответ не прошёл проверку")
    request().fulfill(json=payload)
    expect(panel.locator('[data-move="кандидаты"]')).to_have_text("1")
    request().fulfill(status=503)
    expect(panel).to_contain_text("Нет подтверждённых данных")
    request().fulfill(status=409)
    expect(panel).to_contain_text("Не удалось подтвердить оба аккаунта")
    target.select_option("demo-secondary")
    request().fulfill(status=412)
    expect(target).to_be_disabled()
    expect(panel.locator("[data-move]")).to_have_text(["—"] * 8)


def test_steam_inventory_reconciliation_separates_profiles_and_refreshes_on_request(steam_profile_page):
    page = steam_profile_page
    requests = []
    page.on("request", lambda r: requests.append((urlsplit(r.url).path, r.post_data_json))
            if "/api/steam/" in r.url else None)
    navigation_link(page, "Инвентарь Steam").click()
    button = page.get_by_role("button", name="Сверить резервы", exact=True)
    panel = page.locator("#сверка-резервов-steam")
    values = panel.locator("[data-count]")
    expect(button).to_be_enabled(timeout=1300)
    expect(values).to_have_text(["—"] * 8)
    assert not requests
    button.click()
    expect(panel).to_contain_text("Расхождений нет")
    expect(values).to_have_text(["2", "0", "2", "2", "0", "0", "0", "0"])
    expect(panel).to_contain_text("ДЕМО: Основной профиль")
    page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
    expect(values).to_have_text(["—"] * 8)
    expect(panel.locator("time")).to_be_empty()
    button.click()
    expect(panel).to_contain_text("Есть расхождения")
    expect(values).to_have_text(["2", "1", "0", "0", "0", "1", "0", "1"])
    expect(panel).to_contain_text("ДЕМО: Резервный профиль")
    for width in (320, 390, 1428, 1920, 2560):
        page.set_viewport_size({"width": width, "height": 865})
        assert panel.evaluate("p => p.scrollWidth <= p.clientWidth && document.documentElement.scrollWidth <= innerWidth")
    assert requests == [("/api/steam/inventory-reconciliation", {"профиль": "demo-" + name})
                        for name in ("primary", "secondary")]
    page.locator("#снять-снимок-инвентаря-steam").click()
    expect(values).to_have_text(["—"] * 8)


def test_steam_reconciliation_rejects_stale_error_and_malformed_results(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    button = page.locator("#сверить-резервы-steam")
    expect(button).to_be_enabled(timeout=1300)
    panel = page.locator("#сверка-резервов-steam")
    pending = []
    endpoint = "**/api/steam/inventory-reconciliation"
    page.route(endpoint, lambda r: pending.append(r))
    payload = {"режим": "demo", "профиль": "demo-primary", "итог": {
        "карт_в_снимке": 2, "в_резерве": 2, "на_проверке": 0,
        "не_найдено_в_резерве": 0, "не_найдено_на_проверке": 0,
    }}

    def request():
        with page.expect_request(endpoint):
            button.click()
        expect(button).to_be_disabled()
        expect(panel.locator("[data-count]")).to_have_text(["—"] * 8)
        return pending.pop()

    first = request()
    select = page.locator("#выбор-профиля-инвентаря-steam")
    select.select_option("demo-secondary")
    next_request = request()
    first.fulfill(json=payload)
    expect(button).to_be_disabled()
    next_request.fulfill(json=payload)
    expect(panel).to_contain_text("Ответ не прошёл проверку")
    select.select_option("demo-primary")
    request().fulfill(json=dict(payload, итог=dict(payload["итог"], карт_в_снимке=1)))
    expect(panel).to_contain_text("Ответ не прошёл проверку")
    request().fulfill(json=payload)
    expect(panel).to_contain_text("Расхождений нет")
    request().fulfill(status=503)
    expect(panel).to_contain_text("Сверка недоступна")
    request().fulfill(status=409)
    expect(panel).to_contain_text("Владелец не подтверждён")
    request().fulfill(status=412)
    expect(select).to_be_disabled()
    expect(button).to_be_disabled()
    expect(panel.locator("[data-count]")).to_have_text(["—"] * 8)
    expect(page.locator("#статус-загрузки-профилей-инвентаря")).to_contain_text("Привязка профиля изменилась")


def test_steam_reconciliation_waits_for_current_identity_and_clears_on_denied(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    button = page.locator("#сверить-резервы-steam")
    pending = []
    endpoint = "**/api/steam/asf-identity-check"
    page.route(endpoint, lambda route: pending.append(route))
    with page.expect_request(endpoint):
        page.locator("#проверить-привязку-steamid-asf").click()
    expect(button).to_be_disabled(timeout=1200)
    pending.pop().fulfill(json={"состояние": "демо", "подключено": False, "совпадает": None})
    expect(button).to_be_enabled()
    button.click()
    expect(page.locator("#статус-сверки-steam")).to_have_text("Расхождений нет")
    page.route("**/api/steam/inventory-reconciliation", lambda r: r.fulfill(status=401))
    button.click()
    expect(button).to_be_disabled()
    expect(page.locator("#выбор-профиля-инвентаря-steam")).to_be_disabled()
    expect(page.locator("#сверка-резервов-steam [data-count]")).to_have_text(["—"] * 8)
    expect(page.locator("#профиль-сверки-steam")).not_to_contain_text("Основной профиль")


def test_steam_inventory_game_filter_clears_on_profile_change(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    games = page.locator("#игра-снимка-steam")
    expect(games).to_be_disabled(timeout=1300)
    requests = []

    def respond(route):
        requests.append(route.request.post_data_json)
        route.fulfill(json={
            "профиль": "demo-primary", "профиль_asf": "DemoPrimary", "связь_steamid64": "не подтверждена",
            "количество_карточек": 9, "список_обрезан": True,
            "карточки": [{"игра": "Луна", "карточка": "Лёд", "количество": 2},
                         {"игра": "Луна", "карточка": "Пыль", "количество": 1},
                         {"игра": "Марс", "карточка": "Закат", "количество": 3}],
        })

    page.route("**/api/steam/inventory", respond)
    page.locator("#снять-снимок-инвентаря-steam").click()
    expect(games).to_be_enabled()
    games.select_option(label="Луна")
    expect(page.locator("#строки-инвентаря-steam tr:visible")).to_have_count(2)
    expect(page.locator("#итог-фильтра-снимка-steam")).to_contain_text("Карт в таблице: 3")
    expect(page.locator("#итог-фильтра-снимка-steam")).to_contain_text("Список сокращён")
    expect(page.locator("#метки-обмена-steam strong")).to_have_text(["9", "—", "—", "—"])
    games.select_option(index=0)
    expect(page.locator("#строки-инвентаря-steam tr:visible")).to_have_count(3)
    assert requests == [{"профиль": "demo-primary"}]
    page.route("**/api/steam/inventory", lambda r: r.fulfill(json={
        "профиль": "demo-primary", "профиль_asf": "DemoPrimary", "связь_steamid64": "не подтверждена",
        "количество_карточек": 1, "список_обрезан": True,
        "карточки": [{"игра": "Луна", "карточка": "Лёд", "количество": 2}],
    }))
    page.locator("#снять-снимок-инвентаря-steam").click()
    expect(page.locator("#статус-инвентаря-steam")).to_contain_text("не прошёл проверку формата", timeout=1400)
    expect(page.locator("#метки-обмена-steam strong")).to_have_text(["—"] * 4)
    page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
    expect(games).to_be_disabled()
    expect(games.locator("option")).to_have_count(1)
    expect(page.locator("#итог-фильтра-снимка-steam")).to_be_empty()


def test_steam_exchange_filter_keeps_totals_and_clears_after_recheck(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    actions = []
    endpoint = "**/api/steam/inventory"
    page.on("request", lambda r: actions.append(r.post_data_json) if r.url.endswith("/api/steam/inventory") else None)
    selector = page.locator("#обмен-снимка-steam")
    expect(selector).to_be_disabled(timeout=1400)
    button = page.locator("#снять-снимок-инвентаря-steam")
    totals = page.locator("#метки-обмена-steam strong")
    rows = page.locator("#строки-инвентаря-steam tr:visible")
    button.click()
    expect(totals).to_have_text(["2", "1", "1", "0"])
    expect(rows).to_have_count(2)
    selector.select_option(label="Необмениваемые")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Нет")
    selector.select_option(label="Нет данных")
    expect(rows).to_have_count(0)
    expect(page.locator("#итог-фильтра-снимка-steam")).to_contain_text("Карт в таблице: 0")
    expect(totals).to_have_text(["2", "1", "1", "0"])
    assert actions == [{"профиль": "demo-primary"}]
    page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
    expect(totals).to_have_text(["—"] * 4)
    expect(selector).to_be_disabled()
    button.click()
    expect(totals).to_have_text(["2", "1", "0", "1"])
    selector.select_option(label="Нет данных")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Нет данных")
    page.locator("#игра-снимка-steam").select_option(label="ДЕМО: Test Game")
    expect(rows).to_have_count(0)
    page.route(endpoint, lambda r: r.fulfill(status=503))
    button.click()
    expect(page.locator("#статус-инвентаря-steam")).to_contain_text("временно недоступен")
    expect(totals).to_have_text(["—"] * 4)
    expect(selector).to_be_disabled()
    expect(rows).to_have_count(0)


def test_steam_history_opens_from_card_and_distinguishes_past_uncertainty(steam_profile_page):
    page = steam_profile_page
    calls = []
    page.on("request", lambda r: calls.append((urlsplit(r.url).path, r.post_data_json))
            if "/api/steam/" in r.url else None)
    page.locator("tr[data-profile-key='demo-secondary'] button").click()
    page.get_by_role("dialog").get_by_role("button", name="История операций").click(timeout=1500)
    panel = page.locator("#история-профиля-steam")
    expect(panel).to_be_in_viewport()
    expect(panel).to_contain_text("Резервный профиль")
    rows = panel.locator("tbody tr:visible")
    expect(rows).to_have_count(50)
    expect(rows.filter(has_text="Нет подтверждения")).to_have_count(0)
    expect(panel).to_contain_text("Страница 1")
    expect(panel.get_by_role("button", name="Старее")).to_be_enabled()
    panel.locator("select").select_option("review")
    expect(rows).to_have_count(3)
    expect(rows.first).to_contain_text("Нет подтверждения")
    expect(rows.first).to_contain_text("восстановлении")
    expect(panel).to_contain_text("Не повторяйте выдачу")
    expect(panel.get_by_role("button", name="Старее")).to_be_hidden()
    for width in (320, 390, 1050, 1920, 2560):
        page.set_viewport_size({"width": width, "height": 865})
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth && document.documentElement.scrollWidth <= innerWidth")
    page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-primary")
    expect(panel.locator("tbody tr")).to_have_count(0)
    expect(panel.locator("select")).to_have_value("all")
    panel.get_by_role("button", name="Загрузить операции").click()
    expect(panel).to_contain_text("Выдача подтверждена после сверки")
    expect(rows.filter(has_text="Результат выдачи не подтверждён")).to_contain_text("Выдано")
    expect(panel).not_to_contain_text("Не повторяйте выдачу")
    panel.locator("select").select_option("review")
    expect(rows).to_have_count(0)
    expect(panel).to_contain_text("Нет событий, требующих проверки")
    expect(panel.locator("select")).to_be_enabled()
    assert calls == [("/api/steam/profile-history", {"профиль": "demo-" + name, **options})
                     for name in ("secondary", "primary") for options in ({}, {"только_проверка": True})]


def test_steam_history_pages_navigate_and_reset_filter_without_exposing_positions(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
    panel = page.locator("#история-профиля-steam")
    older = panel.get_by_role("button", name="Старее")
    newer = panel.get_by_role("button", name="Новее")
    rows = panel.locator("tbody tr")
    panel.get_by_role("button", name="Загрузить операции").click()
    expect(rows).to_have_count(50)
    first = rows.first.inner_text()
    expect(newer).to_be_disabled()
    for width in (320, 390, 1050, 1920, 2560):
        page.set_viewport_size({"width": width, "height": 865})
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth && document.documentElement.scrollWidth <= innerWidth")
    with page.expect_request("**/api/steam/profile-history") as request:
        older.click()
    data = request.value.post_data_json
    assert set(data) == {"профиль", "курсор"} and len(data["курсор"]) == 32
    expect(panel).to_contain_text("Страница 2")
    expect(rows).to_have_count(5)
    expect(older).to_be_disabled()
    expect(rows.first).to_contain_text("Нет подтверждения")
    with page.expect_request("**/api/steam/profile-history") as previous:
        newer.click()
    start = previous.value.post_data_json
    assert len(start["курсор"]) == 32 and start["курсор"] != data["курсор"]
    expect(rows).to_have_count(50)
    assert rows.first.inner_text() == first
    older.click()
    expect(rows).to_have_count(5)
    with page.expect_request("**/api/steam/profile-history") as refresh:
        panel.get_by_role("button", name="К последним").click()
    assert refresh.value.post_data_json == {"профиль": "demo-secondary"}
    expect(rows).to_have_count(50)
    older.click()
    expect(rows).to_have_count(5)
    panel.locator("select").select_option("review")
    expect(rows).to_have_count(3)
    expect(older).to_be_hidden()
    panel.locator("select").select_option("all")
    expect(rows).to_have_count(50)
    expect(panel).to_contain_text("Страница 1")
    page.route("**/api/steam/profile-history", lambda route: route.fulfill(status=409))
    older.click()
    expect(panel).to_contain_text("Страница устарела")
    expect(rows).to_have_count(0)
    expect(older).to_be_hidden()
    expect(panel.get_by_role("button", name="Загрузить операции")).to_be_enabled()


def test_steam_history_review_shortcut_is_scoped_to_profile_and_does_not_call_asf(steam_profile_page):
    page = steam_profile_page
    requests = []
    page.on("request", lambda r: requests.append((urlsplit(r.url).path, r.post_data_json))
            if "/api/steam/" in r.url else None)
    dialog = page.get_by_role("dialog")
    shortcut = dialog.get_by_role("button", name="Выдачи на проверке")
    page.locator("tr[data-profile-key='demo-primary'] button").click()
    expect(shortcut).to_be_hidden()
    page.keyboard.press("Escape")
    page.locator("tr[data-profile-key='demo-secondary'] button").click()
    shortcut.click(timeout=1700)
    panel = page.locator("#история-профиля-steam")
    expect(panel).to_be_in_viewport()
    expect(panel.locator("tbody tr")).to_have_count(1)
    expect(panel.locator("select")).to_have_value("review")
    expect(panel).to_contain_text("Нет подтверждения")
    navigation_link(page, "Профили Steam").click()
    page.locator("tr[data-profile-key='demo-secondary'] button").click()
    dialog.get_by_role("button", name="История операций").click()
    expect(panel.locator("tbody tr")).to_have_count(50)
    expect(panel.locator("select")).to_have_value("all")
    assert requests == [
        ("/api/steam/profile-history", {"профиль": "demo-secondary", "только_проверка": True, "попытки": True}),
        ("/api/steam/profile-history", {"профиль": "demo-secondary"}),
    ]


def test_steam_history_distinguishes_one_attempt_from_three_events_and_resets(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    account = page.locator("#выбор-профиля-инвентаря-steam")
    account.select_option("demo-secondary")
    panel = page.locator("#история-профиля-steam")
    rows = panel.locator("tbody tr")
    attempts = panel.get_by_role("button", name="Попытки выдачи", exact=True)
    events = panel.get_by_role("button", name="События", exact=True)
    panel.get_by_role("button", name="Загрузить операции").click()
    expect(rows).to_have_count(50)
    panel.get_by_role("button", name="Старее").click()
    expect(rows).to_have_count(5)
    attempts.click(timeout=1700)
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Нет привязки")
    expect(rows).to_contain_text("Нет подтверждения")
    expect(panel).to_contain_text("Не повторяйте выдачу")
    expect(panel.get_by_role("button", name="Новее")).to_be_hidden()
    panel.locator("select").select_option("review")
    expect(attempts).to_have_attribute("aria-pressed", "true")
    expect(rows).to_have_count(1)
    events.click()
    expect(rows).to_have_count(3)
    expect(panel.locator("select")).to_have_value("review")
    attempts.click()
    expect(rows).to_have_count(1)
    for width in (320, 390, 1050, 1920, 2560):
        page.set_viewport_size({"width": width, "height": 865})
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth && document.documentElement.scrollWidth <= innerWidth")
    account.select_option("demo-primary")
    expect(rows).to_have_count(0)
    expect(events).to_have_attribute("aria-pressed", "true")
    attempts.click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Есть привязка")
    expect(rows).to_contain_text("Выдано")
    panel.locator("select").select_option("review")
    expect(rows).to_have_count(0)
    expect(panel).to_contain_text("Нет попыток, требующих проверки")


def test_steam_funpay_history_switches_sources_and_filters_without_exposing_owner(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    panel = page.locator("#история-профиля-steam")
    account = page.locator("#выбор-профиля-инвентаря-steam")
    account.select_option("demo-secondary")
    rows = panel.locator("tbody tr")
    source = panel.locator("#источник-журнала-steam")
    with page.expect_request("**/api/steam/profile-history", timeout=3500) as call:
        panel.get_by_role("button", name="Журнал FunPay").click(timeout=1800)
    assert call.value.post_data_json == {"профиль": "demo-secondary", "журнал_funpay": True}
    expect(rows).to_have_count(4)
    expect(source).to_contain_text("Файл изменён")
    expect(source).to_contain_text("Есть пропуски")
    expect(panel).to_contain_text("Исход неизвестен")
    expect(panel).to_contain_text("Нужна проверка")
    expect(panel).to_contain_text("Нет совпадения")
    expect(rows.nth(0)).to_contain_text("Получатель не подтверждён")
    expect(rows.nth(0)).to_contain_text("Ядро ожидает сверки")
    expect(rows.nth(1)).to_contain_text("Нет подтверждения ASF")
    expect(rows.nth(1)).to_contain_text("Условия оплаты расходятся")
    expect(panel.get_by_role("columnheader", name="Проверка по журналу (UTC)")).to_be_visible()
    expect(rows.nth(0).locator("td").nth(3)).to_contain_text("Отмечено принятие")
    expect(rows.nth(0).locator("time")).to_have_text("06.12.2026, 12:07:00")
    expect(rows.nth(1).locator("td").nth(3)).to_have_text("До этой попытки")
    expect(rows.nth(1).locator("time")).to_have_count(0)
    expect(rows.nth(2).locator("td").nth(3)).to_have_text("Нет отметки")
    expect(rows.nth(2).locator("small")).to_have_count(0)
    expect(panel).to_contain_text("Не повторяйте выдачу")
    for width in (320, 390, 1050, 1920, 2560):
        page.set_viewport_size({"width": width, "height": 865})
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth && document.documentElement.scrollWidth <= innerWidth")
        if width <= 390:
            assert rows.nth(0).locator("small").evaluate("el => el.offsetWidth >= el.parentElement.clientWidth - 26")
    panel.locator("select").select_option("review")
    expect(rows).to_have_count(2)
    expect(panel).not_to_contain_text("Завершено")
    panel.get_by_role("button", name="Попытки выдачи").click()
    expect(source).to_be_hidden()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Нет привязки")
    expect(panel.locator("th")).to_have_count(4)
    expect(rows.locator("td")).to_have_count(4)
    account.select_option("demo-primary")
    panel.get_by_role("button", name="Журнал FunPay").click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Завершено")
    expect(rows).to_contain_text("Есть в ядре")
    expect(rows).to_contain_text("Ручная сверка")
    expect(rows.locator("time")).to_have_text("06.12.2026, 11:42:00")
    expect(source).not_to_contain_text("Есть пропуски")


def test_steam_funpay_history_discards_stale_malformed_and_unavailable_sources(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    panel = page.locator("#история-профиля-steam")
    button = panel.get_by_role("button", name="Журнал FunPay")
    path = "**/api/steam/profile-history"
    pending = []
    page.route(path, lambda route: pending.append(route))

    def request():
        with page.expect_request(path, timeout=3000):
            button.click(timeout=1700)
        expect(button).to_be_disabled()
        return pending.pop()

    late = request()
    page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
    right = request()
    late.fulfill(status=412)
    meta = {"состояние": "нет_файла", "изменён": None, "ядро": "не_проверялось", "есть_пропуски": False}
    result = {"журнал": meta, "операции": [], "сокращено": False}
    data = {"режим": "demo", "профиль": "demo-secondary", "итог": result}
    right.fulfill(json=data)
    expect(panel).to_contain_text("Файл журнала FunPay не найден")
    meta["состояние"] = "ошибка"
    request().fulfill(json=data)
    expect(panel).to_contain_text("Не удалось прочитать журнал")
    meta.update(состояние="готов", изменён=1780000000)
    request().fulfill(json=data)
    expect(panel).to_contain_text("В журнале нет записей для профиля")
    result["операции"] = [{"время": None, "состояние": "private-value", "сверка": "Нет данных",
                           "карт": 1, "проверка": True}]
    request().fulfill(json=data)
    expect(panel).to_contain_text("Ответ не прошёл проверку")
    expect(panel).not_to_contain_text("private-value")
    result["операции"][0].update(состояние="На проверке", отметка="Нет отметки", проверено=None)
    for reasons in (["private-value"], [], ["Повтор номера обмена"] * 2):
        result["операции"][0]["причины"] = reasons
        request().fulfill(json=data)
        expect(panel).to_contain_text("Ответ не прошёл проверку")
        expect(panel).not_to_contain_text("private-value")
    item = result["операции"][0]
    item.update(состояние="Исход неизвестен", причины=["Получатель не подтверждён"], время=1779999900)
    for label, stamp in (("private-value", None), ("Нет отметки", 1779999999), ("До этой попытки", 1779999999),
                         ("Отмечено принятие", None), ("Отмечено принятие", 1779990000),
                         ("Отмечено принятие", 1780000100), ("Ручная сверка", 1779999999)):
        item.update(отметка=label, проверено=stamp)
        request().fulfill(json=data)
        expect(panel).to_contain_text("Ответ не прошёл проверку")
        expect(panel.locator("tbody tr")).to_have_count(0)
        expect(panel).not_to_contain_text("private-value")
    request().fulfill(status=401)
    expect(button).to_be_disabled()
    expect(panel.locator("#источник-журнала-steam")).to_be_hidden()


def test_steam_history_late_reply_does_not_restore_data_after_switch(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    panel = page.locator("#история-профиля-steam")
    button = panel.get_by_role("button", name="Загрузить операции")
    pending = []
    path = "**/api/steam/profile-history"
    page.route(path, lambda route: pending.append(route))

    def request():
        with page.expect_request(path, timeout=2200):
            button.click(timeout=1500)
        expect(button).to_be_disabled()
        return pending.pop()

    late = request()
    page.locator("#выбор-профиля-инвентаря-steam").select_option("demo-secondary")
    right = request()
    late.fulfill(status=401)
    expect(button).to_be_disabled()
    data = {"режим": "demo", "профиль": "demo-secondary", "итог": {"операции": [], "сокращено": False}}
    right.fulfill(json=data)
    expect(panel).to_contain_text("Операций пока нет")
    request().fulfill(json=dict(data, итог={"сокращено": False, "операции": [{"действие": "private-value"}]}))
    expect(panel).to_contain_text("Ответ не прошёл проверку")
    expect(panel).not_to_contain_text("private-value")
    request().fulfill(status=503)
    expect(panel).to_contain_text("История недоступна")
    request().fulfill(status=412)
    expect(page.locator("#выбор-профиля-инвентаря-steam")).to_be_disabled()
    expect(button).to_be_disabled()
    expect(panel.locator("tbody tr")).to_have_count(0)


def test_steam_history_clears_private_rows_when_access_is_revoked(steam_profile_page):
    page = steam_profile_page
    navigation_link(page, "Инвентарь Steam").click()
    panel = page.locator("#история-профиля-steam")
    button = panel.get_by_role("button", name="Загрузить операции")
    button.click()
    expect(panel.locator("tbody tr")).to_have_count(5)
    page.route("**/api/steam/profile-history", lambda route: route.fulfill(status=401))
    button.click()
    expect(panel).to_contain_text("Токен не принят")
    expect(panel.locator("tbody tr")).to_have_count(0)
    expect(page.locator("#строки-профилей-steam tr")).to_have_count(0)
    expect(button).to_be_disabled()


def test_steam_profile_card_explicit_actions_keep_results_separate(steam_profile_page):
    page = steam_profile_page
    requests = []
    page.on("request", lambda req: requests.append((urlsplit(req.url).path, req.post_data_json))
            if "/api/steam/" in req.url else None)
    secondary = page.locator("tr[data-profile-key='demo-secondary']")
    opener = secondary.get_by_role("button", name="Карточка профиля")
    expect(opener).to_be_visible(timeout=1500)
    expect(opener).to_be_in_viewport(timeout=1000)
    opener.click()
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("ДЕМО: Резервный профиль")
    expect(dialog).to_contain_text("DemoSecondary")
    expect(dialog).to_contain_text("ДЕМО: Запас")
    counts = dialog.locator("#резервы-профиля-steam dd")
    expect(counts).to_have_text(["0", "0", "1", "1"], timeout=1300)
    expect(dialog.locator("code")).to_be_hidden()
    dialog.locator("summary").click()
    expect(dialog.locator("code")).to_have_text("DEMO-STEAM-002")
    expect(page.locator("#выбор-профиля-инвентаря-steam")).to_have_value("demo-primary")
    assert requests == []
    dialog.get_by_role("button", name="Проверить привязку").click()
    expect(dialog).to_contain_text("Демо: привязка не проверялась")
    dialog.get_by_role("button", name="Проверить фарм").click()
    expect(dialog).to_contain_text("Демонстрационная игра")
    dialog.get_by_role("button", name="Получить снимок").click()
    expect(dialog).to_contain_text("Карточек в снимке: 2")
    expect(dialog).to_contain_text("ДЕМО: набор")
    expect(counts).to_have_text(["0", "0", "1", "1"])
    expect(secondary).to_contain_text("Карт на проверке: 1")
    expect(dialog).not_to_contain_text("76561198000000002")
    expect(secondary).to_contain_text("Карточек в снимке: 2")
    for width in (390, 320, 1920):
        page.set_viewport_size({"width": width, "height": 844})
        assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth && d.offsetWidth <= innerWidth")
    page.keyboard.press("Escape")
    expect(opener).to_be_focused()
    page.locator("tr[data-profile-key='demo-primary'] button").click()
    expect(dialog.locator("code")).to_be_hidden()
    expect(counts).to_have_text(["1", "2", "0", "0"])
    expect(dialog).not_to_contain_text("Демонстрационная игра")
    expect(dialog).not_to_contain_text("Карточек в снимке: 2")
    dialog.get_by_role("button", name="Закрыть").click()
    opener.click()
    expect(dialog).to_contain_text("Карточек в снимке: 2")
    dialog.get_by_role("button", name="Открыть инвентарь").click()
    expect(page.locator("#выбор-профиля-инвентаря-steam")).to_have_value("demo-secondary")
    expect(page.locator("#строки-инвентаря-steam")).to_contain_text("ДЕМО: Trading Card")
    assert requests == [("/api/steam/" + path, {"профиль": "demo-secondary"})
                        for path in ("asf-identity-check", "asf-farming-status", "inventory")]


def test_steam_profile_reload_distinguishes_unconfirmed_ledger_from_empty(steam_profile_page):
    page = steam_profile_page
    profile = {"имя": "local", "отображаемое_имя": "Проверка", "steam_id": "76561198000000001", "asf_bot": "One"}
    page.route("**/api/steam/accounts", lambda route: route.fulfill(json={
        "режим": "local_read_only", "связь": "не проверена", "аккаунты": [profile],
    }))
    for value, expected in [(None, "—"), (0, "0"), (False, "—")]:
        if value is not None:
            profile["резервы_ядра"] = {"резервов": value, "карточек": 0, "на_проверке": 0, "неизвестных_выдач": 0}
        page.locator("#загрузить-профили-steam").click()
        page.locator("tr[data-profile-key='local'] button").click(timeout=1500)
        dialog = page.get_by_role("dialog")
        expect(dialog.locator("#резервы-профиля-steam dd")).to_have_text([expected] * 4)
        expect(dialog).to_contain_text("Снимок при загрузке" if expected == "0" else "Нет подтверждённых данных")
        page.keyboard.press("Escape")


def test_steam_profile_card_discards_outdated_binding(steam_profile_page):
    page = steam_profile_page
    version = "a" * 64
    page.route("**/api/steam/accounts", lambda route: route.fulfill(json={
        "режим": "local_read_only", "связь": "не проверена", "аккаунты": [{
            "имя": "local", "отображаемое_имя": "Проверка", "steam_id": "76561198000000001", "asf_bot": "One",
            "версия_привязки": version,
            "резервы_ядра": {"резервов": 1, "карточек": 3, "на_проверке": 0, "неизвестных_выдач": 0},
        }],
    }))
    page.route("**/api/steam/asf-identity-check", lambda route: route.fulfill(status=412))
    page.locator("#загрузить-профили-steam").click()
    page.locator("tr[data-profile-key='local'] button").click()
    dialog = page.get_by_role("dialog")
    expect(dialog.locator("#резервы-профиля-steam dd")).to_have_text(["1", "3", "0", "0"])
    with page.expect_request("**/api/steam/asf-identity-check") as check:
        dialog.get_by_role("button", name="Проверить привязку").click()
    assert check.value.headers.get("if-match") == f'"{version}"'
    expect(dialog).to_be_hidden()
    expect(page.locator("#строки-профилей-steam tr")).to_have_count(0)
    expect(page.locator("#пустое-состояние-профилей-steam")).to_contain_text("Привязка профиля изменилась")


def test_steam_profile_card_clears_after_access_denied(steam_profile_page):
    page = steam_profile_page
    page.route("**/api/steam/asf-identity-check", lambda route: route.fulfill(status=401, json={}))
    page.locator("tr[data-profile-key='demo-primary'] button").click()
    dialog = page.get_by_role("dialog")
    dialog.locator("summary").click()
    expect(dialog.locator("code")).to_have_text("DEMO-STEAM-001")
    dialog.get_by_role("button", name="Проверить привязку").click()
    expect(dialog).to_be_hidden(timeout=1500)
    expect(page.locator("#строки-профилей-steam tr")).to_have_count(0)
    expect(page.locator("#карточка-профиля-steam")).not_to_contain_text("DEMO-STEAM-001")
    expect(page.locator("#резервы-профиля-steam dd")).to_have_text([""] * 4)
    expect(page.locator("#выбор-профиля-инвентаря-steam")).to_be_disabled()
    expect(page.locator("#пустое-состояние-профилей-steam")).to_contain_text("Доступ не подтверждён")


def test_failed_steam_recheck_removes_confirmed_identity(steam_profile_page):
    page = steam_profile_page
    row = page.locator("tr[data-profile-key='demo-primary']")
    pending = []
    page.route("**/api/steam/asf-identity-check", lambda route: pending.append(route))
    navigation_link(page, "Инвентарь Steam").click()
    button = page.locator("#проверить-привязку-steamid-asf")
    with page.expect_request("**/api/steam/asf-identity-check"):
        button.click()
    pending.pop().fulfill(json={"состояние": "подтверждено", "подключено": True, "совпадает": True})
    expect(row).to_have_attribute("data-identity-state", "confirmed")
    with page.expect_request("**/api/steam/asf-identity-check"):
        button.click()
    expect(row).to_have_attribute("data-identity-state", "unknown", timeout=1500)
    pending.pop().fulfill(status=503, json={})
    expect(row).to_contain_text("Связь не проверена")
    expect(row).not_to_contain_text("Подтверждена")
    expect(page.locator("#состояние-привязки-профилей-steam")).to_have_text("Не проверена")
    expect(page.locator("#статус-привязки-steam-asf")).to_contain_text("временно недоступна")


def test_steam_profile_card_rejects_mismatched_results_and_late_inventory(steam_profile_page):
    page = steam_profile_page
    row = page.locator("tr[data-profile-key='demo-primary']")
    dialog = page.get_by_role("dialog")
    page.route("**/api/steam/asf-identity-check", lambda route: route.fulfill(json={
        "состояние": "подтверждено", "подключено": False, "совпадает": True,
    }))
    page.route("**/api/steam/asf-farming-status", lambda route: route.fulfill(json={
        "профиль_asf": "DemoSecondary", "состояние_фарма": "активен", "подключено": True,
        "игр_сейчас": 1, "игр_в_очереди": 2,
    }))
    pending = []
    page.route("**/api/steam/inventory", lambda route: pending.append(route))
    expect(row.locator("button")).to_be_visible(timeout=1500)
    row.locator("button").click()
    dialog.get_by_role("button", name="Проверить привязку").click()
    expect(dialog.locator("[data-check='identity']")).to_contain_text("не прошёл проверку")
    dialog.get_by_role("button", name="Проверить фарм").click()
    expect(dialog.locator("[data-check='farm']")).to_contain_text("не прошёл проверку")
    expect(row).not_to_contain_text("Фарм активен")
    expect(row).not_to_contain_text("Подтверждена")
    for profile, bot in [("demo-secondary", "DemoPrimary"), ("demo-primary", "DemoSecondary")]:
        with page.expect_request("**/api/steam/inventory"):
            dialog.get_by_role("button", name="Получить снимок").click()
        pending.pop().fulfill(json={"профиль": profile, "профиль_asf": bot, "количество_карточек": 99,
                                    "карточки": [], "связь_steamid64": "не подтверждена"})
        expect(dialog.locator("[data-check='inventory']")).to_contain_text("не прошёл проверку")
    with page.expect_request("**/api/steam/inventory"):
        dialog.get_by_role("button", name="Получить снимок").click()
    page.keyboard.press("Escape")
    page.locator("#загрузить-профили-steam").click()
    expect(row.locator("button")).to_be_visible()
    row.locator("button").click()
    with page.expect_response("**/api/steam/inventory"):
        pending.pop().continue_()
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    expect(dialog).not_to_contain_text("Карточек в снимке")
    expect(row).not_to_contain_text("Снимок получен")


def test_demo_steam_account_page_shows_synthetic_profiles_as_unverified(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            browser_errors: list[str] = []
            metadata_posts: list[str] = []
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.on("request", lambda request: metadata_posts.append(request.method)
                if urlsplit(request.url).path == "/api/steam/account-metadata" else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Профили Steam").click()
            expect(page.locator("#пустое-состояние-профилей-steam")).to_be_visible()
            expect(page.locator("#форма-меток-профиля-steam")).to_be_hidden()
            expect(page.locator("#список-профилей-steam")).to_be_hidden()
            expect(page.locator("#пояснение-профилей-steam")).to_be_hidden()
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "dashboard-steam-profiles-empty.png"))
            expect(page.locator("#связь-профилей-steam")).to_have_text("Связь со Steam и ASF не проверена.")
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#пустое-состояние-профилей-steam")).to_be_hidden()
            expect(page.locator("#форма-меток-профиля-steam")).to_be_visible()
            expect(page.locator("#список-профилей-steam")).to_be_visible()
            expect(page.locator("#пояснение-профилей-steam")).to_be_visible()
            expect(page.locator("#строки-профилей-steam tr")).to_have_count(2)
            expect(page.locator("#строки-профилей-steam")).to_contain_text(
                "IPC: \u0414\u0435\u043c\u043e IPC",
            )
            expect(page.locator("#строки-профилей-steam")).to_contain_text("ДЕМО: Основные · ДЕМО: Фарм")
            expect(page.locator("#сохранить-метки-профиля-steam")).to_be_disabled()
            assert metadata_posts == []
            page.screenshot(path=str(screenshot_dir / "dashboard-steam-profiles-loaded.png"))
            expect(page.locator("#строки-профилей-steam")).to_contain_text("ДЕМО: Основной профиль")
            expect(page.locator("#строки-профилей-steam")).to_contain_text("DEMO-STEAM-001")
            page.route("**/api/steam/accounts", lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "состояние": "настроено", "режим": "demo", "связь": "не проверена",
                    "аккаунты": [{
                        "имя": "hostile", "отображаемое_имя": "<img src=x onerror=alert(1)>",
                            "steam_id": "76561198000000001", "asf_bot": "safe_bot",
                            "asf_ipc_scope": "demo",
                    }],
                }),
            ))
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#строки-профилей-steam")).to_contain_text(
                "<img src=x onerror=alert(1)>"
            )
            expect(page.locator("#строки-профилей-steam img")).to_have_count(0)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert browser_errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_steam_metadata_rejects_old_form_and_recovers_lost_reply(tmp_path, monkeypatch):
    import dashboard_local

    monkeypatch.setattr(dashboard_local, "get_asf_ipc_scope", lambda _: "not-configured")
    config = tmp_path / "steam_accounts.json"
    metadata = tmp_path / "steam_account_metadata.json"

    def select_owner(number):
        account = {"steam_id": str(76561198000000000 + number), "asf_bot": f"Test{number}", "display_name": "Профиль"}
        config.write_text(json.dumps({"active": "main", "accounts": {"main": account}}), encoding="utf-8")

    select_owner(1)
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            p = browser.new_page(viewport={"width": 1440, "height": 900})
            p.set_default_timeout(5000)
            p.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты")
            p.locator("#форма-доступа summary").click()
            p.locator("#токен").fill(token)
            p.get_by_role("button", name="Обновить состояние").click()
            p.locator("#загрузить-профили-steam").click()
            group = p.locator("#группа-профиля-steam")
            result = p.locator("#статус-меток-профиля-steam")
            save = p.locator("#сохранить-метки-профиля-steam")
            group.fill("Старое значение")
            select_owner(2)
            before = config.read_bytes()
            path = "**/api/steam/account-metadata"
            with p.expect_response(path) as stale:
                save.click()
            assert stale.value.status == 412
            expect(result).to_contain_text("Профиль или метки изменились")
            expect(group).to_have_value("")
            expect(p.locator("#строки-профилей-steam")).to_contain_text("Test2")
            assert not metadata.exists()

            def lose_confirmation(route):
                assert route.fetch().status == 200
                route.abort()

            group.fill("После сбоя")
            p.route(path, lose_confirmation, times=1)
            with p.expect_request(path) as sent:
                save.click()
            assert "if-match" in sent.value.headers
            expect(result).to_contain_text("Список обновлён")
            expect(p.locator("#строки-профилей-steam")).to_contain_text("После сбоя")
            expect(group).to_have_value("После сбоя")
            group.fill("Текущая группа")
            save.click()
            expect(result).to_have_text("Группа и роль сохранены локально.")
            saved_accounts = json.loads(metadata.read_text(encoding="utf-8"))["accounts"]
            saved_main = next(record for record in saved_accounts.values() if record["профиль"] == "main")
            assert saved_main["группа"] == "Текущая группа"
            assert before == config.read_bytes()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_local_steam_profile_labels_save_only_local_metadata(tmp_path, monkeypatch):
    import steam_asf

    config_path = tmp_path / "steam_accounts.json"
    config_path.write_text(json.dumps({
        "active": "main",
        "accounts": {"main": {
            "display_name": "Основной профиль",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
        }},
    }), encoding="utf-8")
    config_before = hashlib.sha256(config_path.read_bytes()).digest()
    asf_calls = []
    for name in (
        "get_bot_status_for_dashboard",
        "check_steam_id_binding_for_dashboard",
        "get_farming_status_for_dashboard",
        "get_inventory_for_dashboard",
    ):
        monkeypatch.setattr(steam_asf, name, lambda *args, _name=name: asf_calls.append(_name))

    token = "local-steam-account-labels-browser-token-0001"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    browser_errors: list[str] = []
    api_paths: list[str] = []
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.on("request", lambda request: api_paths.append(urlsplit(request.url).path))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа > summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            navigation_link(page, "Профили Steam").click()
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#строки-профилей-steam tr")).to_have_count(1)

            page.locator("#группа-профиля-steam").fill("Основные")
            page.locator("#роль-профиля-steam").fill("Фарм")
            page.get_by_role("button", name="Сохранить группу и роль").click()
            expect(page.locator("#статус-меток-профиля-steam")).to_have_text(
                "Группа и роль сохранены локально.",
            )
            expect(page.locator("#строки-профилей-steam")).to_contain_text("Основные · Фарм")
            groups = page.get_by_label("Группа профилей")
            groups.select_option(label="Основные")
            expect(page.locator("#строки-профилей-steam tr:visible")).to_have_count(1)
            saved_metadata = json.loads(
                (tmp_path / "steam_account_metadata.json").read_text(encoding="utf-8")
            )
            assert saved_metadata["version"] == 2
            assert saved_metadata["legacy"] == {}
            assert list(saved_metadata["accounts"].values()) == [{
                "профиль": "main",
                "steam_id": "76561198000000001",
                "asf_bot": "primary-asf",
                "группа": "Основные",
                "роль": "Фарм",
            }]
            assert hashlib.sha256(config_path.read_bytes()).digest() == config_before
            assert not any(path.startswith("/api/steam/asf-") for path in api_paths)
            assert asf_calls == []

            page.evaluate("() => { document.activeElement?.blur(); window.scrollTo(0, 0); }")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-steam-account-groups-desktop.png"),
                full_page=True,
            )
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            expect(page.locator("#форма-меток-профиля-steam")).to_be_visible()
            page.evaluate("() => { document.activeElement?.blur(); window.scrollTo(0, 0); }")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-steam-account-groups-mobile.png"),
                full_page=True,
            )
            page.set_viewport_size({"width": 1440, "height": 1000})

            page.locator("#группа-профиля-steam").fill("<img src=x onerror=alert(1)>")
            page.get_by_role("button", name="Сохранить группу и роль").click()
            expect(page.locator("#статус-меток-профиля-steam")).to_have_text(
                "Группа и роль сохранены локально.",
            )
            expect(page.locator("#строки-профилей-steam")).to_contain_text(
                "<img src=x onerror=alert(1)> · Фарм",
            )
            assert page.locator("#строки-профилей-steam img").count() == 0
            page.locator("tr[data-profile-key='main'] button").click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_contain_text("<img src=x onerror=alert(1)>")
            expect(dialog.locator("img")).to_have_count(0)
            assert asf_calls == []
            inventory = {
                "профиль": "main", "профиль_asf": "primary-asf", "карточки": [],
                "количество_карточек": 0, "связь_steamid64": "не подтверждена",
                "steam_id_из_конфигурации": "76561198000000001",
            }
            page.route("**/api/steam/inventory", lambda route: route.fulfill(json=inventory))
            dialog.get_by_role("button", name="Получить снимок").click()
            expect(dialog).to_contain_text("Карточек в снимке: 0")
            inventory["steam_id_из_конфигурации"] = "76561198000000002"
            dialog.get_by_role("button", name="Получить снимок").click()
            expect(dialog).to_contain_text("не прошёл проверку формата")
            expect(dialog).not_to_contain_text("Карточек в снимке")
            expect(dialog).not_to_contain_text("76561198000000002")
            page.keyboard.press("Escape")
            saved_accounts = json.loads(
                (tmp_path / "steam_account_metadata.json").read_text(encoding="utf-8")
            )["accounts"]
            saved_main = next(record for record in saved_accounts.values() if record["профиль"] == "main")
            assert saved_main["группа"] == "<img src=x onerror=alert(1)>"
            assert hashlib.sha256(config_path.read_bytes()).digest() == config_before

            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not browser_errors, f"Ошибки JavaScript: {browser_errors}"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_steam_legacy_metadata_requires_explicit_confirmation(tmp_path, monkeypatch):
    import steam_asf

    config_path = tmp_path / "steam_accounts.json"
    config_path.write_text(json.dumps({
        "active": "main",
        "accounts": {"main": {
            "display_name": "Основной профиль",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
        }},
    }), encoding="utf-8")
    config_before = config_path.read_bytes()
    metadata_path = tmp_path / "steam_account_metadata.json"
    legacy_bytes = json.dumps({"version": 1, "accounts": {
        "main": {"группа": "Склад", "роль": "Хранитель"},
    }}, ensure_ascii=False).encode("utf-8")
    metadata_path.write_bytes(legacy_bytes)
    asf_calls = []
    for name in (
        "get_bot_status_for_dashboard",
        "check_steam_id_binding_for_dashboard",
        "get_farming_status_for_dashboard",
        "get_inventory_for_dashboard",
    ):
        monkeypatch.setattr(steam_asf, name, lambda *args, _name=name: asf_calls.append(_name))

    token = "local-steam-legacy-labels-browser-token-0001"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    browser_errors: list[str] = []
    api_paths: list[str] = []
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.on("request", lambda request: api_paths.append(urlsplit(request.url).path))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа > summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            navigation_link(page, "Профили Steam").click()
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#строки-профилей-steam tr")).to_have_count(1)

            legacy_panel = page.locator("#подтверждение-старых-меток-steam")
            expect(legacy_panel).to_be_visible()
            expect(legacy_panel).to_contain_text("не применены к текущему профилю")
            group = page.locator("#группа-профиля-steam")
            role = page.locator("#роль-профиля-steam")
            expect(group).to_have_value("")
            expect(role).to_have_value("")
            assert metadata_path.read_bytes() == legacy_bytes
            page.screenshot(path=str(screenshot_dir / "legacy-unconfirmed-1920.png"), full_page=True)

            page.locator("#подготовить-старые-метки-steam").click()
            expect(group).to_have_value("Склад")
            expect(role).to_have_value("Хранитель")
            expect(page.locator("#статус-меток-профиля-steam")).to_contain_text(
                "нажмите «Сохранить группу и роль», чтобы подтвердить привязку",
            )
            page.get_by_role("button", name="Сохранить группу и роль").click()
            expect(page.locator("#статус-меток-профиля-steam")).to_have_text(
                "Группа и роль сохранены локально.",
            )
            expect(legacy_panel).to_be_hidden()

            migrated = json.loads(metadata_path.read_text(encoding="utf-8"))
            assert migrated["version"] == 2
            assert migrated["legacy"] == {}
            assert list(migrated["accounts"].values()) == [{
                "профиль": "main",
                "steam_id": "76561198000000001",
                "asf_bot": "primary-asf",
                "группа": "Склад",
                "роль": "Хранитель",
            }]
            assert metadata_path.with_name(metadata_path.name + ".v1-backup").read_bytes() == legacy_bytes
            assert config_path.read_bytes() == config_before
            assert not any(path.startswith("/api/steam/asf-") for path in api_paths)
            assert asf_calls == []
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.evaluate("() => { document.activeElement?.blur(); window.scrollTo(0, 0); }")
            page.mouse.move(1910, 80)
            page.screenshot(path=str(screenshot_dir / "legacy-confirmed-1920.png"), full_page=True)
            assert not browser_errors, f"Ошибки JavaScript: {browser_errors}"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("response_status", [200, 503])
def test_steam_metadata_save_response_names_prior_profile_after_switch(tmp_path, response_status):
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "first",
        "accounts": {
            "first": {"steam_id": "76561198000000001", "asf_bot": "first-asf"},
            "second": {"steam_id": "76561198000000002", "asf_bot": "second-asf"},
        },
    }), encoding="utf-8")
    token = "steam-metadata-switch-token-0001"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/steam/account-metadata", lambda route: pending.append(route))
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты",
                      wait_until="domcontentloaded")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#строки-профилей-steam tr")).to_have_count(2)
            page.locator("#группа-профиля-steam").fill("Первая группа")
            with page.expect_request(lambda request: "/api/steam/account-metadata" in request.url):
                page.get_by_role("button", name="Сохранить группу и роль").click()
            for _ in range(50):
                if pending:
                    break
                page.wait_for_timeout(10)
            assert len(pending) == 1
            page.locator("#профиль-меток-steam").select_option("second")
            expect(page.locator("#группа-профиля-steam")).to_have_value("")
            with page.expect_response(lambda response: "/api/steam/account-metadata" in response.url):
                pending.pop().fulfill(status=response_status, content_type="application/json",
                                      headers={"ETag": '"' + "1" * 64 + '"'},
                                      body=json.dumps({"группа": "Первая группа", "роль": ""},
                                                      ensure_ascii=False))
            expect(page.locator("#статус-меток-профиля-steam")).to_have_text(
                "Метки ранее выбранного профиля сохранены локально. Метки текущего профиля не менялись."
                if response_status == 200 else
                "Не удалось сохранить метки ранее выбранного профиля. Метки текущего профиля не менялись."
            )
            if response_status == 200:
                expect(page.locator("#строки-профилей-steam tr").first).to_contain_text("Первая группа")
            else:
                expect(page.locator("#строки-профилей-steam tr").first).not_to_contain_text("Первая группа")
            expect(page.locator("#строки-профилей-steam tr").nth(1)).not_to_contain_text("Первая группа")
            expect(page.locator("#группа-профиля-steam")).to_have_value("")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_profile_reload_discards_late_metadata_save_response(tmp_path):
    config_path = tmp_path / "steam_accounts.json"
    config_path.write_text(json.dumps({
        "active": "main",
        "accounts": {"main": {
            "display_name": "Основной профиль",
            "steam_id": "76561198000000001",
            "asf_bot": "primary-asf",
        }},
    }), encoding="utf-8")
    token = "steam-metadata-stale-response-token-0001"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.route("**/api/steam/account-metadata", lambda route: pending.append(route))
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты",
                      wait_until="domcontentloaded")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#строки-профилей-steam tr")).to_have_count(1)

            page.locator("#группа-профиля-steam").fill("Устаревшая группа")
            with page.expect_request(lambda request: "/api/steam/account-metadata" in request.url):
                page.get_by_role("button", name="Сохранить группу и роль").click()
            for _ in range(50):
                if pending:
                    break
                page.wait_for_timeout(10)
            assert len(pending) == 1
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#строки-профилей-steam tr")).to_have_count(1)
            expect(page.locator("#статус-меток-профиля-steam")).to_contain_text(
                "Метки хранятся отдельно"
            )
            with page.expect_response(lambda response: "/api/steam/account-metadata" in response.url):
                pending.pop().fulfill(status=200, content_type="application/json",
                                      body=json.dumps({"группа": "Устаревшая группа", "роль": ""},
                                                      ensure_ascii=False))
            expect(page.locator("#строки-профилей-steam")).not_to_contain_text("Устаревшая группа")
            expect(page.locator("#статус-меток-профиля-steam")).to_contain_text(
                "Метки хранятся отдельно"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_steam_account_search_filters_configured_profiles():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#строки-профилей-steam tr")).to_have_count(2)

            search = page.get_by_role("searchbox", name="Поиск профилей Steam")
            search.fill("DEMO-STEAM-002")

            expect(page.locator("#строки-профилей-steam tr:visible")).to_have_count(1)
            expect(page.locator("#строки-профилей-steam")).to_contain_text("DEMO-STEAM-002")
            expect(page.locator("#строки-профилей-steam tr:visible")).not_to_contain_text("DEMO-STEAM-001")
            expect(page.locator("#статус-профилей-steam")).to_contain_text("Найдено: 1 из 2")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_steam_account_group_filter_and_sort():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})

            def accounts_with_groups(route):
                response = route.fetch()
                payload = response.json()
                first, second = payload["аккаунты"]
                first["группа"] = "Резерв"
                second["группа"] = "Основные"
                third = {**first, "имя": "third", "отображаемое_имя": "Третий",
                         "steam_id": "DEMO-STEAM-003", "группа": ""}
                payload["аккаунты"] = [first, second, third]
                route.fulfill(response=response, json=payload)

            page.route("**/api/steam/accounts", accounts_with_groups)
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты",
                      wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_role("button", name="Загрузить профили").click()
            rows = page.locator("#строки-профилей-steam tr")
            expect(rows).to_have_count(3)

            groups = page.get_by_label("Группа профилей")
            expect(groups.locator("option")).to_have_count(4)
            groups.select_option(label="Основные")
            expect(page.locator("#строки-профилей-steam tr:visible")).to_have_count(1)
            expect(page.locator("#строки-профилей-steam tr:visible")).to_contain_text("Основные")
            groups.select_option(label="Без группы")
            expect(page.locator("#строки-профилей-steam tr:visible")).to_have_count(1)
            expect(page.locator("#строки-профилей-steam tr:visible")).to_contain_text("Третий")

            groups.select_option("all")
            page.get_by_label("Сортировка профилей").select_option("group")
            assert rows.evaluate_all("items => items.map(row => row.dataset.groupName)") == [
                "", "Основные", "Резерв"
            ]
            page.get_by_label("Сортировка профилей").select_option("name-desc")
            names = rows.evaluate_all("items => items.map(row => row.dataset.profileName)")
            assert names == rows.evaluate_all(
                "items => items.map(row => row.dataset.profileName)"
                ".sort((a, b) => -a.localeCompare(b, 'ru'))"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_profiles_use_labeled_cards_on_mobile_without_horizontal_scroll(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path)) / "steam-id-details"
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты",
                wait_until="domcontentloaded",
            )
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_role("button", name="Загрузить профили").click()
            row = page.locator("#строки-профилей-steam tr").first
            expect(row).to_be_visible()
            identifier_cell = row.locator("td").nth(1)
            identifier_details = identifier_cell.locator("details")
            expect(identifier_details.locator("summary")).to_have_text("Показать ID")
            expect(identifier_details.locator("code")).to_be_hidden()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            identifier_details.locator("summary").click()
            expect(identifier_details.locator("code")).to_be_visible()
            expect(identifier_details.locator("code")).to_have_text("DEMO-STEAM-001")
            identifier_details.locator("summary").click()

            labels = row.locator("td").evaluate_all(
                "cells => cells.map(cell => getComputedStyle(cell, '::before').content)"
            )
            assert labels == [
                '"Профиль и ASF"',
                '"SteamID64 из конфигурации"',
                '"Подключение"',
                '"Фарм и уровень"',
                '"Группа и роль"',
                '"Инвентарь"',
                '"Синхронизация и ошибки"',
                '"Связь SteamID64 / ASF"',
            ]
            status_cell = row.locator("td").last
            expect(status_cell.locator(".статус-профиля")).to_have_text("Связь не проверена")
            assert status_cell.evaluate("cell => getComputedStyle(cell).display") == "grid"
            assert float(status_cell.locator(".статус-профиля").evaluate(
                "status => status.getBoundingClientRect().width"
            )) > 70
            dimensions = page.locator(".профили-таблица").evaluate(
                "scroller => ({container: scroller.clientWidth, table: scroller.scrollWidth})"
            )
            assert dimensions["table"] <= dimensions["container"], dimensions
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-steam-profiles-mobile.png"),
                full_page=True,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("viewport_width", [1920, 2560])
def test_steam_profiles_table_fits_wide_desktop_without_horizontal_scroll(viewport_width, tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": viewport_width, "height": 1080})
            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты",
                wait_until="domcontentloaded",
            )
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_role("button", name="Загрузить профили").click()
            identifier_cell = page.locator("#строки-профилей-steam tr").first.locator("td").nth(1)
            identifier_details = identifier_cell.locator("details")
            expect(identifier_details.locator("summary")).to_have_text("Показать ID")
            expect(identifier_details.locator("code")).to_be_hidden()
            identifier_details.locator("summary").click()
            expect(identifier_details.locator("code")).to_have_text("DEMO-STEAM-001")
            identifier_details.locator("summary").click()
            dimensions = page.locator(".профили-таблица").evaluate(
                "scroller => ({container: scroller.clientWidth, table: scroller.querySelector('table').scrollWidth})"
            )
            assert dimensions["table"] <= dimensions["container"], dimensions
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path)) / "steam-id-details"
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(
                path=str(screenshot_dir / f"dashboard-steam-profiles-wide-{viewport_width}.png"),
                full_page=True,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("viewport_width", [1280, 1366, 1440])
def test_steam_profiles_table_keeps_readable_scroll_on_medium_desktop(viewport_width, tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": viewport_width, "height": 900})
            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты",
                wait_until="domcontentloaded",
            )
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_role("button", name="Загрузить профили").click()
            expect(page.locator("#строки-профилей-steam tr").first).to_be_visible()
            dimensions = page.locator(".профили-таблица").evaluate(
                "scroller => ({container: scroller.clientWidth, table: scroller.querySelector('table').scrollWidth})"
            )
            assert dimensions["container"] < dimensions["table"] <= 1240, dimensions
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            expect(page.locator(".профили-таблица")).to_have_attribute("data-scroll-position", "start")
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(
                path=str(screenshot_dir / f"dashboard-steam-profiles-{viewport_width}.png"),
                full_page=True,
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_profiles_table_can_be_scrolled_with_keyboard(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты",
                wait_until="domcontentloaded",
            )
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_role("button", name="Загрузить профили").click()
            scroller = page.locator(".профили-таблица")
            expect(page.locator("#строки-профилей-steam tr").first).to_be_visible()
            expect(scroller).to_have_attribute("role", "region")
            expect(scroller).to_have_attribute("aria-label", "Таблица профилей Steam")
            expect(scroller).to_have_attribute(
                "aria-describedby", "подсказка-прокрутки-профилей-steam"
            )
            expect(scroller).to_have_attribute("tabindex", "0")

            scroller.focus()
            page.keyboard.press("ArrowRight")
            assert scroller.evaluate("element => getComputedStyle(element).outlineWidth") == "3px"
            scroll = scroller.evaluate(
                """element => ({
                    left: element.scrollLeft,
                    width: element.scrollWidth,
                    client: element.clientWidth,
                    focused: document.activeElement === element,
                })"""
            )
            assert scroll["left"] > 0, scroll
            page.keyboard.press("ArrowLeft")
            assert scroller.evaluate("element => element.scrollLeft == 0")
            screenshot_dir = (
                Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
                / "profile-keyboard-scroll"
            )
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            scroller.screenshot(path=str(screenshot_dir / "steam-profiles-keyboard-scroll.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_automation_dashboard_reports_only_confirmed_read_only_states(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-автоматизация",
                wait_until="domcontentloaded",
            )
            page.locator("#сводка").wait_for(state="visible")

            automation = page.locator("[data-page='раздел-автоматизация']")
            expect(page.locator("#заголовок-страницы")).to_have_text("Автоматизация")
            expect(page.get_by_role("link", name="Автоматизация", exact=True)).to_have_attribute(
                "aria-current", "page"
            )
            expect(automation.locator("#статус-автовыдачи")).to_have_text("Выключена")
            expect(automation.locator("#статус-изменения-цен-и-лотов")).to_have_text("Выключено")
            expect(automation.locator("#статус-предпросмотра-цен")).to_have_text(
                "Пробный расчёт"
            )
            expect(automation.locator(".автоматизация-карточка").nth(1).locator("span")).to_have_text(
                "Расчёт ценообразования"
            )
            expect(automation.locator("#статус-автосоздания-лотов")).to_have_text(
                "Не подключено к панели"
            )
            expect(automation.locator("#статус-планировщика")).to_have_text("Не подтверждено")
            expect(automation.locator(".автоматизация-карточка").nth(4).locator("small")).to_have_text(
                "Свежий сигнал не зарегистрирован."
            )
            expect(automation.locator("#очередь-автоматизации")).to_contain_text(
                "События Playerok: готово 1, отложено 0, обрабатывается 0, ручная проверка 1."
            )
            expect(automation.get_by_role("button", name="Проверить предохранитель")).to_have_count(1)
            with page.expect_request("**/api/automation/stop-status") as stop_request:
                automation.get_by_role("button", name="Проверить предохранитель").click()
            request = stop_request.value
            assert request.method == "GET"
            expect(automation.locator("#статус-остановки")).to_contain_text(
                "Предохранитель не активен"
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(path=str(screenshot_dir / "dashboard-automation.png"), full_page=True)

            navigation_link(page, "Цены").click()
            pricing = page.locator("[data-page='раздел-цены']")
            expect(pricing.locator("h2")).to_have_text("Сценарный расчёт цены без изменений")
            expect(pricing.locator("thead th").nth(6)).to_have_text("Цена в сценарии")

            navigation_link(page, "Поставщики").click()
            suppliers_page = page.locator("[data-page='раздел-поставщики']")
            expect(suppliers_page.locator(".card > p").first).to_have_text(
                "Пробное сравнение цен и наличия. Закупки и импорт не выполняются."
            )
            expect(suppliers_page.locator("#статус-модулей, #модули")).to_have_count(0)

            navigation_link(page, "Модули").click()
            modules_page = page.locator("[data-page='раздел-модули']")
            expect(modules_page.locator("#импорт-подписанного-модуля")).to_be_hidden()
            expect(modules_page.locator("#список-доверенных-издателей")).to_be_hidden()
            expect(modules_page.get_by_role("heading", name="Каталог подключаемых модулей")).to_be_visible()
            expect(modules_page.locator("#статус-модулей")).to_have_text(
                "Только просмотр манифестов; код не запускается."
            )
            expect(modules_page.locator("#модули")).to_have_count(1)
            demo_module = modules_page.locator("#модули > .карточка-манифеста").first
            expect(demo_module.get_by_role("heading", name="ДЕМО: пример модуля")).to_be_visible()
            expect(demo_module.get_by_text("Версия 1.0.0", exact=True)).to_be_visible()
            expect(demo_module.locator(".карточка-манифеста-статус")).to_have_text(
                "Только манифест"
            )
            expect(modules_page.locator("#статус-установленных-модулей")).to_have_text(
                "Пока нет подключённых модулей."
            )
            expect(modules_page.locator("#описание-установленных-модулей")).to_have_text(
                "Локальный список ещё не настроен. Каталог справа доступен для ознакомления; установка и запуск пока недоступны."
            )
            module_grid = modules_page.locator(".сетка-модулей")
            assert module_grid.evaluate(
                "node => getComputedStyle(node).gridTemplateColumns.split(' ').length"
            ) == 3
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(path=str(screenshot_dir / "dashboard-module-catalog.png"), full_page=True)
            page.set_viewport_size({"width": 1440, "height": 900})
            assert module_grid.evaluate(
                "node => getComputedStyle(node).gridTemplateColumns.split(' ').length"
            ) == 2
            assert module_grid.locator(".карточка-каталога-модулей").evaluate(
                "node => getComputedStyle(node).gridColumn"
            ) == "1 / -1"
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(path=str(screenshot_dir / "dashboard-module-catalog-medium.png"), full_page=True)
            page.set_viewport_size({"width": 1920, "height": 1080})
            page.screenshot(
                path=str(screenshot_dir / "dashboard-modules-empty-desktop.png"), full_page=True
            )
            page.set_viewport_size({"width": 390, "height": 844})
            assert module_grid.evaluate(
                "node => getComputedStyle(node).gridTemplateColumns.split(' ').length"
            ) == 1
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-modules-empty-mobile.png"), full_page=True
            )

            page.get_by_role("button", name="Светлая тема").click()
            assert page.locator("html").get_attribute("data-theme") == "light"
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.set_viewport_size({"width": 2560, "height": 1440})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_module_catalog_uses_readable_cards_on_desktop_and_mobile(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Модули").click()

            expect(page.locator("#раздел-модули")).to_have_text("Модули")
            card = page.locator("#модули > .карточка-манифеста").first
            expect(card.get_by_role("heading", name="ДЕМО: пример модуля")).to_be_visible()
            expect(card.get_by_text("Версия 1.0.0", exact=True)).to_be_visible()
            expect(card.locator(".карточка-манифеста-статус")).to_have_text("Только манифест")
            expect(card.locator("dt")).to_have_text(["Доверие", "Права", "Зависимости"])
            expect(card.locator("dd")).to_have_text(["Требует проверки", "Нет", "Нет"])
            expect(page.locator("#статус-модулей")).to_contain_text("код не запускается")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert card.locator("dl").evaluate(
                "node => getComputedStyle(node).gridTemplateColumns.split(' ').length"
            ) == 3
            page.screenshot(path=str(screenshot_dir / "dashboard-module-catalog-cards-desktop.png"), full_page=True)

            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert card.locator("dl").evaluate(
                "node => getComputedStyle(node).gridTemplateColumns.split(' ').length"
            ) == 2
            orphan_delta = card.locator("dl").evaluate(
                "node => Math.abs(node.getBoundingClientRect().left + node.getBoundingClientRect().width / 2 - (node.lastElementChild.getBoundingClientRect().left + node.lastElementChild.getBoundingClientRect().width / 2))"
            )
            assert orphan_delta <= 1
            page.screenshot(path=str(screenshot_dir / "dashboard-module-catalog-cards-mobile.png"), full_page=True)
            page.set_viewport_size({"width": 320, "height": 780})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_module_management_actions_are_disabled_and_explained():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Модули").click()

            expect(page.locator("#пояснение-действий-модулей-демо")).to_be_visible()
            expect(page.locator("#загрузить-подготовленные-модули")).to_be_disabled()
            expect(page.locator("#аудит-подготовленных-модулей")).to_be_disabled()
            expect(page.locator("#обновить-подписки-модулей")).to_be_disabled()
            expect(page.locator("#импорт-подписанного-модуля")).to_be_hidden()
            expect(page.locator("#список-доверенных-издателей")).to_be_hidden()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_automation_dashboard_fails_closed_for_incomplete_settings(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.route(
                "**/api/settings",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"только_чтение": True}),
                ),
            )
            page.goto(
                f"http://127.0.0.1:{server.server_port}/#раздел-автоматизация",
                wait_until="domcontentloaded",
            )
            page.locator("#сводка").wait_for(state="visible")
            automation = page.locator("[data-page='раздел-автоматизация']")
            expect(automation.locator("#статус-автовыдачи")).to_have_text("Не подтверждено")
            expect(automation.locator("#статус-изменения-цен-и-лотов")).to_have_text(
                "Не подтверждено"
            )
            expect(page.locator("#обзор-статус-автовыдачи")).to_have_text("Не подтверждено")
            expect(page.locator("#обзор-статус-публикации")).to_have_text("Не подтверждено")
            expect(automation.locator("#пояснение-состояния-автоматизации")).to_contain_text(
                "Настройки режима не подтверждены"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_steam_account_table_shows_synthetic_labels_and_unavailable_runtime_fields(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_role("button", name="Загрузить профили").click()

            header = page.locator(".профили-таблица thead")
            expect(header).to_contain_text("SteamID64")
            expect(header).to_contain_text("Фарм и уровень")
            expect(header).to_contain_text("Группа и роль")
            expect(header).to_contain_text("Инвентарь")
            expect(page.locator("#строки-профилей-steam tr:first-child")).to_contain_text(
                "ДЕМО: Основные · ДЕМО: Фарм"
            )
            expect(page.locator(".пояснение-неполных-данных")).to_contain_text(
                "прочерк не означают нулевой остаток"
            )
            page.screenshot(path=str(tmp_path / "steam-profiles-desktop.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(tmp_path / "steam-profiles-mobile.png"), full_page=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_home_overview_uses_confirmed_data_and_shows_weekly_trend(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = (
        Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
        / "overview-language-simplification"
    )
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            requests = []
            page.on("request", lambda request: requests.append(request.url))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            expect(page.locator("#заголовок-страницы")).to_have_text("Обзор магазина")
            expect(page.locator("#период-обзора")).to_have_value("7d")
            expect(page.locator("#метка-синтетических-данных")).to_be_visible()
            expect(page.locator(".режим-просмотра")).to_contain_text("Все данные синтетические")
            expect(page.locator("#обзор-выручка")).to_contain_text("100")
            expect(page.locator("#обзор-выручка")).to_contain_text("₽")
            expect(page.locator("#обзор-выручка")).not_to_contain_text("RUB")
            expect(page.locator("#обзор-прибыль")).to_contain_text("25")
            expect(page.locator("#обзор-прибыль")).to_contain_text("₽")
            expect(page.locator("#обзор-прибыль")).not_to_contain_text("RUB")
            expect(page.locator("#обзор-прибыль-детали")).to_have_text(
                "После себестоимости и комиссий · маржа 25%."
            )
            expect(page.locator("#обзор-чистая-прибыль")).to_have_text("21,5 ₽")
            expect(page.locator("#обзор-заказы-всего")).to_have_text("3")
            expect(page.locator("#обзор-каталог [data-activity='active'] strong")).to_have_text("3")
            expect(page.locator("#обзор-каталог [data-activity='unknown'] strong")).to_have_text("1")
            expect(page.locator("#обзор-действия")).to_contain_text("Поступление на склад")
            expect(page.locator("#обзор-площадки")).to_contain_text("API поставщиков")
            expect(page.locator("#обзор-заказы-в-работе")).to_have_text("1")
            expect(page.locator("#обзор-заказы-ручная-проверка")).to_have_text("1")
            expect(page.locator("#обзор-выдача-не-подтверждена")).to_have_text("1")
            expect(page.locator("#обзор-заказы-в-работе").locator("xpath=../span")).to_have_text(
                "Заказы в работе"
            )
            expect(page.locator("#обзор-очередь")).to_have_text("1")
            expect(page.locator("#обзор-склад-доступно")).to_have_text("20")
            expect(page.locator("#обзор-площадки")).to_contain_text("Steam / ASF")
            expect(page.locator("#обзор-площадки")).to_contain_text("Не проверено")
            expect(page.locator("#обзор-заказы tbody tr")).to_have_count(3)
            expect(page.locator("#обзор-заказы")).to_contain_text("DEMO1001")
            expect(page.locator("#обзор-сводка-заказов-ядра")).to_contain_text(
                "Счётчики охватывают локально учтённые заказы"
            )
            expect(page.locator("#обзор-сводка-заказов-ядра")).to_contain_text(
                "Журналы FunPay и Playerok показываются отдельно"
            )
            expect(page.locator("#обзор-сводка-заказов-ядра")).not_to_contain_text("торгового реестра")
            expect(page.locator(".обзор-метрики")).not_to_contain_text("SQLite")
            expect(page.locator(".обзор-метрики")).not_to_contain_text("legacy-журналы")
            expect(page.locator("#обзор-предупреждения")).to_contain_text("Есть выдачи без подтверждения: 1.")
            expect(page.locator("#обзор-предупреждения")).not_to_contain_text("торговом ядре")
            expect(page.locator("#обзор-предупреждения")).to_contain_text("ручная проверка")
            expect(page.locator("#обзор-динамика tbody tr")).to_have_count(7)
            expect(page.locator("#метка-синтетических-данных")).to_contain_text("синтетические")
            expect(page.locator("#обзор-выручка")).to_contain_text("100")
            expect(page.locator("#обзор-выручка")).to_contain_text("₽")
            expect(page.locator("#обзор-выручка")).not_to_contain_text("RUB")
            expect(page.locator("#обзор-период-статус")).to_have_text(
                "Период: последние 7 дней."
            )
            expect(page.locator("#обзор-период-статус")).to_have_attribute(
                "aria-live", "polite"
            )
            period_status_box = page.locator("#обзор-период-статус").bounding_box()
            assert period_status_box is not None
            assert period_status_box["width"] <= 1
            assert period_status_box["height"] <= 1
            expect(page.locator("#обзор-период-статус")).to_have_css(
                "position", "absolute"
            )
            expect(page.locator("#обзор-динамика tbody tr")).to_have_count(7)
            expect(page.locator("#обзор-динамика")).to_contain_text("Прибыль")
            assert any("/api/finance?period=7d" in url for url in requests)
            for width, height in ((1920, 1080), (2560, 1440), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if width in (1920, 2560):
                    page.screenshot(
                        path=str(screenshot_dir / f"dashboard-home-{width}.png"),
                        full_page=True,
                    )
            page.screenshot(path=str(screenshot_dir / "dashboard-home-mobile.png"), full_page=True)
            page.route("**/api/finance*", lambda route: route.abort())
            page.get_by_role("button", name="Обновить снимок").click()
            expect(page.locator("#обзор-выручка")).to_have_text("Недоступно")
            expect(page.locator("#обзор-чистая-прибыль")).to_have_text("Нет данных")
            expect(page.locator("#обзор-предупреждения")).to_contain_text(
                "Финансовая сводка временно недоступна."
            )
            page.unroute("**/api/finance*")
            page.route("**/api/orders/summary", lambda route: route.abort())
            page.get_by_role("button", name="Обновить снимок").click()
            for metric in (
                "#обзор-заказы-всего",
                "#обзор-заказы-в-работе",
                "#обзор-заказы-ручная-проверка",
                "#обзор-выдача-не-подтверждена",
            ):
                expect(page.locator(metric)).to_have_text("Неизвестно")
            expect(page.locator("#обзор-сводка-заказов-ядра")).to_contain_text(
                "ноль не подтверждён"
            )
            expect(page.locator("#обзор-предупреждения")).to_contain_text(
                "Число выдач без подтверждения неизвестно."
            )
            page.unroute("**/api/orders/summary")
            page.route("**/api/core/activity?limit=3", lambda route: route.fulfill(json={"действия": []}))
            page.get_by_role("button", name="Обновить снимок").click()
            expect(page.locator("#обзор-действия")).to_contain_text("пока нет действий")
            expect(page.locator("#список-уведомлений button")).to_have_count(6)
            expect(page.locator("#список-уведомлений")).to_contain_text("Открыть склад")
            page.route("**/api/status", lambda route: route.fulfill(status=401, json={}))
            page.get_by_role("button", name="Обновить снимок").click()
            expect(page.locator("#сообщение")).to_contain_text("Токен не принят")
            expect(page.locator("#сводка")).to_be_hidden()
            expect(page.locator('nav[aria-label="Основная навигация"]')).to_be_hidden()
            expect(page.locator("#счётчик-уведомлений")).to_be_hidden()
            expect(page.locator("#список-уведомлений button")).to_have_count(0)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_overview_latest_period_wins_and_order_shortcuts_filter_by_state():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = []
    requests = []
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("request", lambda request: requests.append(request.url))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            net = page.locator("#обзор-чистая-прибыль")
            expect(net).to_have_text("21,5 ₽")
            expect(page.locator("#строки-заказов tr")).to_have_count(3)
            page.route("**/api/finance?period=30d", lambda route: pending.append(route))

            def zero_net(route):
                data = route.fetch().json()
                data["расходы_магазина"]["чистая_прибыль_магазина"] = "0"
                route.fulfill(json=data)

            page.route("**/api/finance?period=90d", zero_net)
            period = page.locator("#период-обзора")
            with page.expect_request("**/api/finance?period=30d"):
                period.select_option("30d")
            expect(net).to_have_text("Загрузка…")
            period.select_option("90d")
            expect(net).to_have_text("0 ₽")
            with page.expect_response("**/api/finance?period=30d"):
                pending.pop().fulfill(status=503, json={})
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(net).to_have_text("0 ₽")
            expect(page.locator("#обзор-период-статус")).to_contain_text("90 дней")
            for path in ("/api/orders/summary", "/api/orders?limit=5", "/api/core/activity?limit=3"):
                assert sum(url.endswith(path) for url in requests) == 1

            for state, order_id in (("in_progress", "DEMO-READY-3001"), ("manual_review", "DEMO-PO-2001"),
                                    ("delivery_uncertain", "DEMO1001")):
                page.locator(f'.обзор-переход[data-order-state="{state}"]').click()
                state_filter = page.locator("#фильтр-состояния-заказов")
                expect(state_filter).to_be_focused()
                expect(state_filter).to_have_value(state)
                rows = page.locator("#строки-заказов tr")
                expect(rows).to_have_count(1)
                expect(rows).to_contain_text(order_id)
                navigation_link(page, "Главная").click()
                expect(period).to_have_value("90d")
            page.locator("#обзор-очередь-playerok").click()
            expect(page.locator("#раздел-очереди")).to_be_visible()
            expect(page.locator("#queue-review-source")).to_have_value("playerok")
            expect(page.locator("#queue-review-state")).to_have_value("manual_review")
            expect(page.locator("#queue-review-load")).to_be_focused()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_overview_refresh_ignores_outdated_settings_logs_and_inventory():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = {}

    def hold_first(route):
        url = route.request.url
        if url in pending:
            route.fulfill(status=503, json={})
        else:
            pending[url] = route

    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            for path in ("settings", "logs", "core/activity?limit=3"):
                page.route(f"**/api/{path}", hold_first)
            with page.expect_request("**/api/logs"):
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.get_by_role("button", name="Обновить снимок").click()
            expect(page.locator("#обзор-действия")).to_contain_text("временно недоступен")
            expect(page.locator("#статус-настроек")).to_contain_text("временно недоступны")
            expect(page.locator("#статус-журналов")).to_contain_text("временно недоступен")
            assert len(pending) == 3
            for url, route in pending.items():
                with page.expect_response(url):
                    route.fulfill(response=route.fetch())
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(page.locator("#обзор-статус-автовыдачи")).to_have_text("Не подтверждено")
            expect(page.locator("#обзор-действия")).to_contain_text("временно недоступен")
            expect(page.locator("#статус-журналов")).to_contain_text("временно недоступен")
            expect(page.locator("#список-журналов")).to_be_empty()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_overview_order_status_is_compact_and_wraps(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1500, "height": 1000})

            def insert_long_order_status(route):
                response = route.fetch()
                payload = response.json()
                payload["заказы"][0]["состояние"] = "delivery_uncertain"
                route.fulfill(response=response, body=json.dumps(payload, ensure_ascii=False))

            page.route("**/api/orders?*", insert_long_order_status)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            status_cell = page.locator("#обзор-заказы tbody tr:first-child td:nth-child(3)")
            expect(status_cell).to_have_text("Выдача не подтверждена")
            expect(status_cell).to_have_attribute("title", "Результат выдачи не подтверждён")

            measurements = status_cell.evaluate("""element => {
              const style = getComputedStyle(element);
              return {
                whiteSpace: style.whiteSpace,
                height: element.getBoundingClientRect().height,
              };
            }""")
            assert measurements["whiteSpace"] == "normal", measurements
            assert measurements["height"] >= 55, measurements
            page.screenshot(
                path=str(screenshot_dir / "dashboard-order-status-wrap.png"), full_page=True
            )
            page.set_viewport_size({"width": 1440, "height": 900})
            page.locator("#обзор-заказы").evaluate("""element => {
                element.style.fontFamily = 'Verdana, system-ui';
                element.style.letterSpacing = '0.9px';
                element.querySelector('tbody td:nth-child(2)').textContent = 'W'.repeat(48);
            }""")
            assert page.locator("#обзор-заказы .таблица-прокрутка").evaluate(
                "element => element.scrollWidth <= element.clientWidth + 1"
            )
            expect(page.locator("#обзор-заказы").get_by_role("columnheader", name="Количество")).to_be_visible()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_overview_includes_aggregate_supplier_status():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def добавить_сводный_статус_поставщиков(route):
        response = route.fetch()
        payload = response.json()
        payload["компоненты"].append({
            "имя": "API поставщиков",
            "состояние": "ошибка",
            "подробности": "Проверка API завершилась ошибкой.",
        })
        route.fulfill(
            response=response,
            body=json.dumps(payload, ensure_ascii=False),
        )

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.route("**/api/status", добавить_сводный_статус_поставщиков)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            expect(page.locator("#обзор-площадки")).to_contain_text("API поставщиков")
            expect(page.locator("#обзор-площадки")).to_contain_text("Ошибка")
            expect(page.locator("#состояние-сервисов")).to_have_text(
                "Снимок сервисов: ошибка"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_home_priority_layout_is_compact_desktop_and_stacks_on_mobile(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    browser_errors: list[str] = []

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            expect(page.locator("#метка-синтетических-данных")).to_be_visible()
            expect(page.locator("#обзор-выручка")).to_contain_text("100")
            expect(page.locator("#обзор-выручка")).to_contain_text("₽")
            expect(page.locator("#обзор-выручка")).not_to_contain_text("RUB")
            expect(page.locator("#обзор-прибыль")).to_contain_text("25")
            expect(page.locator("#обзор-прибыль")).to_contain_text("₽")
            expect(page.locator("#обзор-прибыль")).not_to_contain_text("RUB")
            expect(page.locator("#обзор-заказы tbody tr")).to_have_count(3)

            for width, height in ((1440, 900), (1920, 1080), (2560, 1440)):
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate("""async () => {
                  await document.fonts.ready;
                  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                }""")
                expect(page.locator(".подсказка-таблиц")).to_be_hidden()
                layout = page.evaluate("""() => {
                  const orders = document.querySelector('#обзор-заказы').getBoundingClientRect();
                  const trend = document.querySelector('.обзор-тренд').getBoundingClientRect();
                  const main = document.querySelector('.рабочая-область').getBoundingClientRect();
                  const metrics = document.querySelector('.обзор-метрики');
                  const metricsRect = metrics.getBoundingClientRect();
                  const metricCards = [...metrics.querySelectorAll('.обзор-метрика')];
                  const fifth = metricCards[4].getBoundingClientRect();
                  const last = metricCards.at(-1).getBoundingClientRect();
                  return {
                    overflow: document.documentElement.scrollWidth > window.innerWidth,
                    orders: {left: orders.left, top: orders.top, right: orders.right,
                             bottom: orders.bottom, width: orders.width, height: orders.height},
                    trend: {left: trend.left, top: trend.top, right: trend.right,
                            bottom: trend.bottom, width: trend.width, height: trend.height},
                    mainWidth: main.width,
                    metricTracks: getComputedStyle(metrics).gridTemplateColumns.split(' ').length,
                    metricLeftMargin: fifth.left - metricsRect.left,
                    metricRightMargin: metricsRect.right - last.right,
                    metricWidthsMatch: Math.abs(metricCards[0].getBoundingClientRect().width
                      - metricCards[3].getBoundingClientRect().width) < 1.5
                      && Math.abs(fifth.width - last.width) < 1.5,
                    metricRows: Math.abs(metricCards[0].getBoundingClientRect().top
                      - metricCards[3].getBoundingClientRect().top) < 1.5
                      && fifth.top > metricCards[3].getBoundingClientRect().bottom
                      && Math.abs(fifth.top - last.top) < 1.5,
                    trendChartViewBox: document.querySelector('#обзор-динамика svg').getAttribute('viewBox'),
                    ordersTrendHeightDelta: Math.abs(orders.height - trend.height),
                  };
                }""")
                assert layout["overflow"] is False
                assert abs(layout["orders"]["top"] - layout["trend"]["top"]) < 12
                assert layout["trendChartViewBox"] == "0 0 760 170"
                assert layout["metricTracks"] == 12
                assert layout["metricWidthsMatch"] is True, layout
                assert layout["metricRows"] is True, layout
                assert abs(layout["metricLeftMargin"]) <= 1.5
                assert abs(layout["metricLeftMargin"] - layout["metricRightMargin"]) <= 1.5
                assert layout["ordersTrendHeightDelta"] <= 64
                assert max(layout["orders"]["bottom"], layout["trend"]["bottom"]) <= height, layout
                assert layout["orders"]["right"] < layout["trend"]["left"]
                assert layout["orders"]["width"] >= layout["mainWidth"] * 0.38
                assert layout["trend"]["width"] >= layout["mainWidth"] * 0.38
                if width == 2560:
                    assert layout["mainWidth"] >= 2100, layout
                page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(
                    path=str(screenshot_dir / f"overview-redesign-dark-{width}.png"),
                    full_page=True,
                )

            page.set_viewport_size({"width": 1628, "height": 887})
            compact_layout = page.evaluate("""() => {
              const header = document.querySelector('.верхняя-панель');
              const brand = document.querySelector('.бренд-приложения').getBoundingClientRect();
              const controls = document.querySelector('.кнопки-панели').getBoundingClientRect();
              const metrics = document.querySelector('.обзор-метрики');
              return {
                overflow: document.documentElement.scrollWidth > window.innerWidth,
                brandAndControlsAligned: Math.abs((brand.top + brand.bottom) / 2 - (controls.top + controls.bottom) / 2) <= 2,
                controlsSingleRow: controls.height <= 40,
                controlsInsideHeader: controls.right <= header.getBoundingClientRect().right,
                metricTracks: getComputedStyle(metrics).gridTemplateColumns.split(' ').length,
              };
            }""")
            assert compact_layout["overflow"] is False
            assert compact_layout["brandAndControlsAligned"] is True, compact_layout
            assert compact_layout["controlsSingleRow"] is True, compact_layout
            assert compact_layout["controlsInsideHeader"] is True, compact_layout
            assert compact_layout["metricTracks"] == 12, compact_layout
            page.screenshot(
                path=str(screenshot_dir / "overview-redesign-compact-window-1628.png"),
                full_page=True,
            )

            page.set_viewport_size({"width": 1024, "height": 900})
            tablet_metrics = page.evaluate("""() => {
              const grid = document.querySelector('.обзор-метрики');
              const bounds = grid.getBoundingClientRect();
              const cards = [...grid.querySelectorAll('.обзор-метрика')]
                .map(card => card.getBoundingClientRect());
              return {
                tracks: getComputedStyle(grid).gridTemplateColumns.split(' ').length,
                lastLeftMargin: cards.at(-2).left - bounds.left,
                lastRightMargin: bounds.right - cards.at(-1).right,
                widthsMatch: cards.every(card => Math.abs(cards[0].width - card.width) < 1.5),
                overflow: document.documentElement.scrollWidth > window.innerWidth,
              };
            }""")
            assert tablet_metrics["tracks"] == 4
            assert tablet_metrics["widthsMatch"] is True
            assert abs(tablet_metrics["lastLeftMargin"] - tablet_metrics["lastRightMargin"]) <= 1.5
            assert tablet_metrics["overflow"] is False
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=str(screenshot_dir / "dashboard-kpi-balance-1024.png"), full_page=True)

            page.locator("#переключить-тему").click()
            expect(page.locator("html")).to_have_attribute("data-theme", "light")
            for width, height in ((1920, 1080), (2560, 1440)):
                page.set_viewport_size({"width": width, "height": height})
                layout = page.evaluate("""() => {
                  const orders = document.querySelector('#обзор-заказы').getBoundingClientRect();
                  const trend = document.querySelector('.обзор-тренд').getBoundingClientRect();
                  return {
                    overflow: document.documentElement.scrollWidth > window.innerWidth,
                    ordersTop: orders.top,
                    ordersRight: orders.right,
                    trendLeft: trend.left,
                    trendTop: trend.top,
                    ordersWidth: orders.width,
                    trendWidth: trend.width,
                    mainWidth: document.querySelector('.рабочая-область').getBoundingClientRect().width,
                    trendChartViewBox: document.querySelector('#обзор-динамика svg').getAttribute('viewBox'),
                    ordersTrendHeightDelta: Math.abs(orders.height - trend.height),
                  };
                }""")
                assert layout["overflow"] is False
                assert abs(layout["ordersTop"] - layout["trendTop"]) < 12
                assert layout["trendChartViewBox"] == "0 0 760 170"
                assert layout["ordersTrendHeightDelta"] <= 64
                assert layout["ordersRight"] < layout["trendLeft"]
                assert layout["ordersWidth"] >= layout["mainWidth"] * 0.38
                assert layout["trendWidth"] >= layout["mainWidth"] * 0.38
                page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(
                    path=str(screenshot_dir / f"overview-redesign-light-{width}.png"),
                    full_page=True,
                )

            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("window.scrollTo(0, 0)")
            mobile_layout = page.evaluate("""() => {
              const orders = document.querySelector('#обзор-заказы').getBoundingClientRect();
              const trend = document.querySelector('.обзор-тренд').getBoundingClientRect();
              return {
                overflow: document.documentElement.scrollWidth > window.innerWidth,
                stacked: trend.top >= orders.bottom - 1,
                chartHeight: document.querySelector('#обзор-динамика svg').getBoundingClientRect().height,
                chartFontSize: Number.parseFloat(getComputedStyle(
                  document.querySelector('#обзор-динамика svg text')
                ).fontSize),
                gridColumns: getComputedStyle(document.querySelector('#сводка .обзор-сетка'))
                  .gridTemplateColumns.trim().split(' ').filter(Boolean).length,
                metricColumns: getComputedStyle(document.querySelector('.обзор-метрики'))
                  .gridTemplateColumns.trim().split(' ').filter(Boolean).length,
              };
            }""")
            assert mobile_layout["overflow"] is False
            assert mobile_layout["stacked"] is True
            assert mobile_layout["chartHeight"] >= 105
            assert mobile_layout["chartFontSize"] >= 18
            assert mobile_layout["gridColumns"] == 1
            assert mobile_layout["metricColumns"] == 2
            for width in (320, 360, 390, 430):
                page.set_viewport_size({"width": width, "height": 844})
                metric_layout = page.evaluate("""() => {
                  const grid = document.querySelector('.обзор-метрики');
                  const bounds = grid.getBoundingClientRect();
                  const cards = [...grid.querySelectorAll('.обзор-метрика')]
                    .map(card => card.getBoundingClientRect());
                  const last = cards.at(-1);
                  const previous = cards.at(-2);
                  return {
                    overflow: document.documentElement.scrollWidth > window.innerWidth,
                    rowDelta: Math.abs(previous.top - last.top),
                    widthDelta: Math.abs(previous.width - last.width),
                    leftDelta: Math.abs(previous.left - bounds.left),
                    rightDelta: Math.abs(bounds.right - last.right),
                  };
                }""")
                assert metric_layout["overflow"] is False, metric_layout
                assert metric_layout["rowDelta"] <= 1.5, metric_layout
                assert metric_layout["widthDelta"] <= 1.5, metric_layout
                assert metric_layout["leftDelta"] <= 1.5, metric_layout
                assert metric_layout["rightDelta"] <= 1.5, metric_layout
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(screenshot_dir / "overview-redesign-mobile.png"), full_page=True)
            page.screenshot(
                path=str(screenshot_dir / "dashboard-home-kpi-mobile.png"),
                full_page=True,
            )
            assert browser_errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_services_snapshot_wraps_below_heading_on_mobile(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir = screenshot_dir / "mobile-snapshot-heading"
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            snapshot = page.locator("#обзор-снимок")
            expect(snapshot).to_contain_text("Снимок:")
            displayed_snapshot_time = snapshot.inner_text()
            raw_snapshot_time = snapshot.get_attribute("title")
            assert displayed_snapshot_time.endswith(" UTC"), displayed_snapshot_time
            formatted_time = displayed_snapshot_time.removeprefix("Снимок: ").removesuffix(" UTC")
            assert "T" not in formatted_time, formatted_time
            assert raw_snapshot_time and "T" in raw_snapshot_time, raw_snapshot_time

            for width in (320, 360, 390, 430):
                page.set_viewport_size({"width": width, "height": 844})
                layout = page.evaluate("""() => {
                  const heading = document.querySelector('#обзор-снимок').previousElementSibling;
                  const snapshot = document.querySelector('#обзор-снимок');
                  const text = document.createRange();
                  text.selectNodeContents(snapshot);
                  const headingRect = heading.getBoundingClientRect();
                  const snapshotRect = snapshot.getBoundingClientRect();
                  return {
                    overflow: document.documentElement.scrollWidth > window.innerWidth,
                    headingBottom: headingRect.bottom,
                    snapshotTop: snapshotRect.top,
                    snapshotLines: text.getClientRects().length,
                  };
                }""")
                assert layout["overflow"] is False, layout
                assert layout["headingBottom"] <= layout["snapshotTop"] + 1, layout
                assert layout["snapshotLines"] == 1, layout

            page.screenshot(
                path=str(screenshot_dir / "dashboard-overview-service-snapshot-mobile.png"),
                full_page=True,
            )

            page.set_viewport_size({"width": 1280, "height": 900})
            desktop = page.evaluate("""() => {
              const heading = document.querySelector('#обзор-снимок').previousElementSibling;
              const snapshot = document.querySelector('#обзор-снимок');
              const headingRect = heading.getBoundingClientRect();
              const snapshotRect = snapshot.getBoundingClientRect();
              return {
                overflow: document.documentElement.scrollWidth > window.innerWidth,
                sameRow: headingRect.top < snapshotRect.bottom
                  && snapshotRect.top < headingRect.bottom,
                afterHeading: snapshotRect.left >= headingRect.right,
              };
            }""")
            assert desktop["overflow"] is False, desktop
            assert desktop["sameRow"] is True, desktop
            assert desktop["afterHeading"] is True, desktop
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_home_draws_confirmed_daily_revenue_and_profit_chart(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.route(
                "**/api/finance?period=7d",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "статус": "готово",
                        "период": "7d",
                        "заказов": 3,
                        "валюта": "RUB",
                        "выручка": "270",
                        "себестоимость": "200",
                        "комиссия": "40",
                        "прибыль": "30",
                        "маржа_процентов": "11.11",
                        "товары": [],
                        "площадки": [],
                        "поставщики": [],
                        "группы_обрезаны": False,
                        "причина": None,
                        "динамика": [
                            {"дата": "2025-12-30", "заказов": 1, "выручка": "100", "прибыль": "30"},
                            {"дата": "2025-12-31", "заказов": 1, "выручка": "70", "прибыль": "-20"},
                            {"дата": "2026-01-01", "заказов": 1, "выручка": "100", "прибыль": "20"},
                        ],
                    }, ensure_ascii=False),
                ),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            page.locator("#период-обзора").select_option("7d")

            chart = page.locator("#обзор-динамика svg")
            chart.wait_for(timeout=2000)
            assert chart.get_attribute("role") == "img"
            assert chart.get_attribute("aria-label") == "Выручка и прибыль по дням (₽)"
            assert page.locator("#обзор-динамика .столбец-выручки").count() == 3
            assert page.locator("#обзор-динамика .столбец-прибыли").count() == 3
            assert page.locator("#обзор-динамика .отрицательная-прибыль").count() == 1
            axis_dates = chart.locator('g[role="listitem"] > text').evaluate_all(
                "nodes => nodes.map(node => ({"
                "label: node.firstChild?.textContent, "
                "iso: node.querySelector('title')?.textContent"
                "}))"
            )
            assert axis_dates == [
                {"label": "30 дек.", "iso": "2025-12-30"},
                {"label": "31 дек.", "iso": "2025-12-31"},
                {"label": "1 янв.", "iso": "2026-01-01"},
            ]
            daily_details = page.locator("#обзор-динамика details")
            expect(daily_details).to_have_count(1)
            expect(daily_details).not_to_have_attribute("open", "")
            expect(daily_details.locator("summary")).to_have_text("Подробности по дням")
            assert page.locator("#обзор-динамика tbody tr").count() == 3
            daily_details.locator("summary").click()
            expect(daily_details).to_have_attribute("open", "")
            daily_dates = page.locator("#обзор-динамика tbody").inner_text()
            assert daily_dates.count("2025-12-") == 2
            assert daily_dates.count("2026-01-") == 1
            expect(page.locator("#обзор-динамика")).to_contain_text("-20")
            expect(page.locator("#обзор-динамика")).to_contain_text("₽")
            expect(page.locator("#обзор-динамика")).not_to_contain_text("RUB")
            card_widths = page.evaluate("""() => ({
              orders: document.querySelector('#обзор-заказы').getBoundingClientRect().width,
              trend: document.querySelector('#обзор-динамика').closest('section').getBoundingClientRect().width
            })""")
            assert card_widths["trend"] >= card_widths["orders"] * 0.95
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            trend_scroller = page.locator("#обзор-динамика .таблица-прокрутка")
            date_cell = page.locator("#обзор-динамика tbody tr:first-child td:first-child")
            def геометрия_финансовой_таблицы():
                return page.evaluate("""() => {
                  const scroller = document.querySelector('#обзор-динамика .таблица-прокрутка');
                  const dateHeader = document.querySelector('#обзор-динамика thead th:first-child');
                  const date = document.querySelector('#обзор-динамика tbody tr:first-child td:first-child');
                  const profit = document.querySelector('#обзор-динамика tbody tr:first-child td:last-child');
                  const bounds = element => {
                    const rect = element.getBoundingClientRect();
                    return {left: rect.left, right: rect.right};
                  };
                  const opaque = element => {
                    const canvas = document.createElement('canvas');
                    canvas.width = canvas.height = 1;
                    const context = canvas.getContext('2d', {willReadFrequently: true});
                    context.fillStyle = getComputedStyle(element).backgroundColor;
                    context.fillRect(0, 0, 1, 1);
                    return context.getImageData(0, 0, 1, 1).data[3] === 255;
                  };
                  const headers = [...document.querySelectorAll('#обзор-динамика thead th')];
                  const headerRects = headers.map(header => header.getBoundingClientRect());
                  const noPartialHeaders = headerRects.every((rect, index) =>
                    index === 0 || headerRects[index - 1].right <= rect.left + 1);
                  return {
                    scroller: bounds(scroller),
                    dateHeader: bounds(dateHeader),
                    date: bounds(date),
                    profit: bounds(profit),
                    position: getComputedStyle(date).position,
                    dateHeaderPosition: getComputedStyle(dateHeader).position,
                    dateOpaque: opaque(date),
                    noPartialHeaders,
                    scrollCueOnPinnedDate: getComputedStyle(date).boxShadow.includes('inset'),
                    scrollPosition: scroller.getAttribute('data-scroll-position'),
                    horizontalScroll: scroller.scrollLeft,
                    scrollerWidth: scroller.clientWidth,
                    scrollWidth: document.documentElement.scrollWidth,
                    viewportWidth: window.innerWidth
                  };
                }""")

            for mobile_width in (360, 375, 390, 430):
                page.set_viewport_size({"width": mobile_width, "height": 844})
                assert trend_scroller.evaluate("el => el.scrollWidth > el.clientWidth")
                trend_scroller.evaluate("el => { el.scrollIntoView({block: 'center'}); el.scrollLeft = el.scrollWidth; }")
                expect(trend_scroller).to_have_attribute("data-scroll-position", "end")
                geometry = геометрия_финансовой_таблицы()
                assert geometry["position"] == "sticky"
                assert geometry["horizontalScroll"] > 0
                assert geometry["dateOpaque"]
                assert geometry["noPartialHeaders"], f"{mobile_width=}: {geometry}"
                assert geometry["dateHeaderPosition"] == "static"
                assert geometry["date"]["left"] >= geometry["scroller"]["left"] - 1
                assert geometry["profit"]["right"] <= geometry["scroller"]["right"] + 1
                assert geometry["date"]["right"] <= geometry["profit"]["left"]
                assert geometry["scrollWidth"] <= geometry["viewportWidth"]
                assert geometry["scrollPosition"] == "end"
                assert geometry["scrollCueOnPinnedDate"]

                if mobile_width == 390:
                    page.screenshot(
                        path=str(screenshot_dir / "dashboard-financial-date-sticky-mobile-dark.png"),
                        full_page=True,
                    )
                page.locator("#переключить-тему").click()
                light_geometry = геометрия_финансовой_таблицы()
                assert page.locator("html").get_attribute("data-theme") == "light"
                assert light_geometry["dateOpaque"]
                assert light_geometry["dateHeaderPosition"] == "static"
                assert light_geometry["scrollCueOnPinnedDate"]
                if mobile_width == 390:
                    page.screenshot(
                        path=str(screenshot_dir / "dashboard-financial-date-sticky-mobile-light.png"),
                        full_page=True,
                    )
                page.locator("#переключить-тему").click()

            for desktop_width in (1151, 1181):
                page.set_viewport_size({"width": desktop_width, "height": 1000})
                trend_scroller.evaluate("el => { el.scrollLeft = 0; }")
                assert date_cell.evaluate("el => getComputedStyle(el).position") == "static"
                overview_columns = page.locator(".обзор-сетка").evaluate(
                    "el => getComputedStyle(el).gridTemplateColumns.split(' ').length"
                )
                assert overview_columns == 1, f"{desktop_width=}: {overview_columns=}"
                assert trend_scroller.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            page.screenshot(path=str(tmp_path / "dashboard-financial-chart.png"), full_page=True)

            page.route(
                "**/api/finance?period=30d",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({
                        "статус": "готово",
                        "период": "30d",
                        "заказов": 1,
                        "валюта": "RUB",
                        "выручка": "100",
                        "себестоимость": "60",
                        "комиссия": "10",
                        "прибыль": "30",
                        "маржа_процентов": "30",
                        "товары": [],
                        "площадки": [],
                        "поставщики": [],
                        "группы_обрезаны": False,
                        "причина": None,
                        "динамика": [
                            {"дата": "2026-99-99", "заказов": 1, "выручка": "100", "прибыль": "30"},
                        ],
                    }, ensure_ascii=False),
                ),
            )
            page.locator("#период-обзора").select_option("30d")
            expect(page.locator("#обзор-динамика svg")).to_have_count(0)
            expect(page.locator("#обзор-динамика")).to_contain_text(
                "значения периода требуют сверки"
            )
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_home_surfaces_component_warnings_without_local_details():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.route("**/api/status", lambda route: route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({
                    "состояние": "предупреждение",
                    "очередь": None,
                    "ошибки": None,
                    "сводка_очереди": None,
                    "доступные_сеты": None,
                    "записи_заказов_funpay": None,
                    "сводка_склада_ядра": None,
                    "компоненты": [{
                        "имя": "Резервная копия",
                        "состояние": "предупреждение",
                        "задержка_мс": None,
                        "подробности": "Локальный путь: C:/CardBot/private-backup.scbkp",
                    }],
                }, ensure_ascii=False),
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            expect(page.locator("#обзор-предупреждения")).to_contain_text(
                "Резервная копия: состояние требует внимания."
            )
            expect(page.locator("#обзор-предупреждения")).not_to_contain_text(
                "C:/CardBot/private-backup.scbkp"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_navigation_returns_page_to_top_after_scrolling():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1648, "height": 907})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            # Keep the navigation scroll-reset check independent of page content height.
            page.evaluate("document.body.style.minHeight = '200vh'")
            navigation_link(page, "Профили Steam").click()
            expect(page.locator("[data-page='раздел-steam-аккаунты']")).to_be_visible()
            page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
            previous_scroll = page.evaluate("window.scrollY")
            assert previous_scroll > 0

            automation_link = navigation_link(page, "Автоматизация")
            automation_link.click()
            expect(automation_link).to_have_attribute("aria-current", "page")
            assert page.evaluate("window.scrollY") == 0
            heading_geometry = page.locator("#раздел-автоматизация").evaluate("""heading => ({
              top: heading.getBoundingClientRect().top,
              headerBottom: document.querySelector('.верхняя-панель').getBoundingClientRect().bottom,
            })""")
            assert heading_geometry["top"] >= heading_geometry["headerBottom"]
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_analytics_hub_opens_existing_read_only_sections_without_mutations(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            mutations = []
            page.on(
                "request",
                lambda request: mutations.append((request.method, request.url))
                if request.method not in {"GET", "HEAD"} else None,
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            finance_links = page.locator('[data-nav-group="финансы"] a').all_text_contents()
            supplier_links = page.locator('[data-nav-group="поставщики"] a').all_text_contents()
            module_links = page.locator('[data-nav-group="модули"] a').all_text_contents()
            assert [label.strip() for label in finance_links] == ["Цены", "Аналитика", "Финансы"]
            assert [label.strip() for label in supplier_links] == ["Поставщики"]
            assert [label.strip() for label in module_links] == [
                "Модули",
                "Помощник администратора",
            ]
            navigation_link(page, "Аналитика").click()

            analytics = page.locator('[data-page="раздел-аналитика"]')
            expect(analytics).to_be_visible()
            expect(analytics.locator(".карточка-источника-аналитики")).to_have_count(5)
            expect(analytics).to_contain_text("Новые расчёты здесь не выполняются")
            source_grid = analytics.locator(".аналитика-источники")

            def assert_last_card_centered():
                grid_box = source_grid.bounding_box()
                card_box = analytics.locator(
                    ".карточка-источника-аналитики"
                ).last.bounding_box()
                assert grid_box is not None and card_box is not None
                assert abs(
                    card_box["x"] + card_box["width"] / 2
                    - grid_box["x"] - grid_box["width"] / 2
                ) <= 1

            assert_last_card_centered()
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshot_dir / "dashboard-analytics-hub-desktop.png"), full_page=True)
            for width, height in ((1920, 1080), (2560, 1440)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert_last_card_centered()
                page.screenshot(
                    path=str(screenshot_dir / f"dashboard-analytics-hub-{width}.png"),
                    full_page=True,
                )
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert_last_card_centered()
            page.screenshot(path=str(screenshot_dir / "dashboard-analytics-hub-mobile.png"), full_page=True)

            destinations = (
                ("Открыть финансовый отчёт", "раздел-финансы", "Финансы"),
                ("Открыть список заказов", "раздел-заказы", "Заказы магазина"),
                ("Открыть склад", "раздел-склад", "Остатки склада торгового ядра"),
                ("Открыть снимки рынка", "раздел-рынок", "Рыночные снимки"),
                ("Открыть сравнение поставщиков", "раздел-поставщики", "Поставщики"),
            )
            for link_name, page_id, heading in destinations:
                analytics.get_by_role("link", name=link_name, exact=True).click()
                expect(page.locator(f"#{page_id}")).to_be_visible()
                expect(page.locator("#заголовок-страницы")).to_have_text(heading)
                expect(page.locator(f'nav a[href="#{page_id}"]')).to_have_attribute("aria-current", "page")
                expect(page.locator("#основное-содержимое")).to_be_focused()
                page.get_by_label("Группа разделов").select_option("финансы")
                navigation_link(page, "Аналитика").click()
                expect(analytics).to_be_visible()

            assert mutations == []
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_pages_theme_and_sidebar_preferences_are_persistent():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            orders_link = navigation_link(page, "Заказы")
            orders_link.click()
            expect(page.locator("#раздел-заказы").locator("xpath=ancestor::section[contains(@class,'страница')]")).to_be_visible()
            expect(page.locator("#раздел-каталог").locator("xpath=ancestor::section[contains(@class,'страница')]")).to_be_hidden()
            expect(orders_link).to_have_attribute("aria-current", "page")

            theme_button = page.get_by_role("button", name="Светлая тема")
            theme_button.click()
            expect(page.locator("html")).to_have_attribute("data-theme", "light")
            page.reload()
            page.locator("#сводка").wait_for(state="visible")
            expect(page.locator("html")).to_have_attribute("data-theme", "light")
            expect(page.locator("#раздел-заказы").locator("xpath=ancestor::section[contains(@class,'страница')]")).to_be_visible()

            collapse_button = page.get_by_role("button", name="Свернуть меню")
            collapse_button.click()
            expect(page.locator("body")).to_have_attribute("data-sidebar", "collapsed")
            expect(page.get_by_role("link", name="Заказы", exact=True)).to_be_visible()
            page.reload()
            page.locator("#сводка").wait_for(state="visible")
            expect(page.locator("body")).to_have_attribute("data-sidebar", "collapsed")
            for viewport in ({"width": 1920, "height": 1080}, {"width": 2560, "height": 1440}):
                page.set_viewport_size(viewport)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_colors_follow_selected_theme(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            page.evaluate(
                """() => {
                  const fixture = document.createElement('div');
                  fixture.id = 'тестовая-диаграмма-темы';
                  fixture.className = 'финансовая-диаграмма';
                  fixture.innerHTML = '<svg><text id="пример-текста"></text>' +
                    '<line id="пример-оси" class="ось-прибыли"></line>' +
                    '<rect id="пример-полосы" class="полоса-фона"></rect>' +
                    '<rect id="пример-прибыли" class="положительная-прибыль"></rect>' +
                    '<rect id="пример-убытка" class="отрицательная-прибыль"></rect></svg>';
                  document.body.append(fixture);
                }"""
            )
            screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshot_dir.mkdir(parents=True, exist_ok=True)

            for theme in ("dark", "light"):
                if theme == "light":
                    page.get_by_role("button", name="Светлая тема").click()
                colors = page.evaluate(
                    """() => {
                      const element = selector => {
                        const match = document.querySelector(selector);
                        if (!match) throw new Error(`Не найден элемент проверки темы: ${selector}`);
                        return match;
                      };
                      const color = selector => getComputedStyle(element(selector)).color;
                      const background = selector => getComputedStyle(element(selector)).backgroundColor;
                      const border = selector => getComputedStyle(element(selector)).borderTopColor;
                      const tokenColor = (name, property = 'color') => {
                        const probe = document.createElement('span');
                        probe.style[property] = `var(${name})`;
                        document.body.append(probe);
                        const value = getComputedStyle(probe)[property];
                        probe.remove();
                        return value;
                      };
                      return {
                        actualLabel: color('label[for="поиск-финансов-товары"]'),
                        primary: getComputedStyle(element('body')).color,
                        inputBorder: border('#поиск-финансов-товары'),
                        tokenBorder: tokenColor('--граница', 'borderColor'),
                        placeholder: getComputedStyle(element('#поиск-финансов-товары'), '::placeholder').color,
                        tokenSecondary: tokenColor('--текст-вторичный'),
                        header: color('th'),
                        tokenPrimary: tokenColor('--текст-основной'),
                        chartBackground: background('#тестовая-диаграмма-темы'),
                        cardBackground: tokenColor('--фон-карточки', 'backgroundColor'),
                        chartText: getComputedStyle(element('#пример-текста')).fill,
                        chartTextToken: tokenColor('--цвет-текста-графика', 'fill'),
                        chartAxis: getComputedStyle(element('#пример-оси')).stroke,
                        gridToken: tokenColor('--цвет-сетки-графика', 'stroke'),
                        chartStripe: getComputedStyle(element('#пример-полосы')).fill,
                        stripeToken: tokenColor('--цвет-полосы-графика', 'fill'),
                        profitBar: getComputedStyle(element('#пример-прибыли')).fill,
                        profitToken: tokenColor('--цвет-прибыли', 'fill'),
                        lossBar: getComputedStyle(element('#пример-убытка')).fill,
                        lossToken: tokenColor('--цвет-убытка', 'fill'),
                      };
                    }"""
                )
                assert colors["actualLabel"] == colors["primary"], (theme, colors)
                assert colors["inputBorder"] == colors["tokenBorder"], (theme, colors)
                assert colors["placeholder"] == colors["tokenSecondary"], (theme, colors)
                assert colors["header"] == colors["tokenPrimary"], (theme, colors)
                assert colors["chartBackground"] == colors["cardBackground"], (theme, colors)
                assert colors["chartText"] == colors["chartTextToken"], (theme, colors)
                assert colors["chartAxis"] == colors["gridToken"], (theme, colors)
                assert colors["chartStripe"] == colors["stripeToken"], (theme, colors)
                assert colors["profitBar"] == colors["profitToken"], (theme, colors)
                assert colors["lossBar"] == colors["lossToken"], (theme, colors)
                assert colors["chartTextToken"] != colors["chartBackground"], (theme, colors)
                page.screenshot(path=str(screenshot_dir / f"dashboard-theme-{theme}.png"), full_page=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_all_dashboard_sections_fit_full_hd_and_qhd_viewports(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    browser_errors: list[str] = []

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            navigation = page.locator('nav[aria-label="Основная навигация"] a[href^="#"]')
            routes = [navigation.nth(index).get_attribute("href") for index in range(navigation.count())]
            target_ids = page.locator("[id]").evaluate_all(
                "elements => elements.map(element => `#${element.id}`)"
            )
            assert set(routes) <= set(target_ids)

            for width, height in (
                (1427, 895), (1648, 907), (1707, 960), (1920, 1080), (2560, 1440),
            ):
                page.set_viewport_size({"width": width, "height": height})
                for href in routes:
                    link = page.locator(f'nav[aria-label="Основная навигация"] a[href="{href}"]')
                    navigation_link(page, link.get_attribute("aria-label")).click()
                    expect(link).to_have_attribute("aria-current", "page")
                    expect(page.locator(f'[id="{href[1:]}"]')).to_be_visible()
                    assert page.evaluate(
                        "document.documentElement.scrollWidth <= window.innerWidth"
                    ), f"Горизонтальное переполнение при {width} px, раздел {href}"

                    if href == "#сводка":
                        page.screenshot(
                            path=str(screenshot_dir / f"dashboard-overview-{width}.png"),
                            full_page=True,
                        )

            assert not browser_errors, f"Ошибки JavaScript: {browser_errors}"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_desktop_sidebar_brand_stays_visible_when_navigation_scrolls(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation = page.locator('nav[aria-label="Основная навигация"]')
            for toggle in navigation.locator(".группа-переключатель").all():
                if toggle.get_attribute("aria-expanded") == "false":
                    toggle.click()
            scroll_cue = navigation.locator(".подсказка-прокрутки-навигации")
            expect(scroll_cue).to_be_visible()
            expect(scroll_cue).to_have_text("⌄")
            page.screenshot(path=str(screenshot_dir / "dashboard-sidebar-scroll-cue-dark.png"))
            page.locator("html").evaluate("element => element.dataset.theme = 'light'")
            expect(scroll_cue).to_be_visible()
            page.screenshot(path=str(screenshot_dir / "dashboard-sidebar-scroll-cue-light.png"))
            page.locator("html").evaluate("element => element.dataset.theme = 'dark'")
            active_link = page.get_by_role("link", name="Журналы", exact=True)
            active_link.click()
            navigation.evaluate(
                "element => element.scrollTop = Math.floor((element.scrollHeight - element.clientHeight) / 2)"
            )
            expect(scroll_cue).to_be_visible()
            navigation.evaluate("element => element.scrollTop = element.scrollHeight")
            expect(scroll_cue).to_be_hidden()

            geometry = page.evaluate("""() => {
              const navigation = document.querySelector('nav[aria-label="Основная навигация"]');
              const brand = navigation.querySelector('.бренд').getBoundingClientRect();
              const menu = navigation.getBoundingClientRect();
              return {
                brandTop: brand.top,
                brandBottom: brand.bottom,
                menuTop: menu.top,
                menuBottom: menu.bottom,
                scrollTop: navigation.scrollTop,
                maxScroll: navigation.scrollHeight - navigation.clientHeight,
              };
            }""")
            assert geometry["maxScroll"] > 0, geometry
            assert geometry["scrollTop"] > 0, geometry
            assert abs(geometry["brandTop"] - geometry["menuTop"]) <= 2, geometry
            assert geometry["brandBottom"] <= geometry["menuBottom"], geometry
            expect(active_link).to_have_attribute("aria-current", "page")
            page.screenshot(path=str(screenshot_dir / "dashboard-sidebar-scrolled.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_local_dashboard_renders_read_only_playerok_queue_in_chromium(tmp_path):
    supplier_candidates = tmp_path / "supplier_candidates.json"
    supplier_candidates.write_text(json.dumps([{
        "supplier": "ДЕМО: поставщик А",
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
        "supplier": "ДЕМО: поставщик Б",
        "price": "1",
        "available": 0,
        "currency": "USD",
        "sale_currency": "RUB",
        "sale_price": "20",
        "required_quantity": 1,
    }]), encoding="utf-8")
    supplier_digest = hashlib.sha256(supplier_candidates.read_bytes()).digest()
    database_path = tmp_path / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    store.принять_событие(ТорговоеСобытие(
        "Playerok", "private-event-id", "DEAL_STATUS_CHANGED:paid",
        "Playerok:private-event-id", "private-order-id",
    ))
    store.принять_событие(ТорговоеСобытие(
        "FunPay", "private-funpay-event", "paid", "FunPay:private-funpay-event", "private-funpay-order",
    ))
    original_database = hashlib.sha256(database_path.read_bytes()).digest()
    server, token = создать_локальный_сервер(
        tmp_path, порт=0, токен="local-queue-browser-test-token-0001",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    browser_errors: list[str] = []

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            assert not browser_errors, f"Ошибки JavaScript при загрузке: {browser_errors}"
            expect(page.locator("#режим-режима")).to_have_text("Локально · только чтение")

            page.locator("#форма-доступа > summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            navigation_link(page, "Playerok").click()

            expect(page.locator("#счётчик-playerok-готово")).to_have_text("1")
            expect(page.locator("#сводка-очереди")).to_contain_text(
                "Очередь Playerok: готово 1, отложено 0, обрабатывается 0, "
                "ручная проверка 0, завершено 0."
            )
            navigation_link(page, "Система").click()
            expect(page.locator("#сводка-очереди-funpay")).to_be_visible()
            expect(page.locator("#сводка-очереди-funpay")).to_have_text(
                "Очередь FunPay: готово 1, отложено 0, обрабатывается 0, "
                "ручная проверка 0, завершено 0."
            )
            expect(page.locator("#компоненты li").filter(has_text="Сверка очереди FunPay")).to_contain_text(
                "неизвестно"
            )
            navigation_link(page, "Автоматизация").click()
            expect(page.locator("#статус-автовыдачи")).to_have_text("Выключена")
            expect(page.locator("#очередь-автоматизации")).to_contain_text(
                "События Playerok: готово 1, отложено 0, обрабатывается 0, ручная проверка 0."
            )
            navigation_link(page, "Поставщики").click()
            page.get_by_role("button", name="Показать сравнение").click()
            comparison = page.locator("#сравнение-поставщиков")
            expect(comparison).to_have_attribute("role", "status")
            expect(comparison.locator("pre")).to_have_count(0)
            expect(comparison.locator(".сравнение-заголовок")).to_have_text(
                "📦 Сравнение поставщиков"
            )
            candidates = comparison.locator(".кандидат-поставщика")
            expect(candidates).to_have_count(2)
            expect(candidates.filter(has_text="ДЕМО: поставщик А")).to_contain_text("прибыль 10")
            expect(comparison.locator("img")).to_have_count(0)
            expect(comparison.locator(".сравнение-предупреждение")).to_contain_text(
                "Только для просмотра · пробный расчёт"
            )
            expect(comparison.locator(".сравнение-предупреждение")).to_contain_text(
                "закупка, оплата и передача на склад не выполнялись"
            )
            page.screenshot(
                path=str(screenshot_dir / "dashboard-local-suppliers.png"),
                full_page=True,
            )
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            expect(candidates.filter(has_text="поставщик Б")).to_contain_text(
                "недостаточный остаток: 0 из 1 шт."
            )
            page.screenshot(
                path=str(screenshot_dir / "dashboard-local-suppliers-mobile.png"),
                full_page=True,
            )
            scripted_responses = [
                "ДЕМО: поставщик А — 70 RUB; закупка отключена.",
                "📦 Сравнение поставщиков\nТоваров нужно: 1; цена продажи: 20 RUB\n"
                "• Первый\nмагазин: цена 10 RUB, себестоимость 10, прибыль 10, срок 1 ч., пробный расчёт\n"
                "• Второй: цена 8 RUB, себестоимость 8, прибыль 12, срок 2 ч., пробный расчёт\n"
                "ℹ️ Только для просмотра: закупка и импорт не выполнялись.",
                "📦 Сравнение поставщиков\n• <img src=x onerror=alert(1)> поставщик: цена 10 RUB\n"
                "ℹ️ Только для просмотра: закупка и импорт не выполнялись.",
                "📦 Сравнение поставщиков\nНет явно сохранённых кандидатов.\n"
                "ℹ️ Только для просмотра: закупка и импорт не выполнялись.",
            ]
            page.route(
                "**/api/suppliers/compare",
                lambda route: route.fulfill(json={"текст": scripted_responses.pop(0)}),
            )
            page.get_by_role("button", name="Показать сравнение").click()
            expect(comparison.locator(".сравнение-заголовок")).to_have_text(
                "Сравнение поставщиков"
            )
            expect(comparison.locator(".сравнение-сводка")).to_contain_text(
                "ДЕМО: поставщик А — 70 RUB; закупка отключена."
            )
            expect(comparison).not_to_contain_text("Нет данных для отображения.")
            page.get_by_role("button", name="Показать сравнение").click()
            candidates = comparison.locator(".кандидат-поставщика")
            expect(candidates).to_have_count(2)
            expect(candidates.nth(0)).to_contain_text(
                "Первый магазин: цена 10 RUB, себестоимость 10, прибыль 10"
            )
            expect(candidates.nth(1)).to_contain_text("Второй: цена 8 RUB, себестоимость 8, прибыль 12")
            page.get_by_role("button", name="Показать сравнение").click()
            expect(comparison.locator(".кандидат-поставщика")).to_contain_text(
                "<img src=x onerror=alert(1)> поставщик"
            )
            expect(comparison.locator("img")).to_have_count(0)
            page.get_by_role("button", name="Показать сравнение").click()
            expect(comparison.locator(".кандидат-поставщика")).to_have_count(0)
            expect(comparison.locator(".сравнение-сводка")).to_contain_text(
                "Нет явно сохранённых кандидатов."
            )
            expect(comparison.locator(".сравнение-предупреждение")).to_contain_text(
                "закупка и импорт не выполнялись"
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            expect(page.locator("body")).not_to_contain_text("private-event-id")
            expect(page.locator("body")).not_to_contain_text("private-order-id")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-local-playerok-queue.png"),
                full_page=True,
            )
            assert not browser_errors, f"Ошибки JavaScript: {browser_errors}"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    assert hashlib.sha256(database_path.read_bytes()).digest() == original_database
    assert hashlib.sha256(supplier_candidates.read_bytes()).digest() == supplier_digest


def test_demo_shell_has_versioned_snapshot_status_and_notification_center():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            expect(page.locator("#название-приложения")).to_have_text("Steam Cart Manager")
            expect(page.locator("#версия-приложения")).to_have_text("3.0")
            expect(page.locator("#состояние-снимка")).to_have_text("Снимок получен")
            expect(page.locator("#состояние-сервисов")).to_have_text("Снимок сервисов: частичный")
            expect(page.locator("#состояние-сервисов")).to_have_attribute("data-state", "partial")
            expect(page.locator("#состояние-сервисов")).to_have_attribute(
                "title", "Сводка последнего локального снимка; внешнее подключение отдельно не проверяется."
            )
            expect(page.locator("#режим-режима")).to_have_text("Демо режим")
            expect(page.locator("#форма")).to_be_hidden()
            page.locator("#быстрые-настройки").click()
            expect(page.locator('[data-page="раздел-настройки"]')).to_be_visible()
            expect(page.locator("#заголовок-страницы")).to_have_text("Настройки")
            page.locator('a[href="#сводка"]').click()
            expect(page.locator("#заголовок-страницы")).to_have_text("Обзор магазина")

            notifications = page.get_by_role("button", name="Открыть уведомления")
            expect(notifications).to_have_attribute("aria-expanded", "false")
            expect(page.locator("#счётчик-уведомлений")).to_have_text("6")
            notifications.click()
            expect(page.locator("#центр-уведомлений")).to_be_visible()
            expect(page.locator("#список-уведомлений li").first).to_contain_text(
                    "Есть выдачи без подтверждения: 1."
            )
            expect(page.locator("#список-уведомлений")).to_contain_text(
                "В очереди Playerok ручная проверка: 1."
            )
            expect(page.locator("#список-уведомлений")).to_contain_text(
                "Демо режим: состояние требует внимания."
            )
            expect(notifications).to_have_attribute("aria-expanded", "true")
            with page.expect_response(
                lambda response: "/api/orders?" in response.url and "state=delivery_uncertain" in response.url
            ) as filtered_orders:
                page.get_by_role("button", name="Открыть неподтверждённые выдачи").click(timeout=1500)
            assert filtered_orders.value.ok
            expect(page.locator("#центр-уведомлений")).to_be_hidden()
            expect(page.locator("#фильтр-площадки-заказов")).to_have_value("")
            expect(page.locator("#фильтр-состояния-заказов")).to_be_focused()
            expect(page.locator("#строки-заказов")).to_contain_text("DEMO1001")

            page.locator("#форма-доступа > summary").click()
            expect(page.locator("#форма")).to_be_visible()
            page.locator("#токен").fill("invalid-demo-token")
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#состояние-снимка")).to_have_text("Доступ не подтверждён")
            expect(page.locator("#состояние-сервисов")).to_have_text("Снимок сервисов: нет данных")
            expect(page.locator("#состояние-сервисов")).to_have_attribute("data-state", "unknown")
            expect(page.locator("#форма-доступа")).to_have_attribute("open", "")
            page.locator("#форма-доступа").evaluate("element => element.open = false")
            page.locator("#токен").evaluate("element => element.value = ''")
            page.locator("#обновить-снимок").click()
            expect(page.locator("#форма-доступа")).to_have_attribute("open", "")
            expect(page.locator("#токен")).to_be_focused()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_listing_page_shows_demo_bindings_without_marketplace_requests(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            external_requests = []
            def guard_request(route):
                if urlsplit(route.request.url).hostname != "127.0.0.1":
                    external_requests.append(route.request.url)
                    route.abort()
                else:
                    route.continue_()
            page.route("**/*", guard_request)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click(timeout=1500)
            page.get_by_role("button", name="Загрузить привязки").click()
            rows = page.locator("#строки-лотов tr")
            expect(rows).to_have_count(4)
            expect(rows.filter(has_text="900001")).to_contain_text("FunPay")
            expect(rows.filter(has_text="demo-item-001")).to_contain_text("Playerok")
            screenshots = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshots.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(screenshots / "listing-bindings-desktop.png"))
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_label("Площадка лота").select_option("Playerok")
            expect(rows).to_have_count(2)
            expect(rows.filter(has_text="demo-item-001")).to_contain_text("Playerok")
            assert page.evaluate("document.body.scrollWidth <= document.documentElement.clientWidth")
            page.screenshot(path=str(screenshots / "listing-bindings-mobile.png"), full_page=True)
            assert external_requests == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_catalog_activity_opens_filtered_results_and_searches_past_first_hundred(tmp_path):
    from product_model import Product
    from product_catalog import save_catalog

    products = [
        Product(f"key-{i:03}", "Игры", f"Цифровой ключ {i}", "local", f"source-{i}",
                1, 2, "RUB", 0 if i > 100 else 3, "Вручную", "низкий",
                catalog_active=True if i > 100 else False if i == 100 else None)
        for i in range(103)
    ]
    path = tmp_path / "products.json"
    save_catalog(path, products)
    original = path.read_bytes()
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pending = []
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            overview = page.locator("#обзор-каталог")
            expect(overview.locator("[data-activity='active'] strong")).to_have_text("2")
            expect(overview.locator("[data-activity='inactive'] strong")).to_have_text("1")
            expect(overview.locator("[data-activity='unknown'] strong")).to_have_text("100")
            expect(overview).to_contain_text("Статус известен у 3 из 103")
            overview.locator("[data-activity='active']").click()
            filters = page.locator("#фильтры-каталога")
            expect(filters.locator("[data-activity='active']")).to_have_attribute("aria-pressed", "true")
            rows = page.locator("#строки-каталога tr")
            expect(rows).to_have_count(2)
            expect(rows.first).to_contain_text("key-101")
            expect(rows.first).to_contain_text("Активен")
            filters.locator("[data-activity='all']").click()
            expect(page.locator("#страница-каталога")).to_have_text("Страница 1 из 11")
            for number in range(2, 12):
                page.locator("#следующая-страница-каталога").click()
                expect(page.locator("#страница-каталога")).to_have_text(f"Страница {number} из 11")
            expect(rows).to_have_count(3)
            expect(rows.first).to_contain_text("Неактивен")
            expect(page.locator("#следующая-страница-каталога")).to_be_disabled()
            page.locator("#предыдущая-страница-каталога").click()
            expect(rows.first).to_contain_text("key-090")
            expect(rows.first).to_contain_text("Без статуса")
            search = page.locator("#поиск-каталога")
            page.route("**/api/catalog?*q=key-001*", lambda route: pending.append(route))
            with page.expect_request("**/api/catalog?*q=key-001*"):
                search.fill("key-001")
            search.fill("КЛЮЧ 102")
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("key-102")
            with page.expect_response("**/api/catalog?*q=key-001*"):
                pending.pop().fulfill(status=503, json={})
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(rows.first).to_contain_text("key-102")
            filters.locator("[data-activity='unknown']").click()
            expect(page.locator("#статус-каталога")).to_contain_text("Совпадений")
            expect(rows).to_have_count(0)
            navigation_link(page, "Главная").click()
            page.route("**/api/catalog/summary", lambda route: route.fulfill(status=503, json={}))
            page.get_by_role("button", name="Обновить снимок").click()
            expect(overview).to_contain_text("Сводка каталога недоступна")
            expect(overview.locator("[data-activity='active'] strong")).to_have_text("—")
            assert path.read_bytes() == original
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_listing_page_paginates_bound_catalog_and_resets_on_filter():
    from product_model import Product
    from system_status import собрать_снимок

    products = [
        Product(f"product-{i:03}", "Steam", f"Товар {i}", "local", f"local-{i}",
                1, 2, "RUB", 0, "steam", "низкий", funpay_lot_id=str(1000 + i),
                funpay_sets_per_item=1)
        for i in range(26)
    ]
    token = "listing-pagination-browser-fixture-001"
    server = создать_сервер(lambda: собрать_снимок([]), token, поставщик_каталога=lambda: products, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Лоты").click()
            page.get_by_role("button", name="Загрузить привязки").click()
            rows = page.locator("#строки-лотов tr")
            expect(rows).to_have_count(25)
            page.locator("#лоты-вперёд").click()
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("1025")
            expect(page.locator("#лоты-вперёд")).to_be_disabled()
            page.get_by_label("Площадка лота").select_option("FunPay")
            expect(rows).to_have_count(25)
            expect(page.locator("#страница-лотов")).to_have_text("Страница 1")
            search = page.get_by_label("Поиск по лотам")
            search.fill("1025")
            search.press("Enter")
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("1025")
            search.fill("Товар 0")
            search.press("Enter")
            expect(rows.first).to_contain_text("1000")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_system_page_shows_recorded_backup_verification(tmp_path, monkeypatch):
    from runtime_backup import create_backup, verify_backup

    source = tmp_path / "source"
    source.mkdir()
    (source / "vouchers.json").write_text("{}", encoding="utf-8")
    archive = tmp_path / "synthetic-private-name.scbkp"
    phrase = "synthetic-browser-verification-passphrase-0123456789"
    create_backup(source, archive, phrase)
    verify_backup(archive, phrase, record_verification=True)
    monkeypatch.setenv("CARDBOT_BACKUP_DIR", str(tmp_path))
    server, token = создать_локальный_сервер(source, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Система").click()
            status = page.locator("#статус-последней-копии")
            expect(status).to_contain_text("Проверка записана:")
            expect(status).not_to_contain_text("synthetic-private-name")
            screenshots = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
            screenshots.mkdir(parents=True, exist_ok=True)
            status.screenshot(path=str(screenshots / "backup-verification-status.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_system_page_renders_responsive_status_tiles(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    browser_errors: list[str] = []

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1920, "height": 1080},
                timezone_id="Asia/Krasnoyarsk",
            )
            page = context.new_page()
            page.on("pageerror", lambda error: browser_errors.append(str(error)))

            def фиксированный_системный_снимок(route):
                response = route.fetch()
                payload = response.json()
                payload["обновлено"] = "2026-12-07T00:00:00Z"
                route.fulfill(
                    response=response,
                    body=json.dumps(payload, ensure_ascii=False),
                )

            page.route("**/api/status", фиксированный_системный_снимок)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Система").click()
            expect(page.locator("#общий-статус")).to_be_visible()
            expect(page.locator("#компоненты li").first).to_be_visible()
            expect(page.locator("#компоненты li")).to_have_count(9)
            expect(page.locator("#компоненты li").filter(has_text="Восстановление копии магазина")).to_have_count(1)
            expect(page.locator("#компоненты li").filter(has_text="API поставщиков")).to_have_count(1)
            expect(page.locator("#обновлено")).to_have_text(
                "Обновлено (UTC): 07.12.2026, 00:00:00"
            )
            expect(page.get_by_role("heading", name="Состояние сервисов")).to_be_visible()
            expect(page.locator("#компоненты")).to_have_css("display", "grid")

            desktop_columns = page.locator("#компоненты").evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            )
            assert desktop_columns >= 2, "На широком экране карточки сервисов должны идти в несколько колонок"
            expect(page.locator("#компоненты li strong").first).to_have_css("border-radius", "999px")
            expect(page.locator("#статус-последней-копии")).to_contain_text(
                "Последняя найденная резервная копия: неизвестно"
            )
            expect(page.locator("#статус-восстановления-обновлений")).to_contain_text(
                "Восстановление обновления: неизвестно"
            )
            page.screenshot(path=str(screenshot_dir / "dashboard-system-status-tiles.png"), full_page=True)
            page.locator("#переключить-тему").click()
            expect(page.locator("html")).to_have_attribute("data-theme", "light")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-system-status-tiles-light.png"),
                full_page=True,
            )
            page.locator("#переключить-тему").click()
            expect(page.locator("html")).to_have_attribute("data-theme", "dark")

            page.set_viewport_size({"width": 390, "height": 844})
            mobile_columns = page.locator("#компоненты").evaluate(
                "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
            )
            assert mobile_columns == 1, "На мобильном ширина карточек должна складываться в одну колонку"
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-system-status-tiles-mobile.png"),
                full_page=True,
            )
            assert not browser_errors, f"Ошибки JavaScript: {browser_errors}"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_system_tools_have_independent_navigation_pages(tmp_path):
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
    screenshot_dir = Path(screenshot_root, "system-pages-navigation") if screenshot_root else None
    if screenshot_dir:
        screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/")

            def open_navigation_page(link_name, group_name):
                link = navigation_link(page, link_name)
                assert link.locator("xpath=ancestor::section[@data-nav-group]").get_attribute("data-nav-group") == group_name
                link.click()

            pages = [
                ("Система", "основное", "#общий-статус", "система"),
                ("Очереди", "автоматизация", "#queue-review-title", "очереди"),
                ("Тестовый магазин", "автоматизация", "#демо-магазин-сценарии", "тестовый-магазин"),
                ("Резервные копии", "настройки", "#заголовок-копий-лотов", "резервные-копии"),
                ("Обновления", "настройки", "#заголовок-обновления-панели", "обновления"),
                ("Помощник администратора", "модули", "#заголовок-помощника", "помощник-администратора"),
            ]
            for link_name, group_name, content_selector, screenshot_name in pages:
                open_navigation_page(link_name, group_name)
                expect(page.locator(content_selector)).to_be_visible()
                if screenshot_dir:
                    page.screenshot(path=str(screenshot_dir / f"{screenshot_name}-1920.png"), full_page=True)
            expect(page.locator("#раздел-система #queue-review-title")).to_have_count(0)
            expect(page.locator("#раздел-система #заголовок-копий-лотов")).to_have_count(0)
            route_names = page.locator(".страница[data-page]").evaluate_all(
                "pages => pages.map(page => page.dataset.page)"
            )
            assert len(route_names) == len(set(route_names)), "Все представления панели имеют уникальные маршруты"

            page.set_viewport_size({"width": 390, "height": 844})
            for link_name, group_name, content_selector, screenshot_name in pages:
                open_navigation_page(link_name, group_name)
                expect(page.locator(content_selector)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                if screenshot_dir:
                    page.screenshot(path=str(screenshot_dir / f"{screenshot_name}-390.png"), full_page=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_demo_shop_page_explains_local_read_only_mode(tmp_path):
    local_store = tmp_path / "local-shop"
    local_store.mkdir()
    server, token = создать_локальный_сервер(local_store)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda request: requests.append(request.url)
                    if "/api/demo/shop-scenarios" in request.url else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Тестовый магазин").click()
            expect(page.locator("#тестовый-магазин-недоступен")).to_be_visible()
            expect(page.locator("#демо-магазин-сценарии")).to_be_hidden()
            assert requests == [], "В режиме только для чтения тестовый API магазина не вызывается"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_overview_explains_snapshot_scope_on_demand():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")

            details = page.locator("#обзор-подробности-сводки")
            expect(details).to_be_visible()
            expect(details).not_to_have_attribute("open", "")
            expect(page.locator("#режим-режима")).to_have_text("Демо режим")

            details.locator("summary").click()
            expect(details).to_contain_text("подтверждённых локальных снимках")
            expect(details).to_contain_text("записи SQLite торгового ядра")
            expect(details).to_contain_text("Доступность площадок в сети отдельно не проверялась")
            expect(page.locator("#обзор-сводка-заказов-ядра")).not_to_contain_text("SQLite")
            expect(page.locator("#обзор-сводка-заказов-ядра")).not_to_contain_text("legacy-журналы")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_dashboard_fits_minimum_native_window_width(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            try:
                page = browser.new_page(viewport={"width": 960, "height": 640})
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                page.locator("#обзор-выручка").wait_for(state="visible")
                screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
                screenshot_dir.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=screenshot_dir / "dashboard-minimum-window.png", full_page=True)
                for width in (960, 1150, 1280, 1350, 1366, 1440, 1536, 1600):
                    page.set_viewport_size({"width": width, "height": 640})
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (
                        f"Панель выходит за ширину окна {width}px"
                    )
                    toolbar_geometry = page.locator(".кнопки-панели").evaluate(
                        "element => ({right: element.getBoundingClientRect().right, "
                        "scrollWidth: element.scrollWidth, clientWidth: element.clientWidth})"
                    )
                    assert toolbar_geometry["right"] <= width + 1, (
                        f"Кнопки панели выходят за правый край окна {width}px: {toolbar_geometry}"
                    )
                    assert toolbar_geometry["scrollWidth"] <= toolbar_geometry["clientWidth"] + 1, (
                        f"Кнопки панели обрезаются в окне {width}px: {toolbar_geometry}"
                    )
                    minimum_service_width = page.locator(".обзор-сервис").evaluate_all(
                        "tiles => Math.min(...tiles.map(tile => tile.getBoundingClientRect().width))"
                    )
                    assert minimum_service_width >= 200, (
                        f"Карточки состояния сервисов слишком узкие при ширине {width}px: "
                        f"{minimum_service_width:.0f}px"
                    )
                page.set_viewport_size({"width": 1536, "height": 864})
                page.screenshot(
                    path=str(screenshot_dir / "dashboard-native-window-1536.png"),
                    full_page=True,
                )
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_log_viewer_inserts_untrusted_lines_as_text():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    malicious_line = '<img src=x onerror="window.__logXss=true">'
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1000, "height": 800})
            page.route(
                "**/api/logs",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {"журналы": [{"имя": "тест.log", "строки": [malicious_line]}]},
                        ensure_ascii=False,
                    ),
                ),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа > summary").click()
            page.get_by_label("Локальный токен доступа").fill(_ДЕМО_ТОКЕН)
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#статус-журналов")).to_have_text(
                "Журналы загружены. Данные не изменялись."
            )
            expect(page.locator("#список-журналов pre")).to_have_text(malicious_line)
            assert page.locator("#список-журналов img").count() == 0
            assert page.evaluate("window.__logXss === true") is False
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_log_page_stays_readable_with_long_synthetic_entries(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    long_line = "[2026-12-15 12:00:00] synthetic-diagnostic " + ("длинный-идентификатор-" * 45)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.route(
                "**/api/logs",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "журналы": [
                                {
                                    "имя": "steam-cart-demo.log",
                                    "изменено": "15.12.2026 12:00",
                                    "обрезано": True,
                                    "синтетические": True,
                                    "строки": [
                                        "Журнал создан тестом; внешние сервисы не вызывались.",
                                        long_line,
                                    ],
                                }
                            ]
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа > summary").click()
            page.get_by_label("Локальный токен доступа").fill(_ДЕМО_ТОКЕН)
            page.get_by_role("button", name="Обновить состояние").click()
            navigation_link(page, "Журналы", exact=False).click()
            page.get_by_role("button", name="Обновить журналы").click()

            expect(page.locator("#статус-журналов")).to_have_text(
                "Журналы загружены. Данные не изменялись."
            )
            expect(page.locator("#список-журналов h3")).to_have_text("steam-cart-demo.log")
            expect(page.locator("#список-журналов small")).to_contain_text(
                "Синтетические данные демо-режима."
            )
            expect(page.locator("#список-журналов pre")).to_contain_text(long_line)

            for width, height in ((390, 844), (1920, 1080), (2560, 1440)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= window.innerWidth"
                ), f"Горизонтальное переполнение на странице журналов при ширине {width} px"
                page.screenshot(
                    path=str(screenshot_dir / f"dashboard-logs-{width}.png"),
                    full_page=True,
                )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_settings_page_confirms_read_only_mode_across_viewports(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    non_get_requests: list[str] = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on(
                "request",
                lambda request: non_get_requests.append(request.method)
                if request.method != "GET"
                else None,
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Настройки").click()

            settings = page.locator('[data-page="раздел-настройки"]')
            expect(settings).to_be_visible()
            settings_card = settings.locator(":scope > .card")
            expect(page.locator("#статус-настроек")).to_have_text(
                "Настройки безопасного режима загружены. Конфигурация не изменялась."
            )
            for value in (
                "Демонстрационный режим",
                "Синтетические данные",
                "Только чтение: Да",
                "Внешние подключения: Выключены",
                "Автовыдача: Выключена",
                "Изменение реальных цен и лотов: Выключено",
            ):
                expect(page.locator("#настройки-режима")).to_contain_text(value)
            assert settings.locator("button, input, select, textarea").count() == 0

            for width, height in ((390, 844), (1920, 1080), (2560, 1440)):
                page.set_viewport_size({"width": width, "height": height})
                card_width = settings_card.evaluate("element => element.getBoundingClientRect().width")
                assert card_width <= 1160, (
                    f"Карточка настроек слишком широка: {card_width:.0f} px при ширине {width} px"
                )
                columns = settings.locator("#настройки-режима").evaluate(
                    "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
                )
                assert columns == (1 if width <= 700 else 2), (
                    f"Неверная сетка настроек при ширине {width} px: {columns} колонок"
                )
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= window.innerWidth"
                ), f"Горизонтальное переполнение на странице настроек при ширине {width} px"
                page.screenshot(
                    path=str(screenshot_dir / f"dashboard-settings-{width}.png"),
                    full_page=True,
                )

            assert non_get_requests == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_synthetic_product_catalog_is_readable_on_mobile_and_desktop(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    non_get_requests: list[str] = []
    products = [
        {
            "товар_id": "demo-steam-1",
            "категория": "Карточки Steam",
            "название": "Набор карточек Steam x 1",
            "цена_продажи": "149.00",
            "валюта": "RUB",
            "количество_каталога": 24,
            "способ_выдачи": "Steam",
        },
        {
            "товар_id": "demo-steam-5",
            "категория": "Карточки Steam",
            "название": "Набор карточек Steam x 5",
            "цена_продажи": "699.00",
            "валюта": "RUB",
            "количество_каталога": 8,
            "способ_выдачи": "Steam",
        },
        {
            "товар_id": "demo-key-1",
            "категория": "Цифровые ключи",
            "название": "Подарочная карта Steam, тестовый регион",
            "цена_продажи": "1599.00",
            "валюта": "RUB",
            "количество_каталога": 0,
            "способ_выдачи": "Цифровой ключ",
        },
    ]
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on(
                "request",
                lambda request: non_get_requests.append(request.method)
                if request.method != "GET"
                else None,
            )
            page.route(
                "**/api/catalog?*",
                lambda route: route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"товары": products, "обрезано": False}, ensure_ascii=False),
                ),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Каталог").click()
            rows = page.locator("#строки-каталога tr")
            expect(rows).to_have_count(3)
            expect(page.locator("#статус-каталога")).to_contain_text("Найдено товаров: 3")
            expect(rows.nth(2)).to_contain_text("Подарочная карта Steam, тестовый регион")
            expect(rows.nth(2)).to_contain_text("Цифровой ключ")
            price_cell = rows.nth(0).locator("td").nth(3)
            expect(price_cell).to_contain_text("149,00")
            expect(price_cell).to_contain_text("₽")
            assert "149.00 RUB" not in price_cell.inner_text()
            grouped_price_cell = rows.nth(2).locator("td").nth(3)
            expect(grouped_price_cell).to_contain_text("1 599,00")
            expect(grouped_price_cell).to_contain_text("₽")

            scroller = page.locator('[data-page="раздел-каталог"] .таблица-прокрутка').first
            for width, height in ((390, 844), (1920, 1080), (2560, 1440)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_function(
                    """() => {
                      const element = document.querySelector('[data-page="раздел-каталог"] .таблица-прокрутка');
                      if (!element) return false;
                      const maxScroll = element.scrollWidth - element.clientWidth;
                      const position = maxScroll <= 1 ? 'none'
                        : element.scrollLeft <= 1 ? 'start'
                          : element.scrollLeft >= maxScroll - 1 ? 'end' : 'middle';
                      return element.dataset.scrollPosition === position;
                    }"""
                )
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= window.innerWidth"
                ), f"Горизонтальное переполнение страницы при ширине {width} px"
                assert scroller.evaluate("element => element.scrollWidth <= element.clientWidth + 1")
                expect(scroller).to_have_attribute("data-scroll-position", "none")
                if width == 390:
                    cells = rows.nth(2).locator("td")
                    assert cells.evaluate_all(
                        """items => items.every(cell => cell.dataset.label &&
                           getComputedStyle(cell, '::before').content.includes(cell.dataset.label) &&
                           cell.scrollWidth <= cell.clientWidth + 1)"""
                    )
                    expect(cells.last).to_have_attribute("data-label", "Статус")
                    expect(cells.last).to_have_text("Без статуса")
                page.screenshot(
                    path=str(screenshot_dir / f"dashboard-product-catalog-{width}.png"),
                    full_page=True,
                )

            assert non_get_requests == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_marketplace_status_sections_fail_closed_when_components_missing():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.route("**/api/status", lambda route: _подменить_статус_без_части_данных(route))
            page.locator("#форма-доступа > summary").click()
            page.get_by_label("Локальный токен доступа").fill(_ДЕМО_ТОКЕН)
            page.get_by_role("button", name="Обновить состояние").click()

            expect(page.locator("#состояние-playerok")).to_have_text(
                "Состояние не подтверждено.", timeout=2000
            )
            expect(page.locator("#подробности-funpay")).to_contain_text(
                "<img src=x onerror=alert(1)>"
            )
            assert page.locator("#подробности-funpay img").count() == 0
            expect(page.locator("#сводка-funpay")).to_have_text(
                "не подтверждено"
            )
            expect(page.locator("#счётчик-playerok-готово")).to_have_text("не подтверждено")
            expect(page.locator("#сводка-steam")).to_have_text(
                "Доступные Steam-сеты: не подтверждено."
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _подменить_статус_без_части_данных(route):
    response = route.fetch()
    payload = response.json()
    payload["компоненты"] = [
        {
            **component,
            "подробности": "<img src=x onerror=alert(1)>",
        } if component["имя"] == "FunPay (демо)" else component
        for component in payload["компоненты"]
        if not component["имя"].startswith("Playerok")
    ]
    payload["записи_заказов_funpay"] = None
    payload["сводка_очереди"] = None
    payload["доступные_сеты"] = None
    route.fulfill(
        response=response,
        body=json.dumps(payload, ensure_ascii=False),
    )


def test_finance_profit_chart_handles_extremes_limits_and_empty_data():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    platforms = [
        {"название": "Площадка <img src=x onerror=alert(1)>", "заказов": 1,
         "выручка": "200", "прибыль": "120.50"},
        {"название": "Нулевая площадка", "заказов": 1,
         "выручка": "100", "прибыль": "0"},
        {"название": "Убыточная площадка", "заказов": 1,
         "выручка": "50", "прибыль": "-45.25"},
        *[
            {"название": f"Площадка {index}", "заказов": 1,
             "выручка": "10", "прибыль": str(index)}
            for index in range(4, 13)
        ],
    ]
    responses = [
        {
            "статус": "готово", "заказов": 12, "валюта": "RUB",
            "выручка": "500", "себестоимость": "200", "комиссии": "10",
            "прибыль": "290", "маржа_процентов": "58", "средний_чек": "50",
            "группы": {"товары": [], "площадки": platforms, "поставщики": []},
            "группы_обрезаны": False, "причина": None,
        },
        {"статус": "пусто"},
        {
            "статус": "готово", "заказов": 1, "валюта": "RUB",
            "выручка": "1e10000", "себестоимость": "0", "комиссии": "0",
            "прибыль": "1e10000", "маржа_процентов": "100", "средний_чек": "1e10000",
            "группы": {"товары": [], "площадки": [
                {"название": "Слишком большое число", "заказов": 1,
                 "выручка": "1e10000", "прибыль": "1e10000"},
            ], "поставщики": []},
            "группы_обрезаны": False, "причина": None,
        },
        {
            "статус": "готово", "заказов": 1, "валюта": "RUB",
            "выручка": "100000000000000.29", "себестоимость": "0", "комиссии": "0",
            "прибыль": "100000000000000.29", "маржа_процентов": "100",
            "средний_чек": "100000000000000.29",
            "группы": {"товары": [], "площадки": [], "поставщики": []},
            "группы_обрезаны": False, "причина": None,
        },
    ]

    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})

            первый_запрос_обзора = True

            def вернуть_финансовый_срез(route):
                nonlocal первый_запрос_обзора
                if первый_запрос_обзора:
                    первый_запрос_обзора = False
                    route.fulfill(status=503, content_type="application/json", body="{}")
                    return
                payload = responses.pop(0)
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(payload, ensure_ascii=False),
                )

            page.route("**/api/finance*", вернуть_финансовый_срез)
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_label("Группа разделов").select_option("финансы")
            navigation_link(page, "Финансы").click()
            button = page.locator("#загрузить-финансы")
            chart = page.locator("#финансовая-диаграмма svg")
            chart.wait_for(timeout=2000)
            assert chart.get_attribute("aria-label") == "Прибыль по площадкам"
            assert page.locator("#финансовая-диаграмма .столбец-прибыли").count() == 10
            assert page.locator("#финансовая-диаграмма .положительная-прибыль").count() == 8
            assert page.locator("#финансовая-диаграмма .отрицательная-прибыль").count() == 1
            assert page.locator("#финансовая-диаграмма .нулевая-прибыль").count() == 1
            assert page.locator("#статус-диаграммы").inner_text() == (
                "Показаны первые 10 из 12 площадок."
            )
            assert page.locator("#финансовая-диаграмма img").count() == 0
            assert page.locator("#финансовая-диаграмма svg title").first.text_content() == (
                "Площадка <img src=x onerror=alert(1)>"
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            button.click()
            assert page.locator("#финансовая-диаграмма svg").count() == 0
            expect(page.locator("#статус-диаграммы")).to_have_text(
                "Нет подтверждённых площадок для диаграммы."
            )

            button.click()
            assert page.locator("#финансовая-диаграмма svg").count() == 0
            expect(page.locator("#статус-диаграммы")).to_have_text(
                "Диаграмма недоступна: числовые значения выходят за допустимый диапазон."
            )
            assert page.locator("#строки-финансов tr").count() == 11
            expect(page.locator("#строки-финансов tr").filter(has_text="Средний чек").locator("td")).to_have_text(
                "1e10000 ₽"
            )
            assert page.evaluate("formatFinanceAmount('1e10000', 'XYZ')") == "1e10000 XYZ"
            button.click()
            expect(page.locator("#строки-финансов tr").filter(has_text="Средний чек").locator("td")).to_have_text(
                "100000000000000.29 ₽"
            )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_finance_average_check_is_displayed_with_two_decimal_places():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Финансы").click()
            page.get_by_role("button", name="Загрузить отчёт", exact=True).click()

            average_row = page.locator("#строки-финансов tr").filter(has_text="Средний чек")
            expect(average_row.locator("td")).to_contain_text("14,29")
            expect(average_row.locator("td")).to_contain_text("₽")
            expect(average_row.locator("td")).not_to_contain_text("RUB")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_pricing_page_shows_unsaved_preview_without_write_requests(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            for width, height in ((1920, 1080), (390, 844)):
                page = browser.new_page(viewport={"width": width, "height": height})
                requests = []
                page.on("request", lambda request: requests.append((request.method, urlsplit(request.url).path)))
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                page.add_style_tag(content="html { scroll-behavior: auto !important; }")
                if width <= 700:
                    page.locator("#выбор-группы-навигации").select_option(
                        label="Финансы"
                    )
                else:
                    finance_group = page.locator(
                        '[data-nav-group="финансы"] .группа-переключатель'
                    )
                    if finance_group.get_attribute("aria-expanded") == "false":
                        finance_group.click()
                price_link = navigation_link(page, "Цены")
                expect(price_link).to_be_visible()
                price_link.click()
                page.evaluate("document.activeElement?.blur(); window.scrollTo(0, 0)")
                assert page.evaluate("window.scrollY === 0")
                pricing = page.locator("[data-page='раздел-цены']")
                expect(pricing).to_be_visible()
                page.locator("#режим-цены").select_option("safe")
                page.locator("#целевая-маржа").fill("0.2")
                page.locator("#комиссия-продажи").fill("0.1")
                page.locator("#комиссия-поставщика").fill("2")
                page.locator("#предел-изменения").fill("100")
                page.get_by_role("button", name="Рассчитать сценарий").click()

                status = pricing.locator("#статус-цен")
                expect(status).to_contain_text("Результаты не сохранены")
                expect(status).to_have_text("Сценарий «Безопасный»: 5 товаров. Результаты не сохранены.")
                expect(pricing.locator("#строки-цен tr")).to_have_count(5)
                cells = pricing.locator("#строки-цен tr").first.locator("td")
                expect(cells.nth(1)).to_have_text("100,00 ₽")
                expect(cells.nth(2)).to_have_text("72,00 ₽")
                expect(cells.nth(6)).to_have_text("102,86 ₽")
                expect(cells.nth(7)).to_have_text("20,57 ₽")
                expect(cells.nth(8)).to_have_text("2,86%")
                expect(cells.nth(9)).to_contain_text("Пробный расчёт")
                assert page.evaluate("formatPricingAmount('12.5', 'BAD')") == "12,50 BAD"
                assert page.evaluate("formatPricingCurrencySymbol('USD')") == "$"
                assert page.evaluate("formatPricingMinorAmount(12345, 'RUB')") == "123,45 ₽"
                assert page.evaluate("formatPricingMinorAmount(-5, 'RUB')") == "-0,05 ₽"
                assert page.evaluate("formatPricingMinorAmount(Number.MAX_SAFE_INTEGER + 1, 'RUB')") == "—"
                assert page.evaluate(
                    "[1, 2, 3, 4, 5, 11, 21, 22].map(formatPricingProductCount)"
                ) == ["1 товар", "2 товара", "3 товара", "4 товара", "5 товаров",
                      "11 товаров", "21 товар", "22 товара"]
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert requests
                assert all(method == "GET" for method, _path in requests)
                assert any(path == "/api/pricing-preview" for _method, path in requests)
                page.screenshot(
                    path=str(screenshot_dir / f"dashboard-pricing-{width}.png"),
                    full_page=width > 700,
                )
                page.locator("#режим-цены").select_option("competitive")
                page.get_by_role("button", name="Рассчитать сценарий").click()
                expect(status).to_contain_text("Результаты не сохранены")
                expect(cells.nth(6)).to_have_text("—")
                expect(cells.nth(9)).to_contain_text("нет сохранённого рыночного предложения")
                assert all(method == "GET" for method, _path in requests)
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_supplier_page_shows_synthetic_comparison_without_writes(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            requests = []
            page.on(
                "request",
                lambda request: requests.append((request.method, urlsplit(request.url).path)),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            finance_group = page.locator(
                '[data-nav-group="финансы"] .группа-переключатель'
            )
            if finance_group.get_attribute("aria-expanded") == "false":
                finance_group.click()
            supplier_link = navigation_link(page, "Поставщики")
            expect(supplier_link).to_be_visible()
            supplier_link.click()

            supplier_page = page.locator('[data-page="раздел-поставщики"]')
            expect(supplier_page).to_be_visible()
            expect(supplier_page.locator(".card > p").first).to_have_text(
                "Пробное сравнение цен и наличия. Закупки и импорт не выполняются."
            )
            expect(supplier_page.locator("#область-подготовки-поставщика")).to_be_hidden()
            expect(supplier_page.locator("#статус-импорта")).to_be_visible()
            expect(supplier_page.locator("#статус-импорта")).to_have_text(
                "Подготовка ещё не загружена. Сначала загрузите настройки поставщиков."
            )
            state_dir = screenshot_dir / "supplier-preparation-state-20261218"
            state_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(state_dir / "suppliers-before-load-1920.png"), full_page=True)
            requests.clear()
            page.get_by_role("button", name="Показать сравнение").click()
            comparison = supplier_page.locator("#сравнение-поставщиков")
            expect(comparison.locator(".сравнение-заголовок")).to_have_text(
                "Сравнение поставщиков"
            )
            expect(comparison.locator(".сравнение-сводка")).to_contain_text(
                "ДЕМО: поставщик А — 70 ₽; закупка отключена."
            )
            assert requests == [("GET", "/api/suppliers/compare")]
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-demo-suppliers-1920.png"),
                full_page=True,
            )

            page.set_viewport_size({"width": 2560, "height": 1440})
            page.screenshot(
                path=str(screenshot_dir / "dashboard-demo-suppliers-2560.png"),
                full_page=True,
            )

            page.set_viewport_size({"width": 1707, "height": 960})
            supplier_layout = page.evaluate("""() => ({
              viewport: window.innerWidth,
              document: document.documentElement.scrollWidth,
              contentRight: document.querySelector('[data-page="раздел-поставщики"]').getBoundingClientRect().right,
            })""")
            assert supplier_layout["document"] <= supplier_layout["viewport"]
            assert supplier_layout["contentRight"] <= supplier_layout["viewport"]
            page.screenshot(
                path=str(screenshot_dir / "dashboard-demo-suppliers-1707x960.png"),
                full_page=True,
            )

            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.screenshot(
                path=str(screenshot_dir / "dashboard-demo-suppliers-390.png"),
                full_page=True,
            )
            assert all(method == "GET" for method, _path in requests)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_finance_sales_trend_uses_selected_period_and_clears_stale_data():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            group = page.locator('[data-nav-group="финансы"] .группа-переключатель')
            if group.get_attribute("aria-expanded") == "false":
                group.click()
            navigation_link(page, "Финансы").click()
            page.locator("#период-финансов").select_option("7d")
            page.get_by_role("button", name="Загрузить отчёт").click()
            trend = page.locator("#финансы-динамика")
            expect(trend.locator("svg")).to_have_attribute("aria-label", "Выручка и прибыль по дням (₽)")
            expect(trend.locator(".столбец-выручки")).to_have_count(7)
            trend.get_by_text("Подробности по дням").click()
            expect(trend.locator("tbody tr")).to_have_count(7)
            expect(trend.locator("thead")).to_contain_text("Заказов")
            screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if screenshot_root:
                directory = Path(screenshot_root)
                directory.mkdir(parents=True, exist_ok=True)
                trend.evaluate("el => { el.scrollIntoView({block: 'start'}); window.scrollBy(0, -150); }")
                page.screenshot(path=str(directory / "finance-sales-trend.png"))
            page.set_viewport_size({"width": 390, "height": 844})
            assert trend.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
            page.locator("#период-финансов").select_option("all")
            expect(trend.locator("svg")).to_have_count(0)
            page.get_by_role("button", name="Загрузить отчёт").click()
            expect(page.locator("#статус-финансов")).to_contain_text("Отчёт загружен")
            expect(trend.locator("svg")).to_have_count(0)
            expect(trend).to_contain_text(
                "За период «Всё время» показаны сводные итоги."
            )
            expect(trend).to_contain_text(
                "выберите 7, 30 или 90 дней и загрузите отчёт."
            )
            screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if screenshot_root:
                screenshot_directory = Path(screenshot_root)
                screenshot_directory.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1920, "height": 1080})
                page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(
                    path=str(screenshot_directory / "finance-all-time-hint-1920x1080.png")
                )
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_demo_finance_report_is_readable_on_wide_and_mobile_viewports(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            requests = []
            page.on(
                "request",
                lambda request: requests.append((request.method, urlsplit(request.url).path)),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            finance_group = page.locator(
                '[data-nav-group="финансы"] .группа-переключатель'
            )
            if finance_group.get_attribute("aria-expanded") == "false":
                finance_group.click()
            navigation_link(page, "Финансы").click()
            finance = page.locator('[data-page="раздел-финансы"]')
            expect(finance).to_be_visible()

            requests.clear()
            page.get_by_role("button", name="Загрузить отчёт").click()
            expect(page.locator("#статус-финансов")).to_have_text(
                "Отчёт загружен. Цены и финансовые записи не изменялись."
            )
            expect(page.locator("#строки-финансов tr")).to_have_count(11)
            currency_row = page.locator("#строки-финансов tr").filter(
                has_text="Валюта"
            ).locator("td")
            expect(currency_row).to_have_text("Российский рубль (₽)")
            assert page.evaluate("formatFinanceCurrencyLabel('USD')") == "Доллар США ($)"
            assert page.evaluate("formatFinanceCurrencyLabel('XYZ')") == "XYZ"
            margin_row = page.locator("#строки-финансов tr").filter(
                has_text="Маржа после комиссий"
            ).locator("td")
            expect(margin_row).to_contain_text("%")
            expect(margin_row).not_to_contain_text(".")
            expect(
                page.locator("#строки-финансов tr")
                .filter(has_text="Средний чек")
                .locator("td")
            ).to_contain_text("14,29")
            expect(
                page.locator("#строки-финансов tr")
                .filter(has_text="Средний чек")
                .locator("td")
            ).to_contain_text("₽")
            net_row = page.locator("#строки-финансов tr").filter(has_text="Чистая прибыль").locator("td")
            expect(net_row).to_contain_text("23,5")
            expect(net_row).to_contain_text("₽")
            category_total = page.locator("#финансы-категории tr td").last
            expect(category_total).to_contain_text("23,5")
            expect(category_total).to_contain_text("₽")
            expect(page.locator("#статус-расходов-магазина")).to_contain_text("Чистая прибыль магазина — 21,5 ₽")
            expect(page.locator("#финансы-товары tr")).to_have_count(1)
            expect(page.locator("#финансы-категории tr")).to_contain_text("ДЕМО: цифровые товары")
            page.locator("#поиск-финансов-категории").fill("нет такой категории")
            expect(page.locator("#финансы-категории tr")).to_have_count(0)
            page.locator("#поиск-финансов-категории").fill("")
            expect(page.locator("#финансы-категории tr")).to_have_count(1)
            expect(page.locator("#финансы-площадки tr")).to_have_count(1)
            expect(page.locator("#финансы-поставщики tr")).to_have_count(1)
            expect(page.locator("#финансовая-диаграмма svg")).to_have_attribute(
                "aria-label", "Прибыль по площадкам"
            )
            assert requests == [("GET", "/api/finance")]

            for width, height in ((1920, 1080), (2560, 1440), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_function(
                    """() => {
                      const container = document.querySelector('#финансовая-диаграмма');
                      const svg = container?.querySelector('svg');
                      return svg && Math.abs(svg.viewBox.baseVal.width - container.clientWidth) < 1;
                    }"""
                )
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                chart = page.locator("#финансовая-диаграмма")
                assert chart.evaluate("element => element.scrollWidth <= element.clientWidth")
                chart_box = chart.bounding_box()
                amount_box = page.locator("#финансовая-диаграмма .значение-прибыли").bounding_box()
                assert chart_box is not None and amount_box is not None
                assert amount_box["x"] >= chart_box["x"]
                assert amount_box["x"] + amount_box["width"] <= chart_box["x"] + chart_box["width"]
                page.evaluate("window.scrollTo(0, 0)")
                assert page.evaluate("window.scrollY") == 0
                page.screenshot(
                    path=str(screenshot_dir / f"dashboard-demo-finance-{width}.png"),
                    full_page=True,
                )
            assert all(method == "GET" for method, _path in requests)
            page.locator("#период-финансов").select_option("7d")
            expect(page.locator("#экспорт-финансов")).to_be_disabled()
            page.get_by_role("button", name="Загрузить отчёт").click()
            expect(page.locator("#экспорт-финансов")).to_be_enabled()
            page.locator("#экспорт-финансов").click()
            exported = page.locator("#json-экспорта-финансов").input_value()
            assert '"период": "7d"' in exported and '"категории"' in exported
            with page.expect_download() as download:
                page.locator("#скачать-финансы").click()
            assert download.value.suggested_filename == "steam-cart-finance.json"
            page.locator("#период-оборачиваемости").select_option("30d")
            page.locator("#загрузить-оборачиваемость").click()
            expect(page.locator("#статус-оборачиваемости")).to_contain_text("Расчёт завершён")
            expect(page.locator("#строки-оборачиваемости tr")).to_have_count(5)
            expect(page.locator("#строки-оборачиваемости tr").filter(has_text="Средний остаток")).to_contain_text("80.00 RUB")
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                page.set_viewport_size({"width": 1440, "height": 900})
                page.locator("#блок-оборачиваемости").scroll_into_view_if_needed()
                page.locator("#блок-оборачиваемости").evaluate("element => { element.scrollIntoView({block: 'start'}); window.scrollBy(0, -160); }")
                page.screenshot(path=str(screenshot_dir / "inventory-turnover.png"))
            page.locator("#период-оборачиваемости").select_option("90d")
            expect(page.locator("#строки-оборачиваемости tr")).to_have_count(0)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_demo_navigation_pages_render_without_overflow_on_wide_viewports(tmp_path):
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    screenshot_dir = Path(os.environ.get("DASHBOARD_SCREENSHOT_DIR", tmp_path))
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    requests: list[tuple[str, str]] = []
    page_errors: list[str] = []
    try:
        with sync_playwright() as playwright_driver:
            browser = playwright_driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on(
                "request",
                lambda request: requests.append(
                    (request.method, urlsplit(request.url).hostname or "")
                ),
            )
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.route(
                "**/*",
                lambda route: route.continue_()
                if urlsplit(route.request.url).hostname == "127.0.0.1"
                else route.abort(),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation = page.locator('nav[aria-label="Основная навигация"]')
            expect(navigation).to_be_visible()
            routes = navigation.locator('a[href^="#"]').evaluate_all(
                "links => links.map(link => ({href: link.getAttribute('href'), "
                "name: link.getAttribute('aria-label')}))"
            )
            assert len(routes) == 30, f"Ожидалось 30 страниц меню, найдено {len(routes)}"

            for width, height in ((1920, 1080), (2560, 1440)):
                page.set_viewport_size({"width": width, "height": height})
                for route in routes:
                    link = navigation.locator(f'a[href="{route["href"]}"]')
                    group = link.locator(
                        "xpath=ancestor::section[contains(@class, 'группа')]"
                    )
                    toggle = group.locator(".группа-переключатель")
                    if toggle.get_attribute("aria-expanded") == "false":
                        toggle.click()
                    expect(link).to_be_visible()
                    link.click()
                    page_name = "главная" if route["href"] == "#сводка" else route["href"][1:]
                    active_page = page.locator(f'[data-page="{page_name}"]')
                    expect(active_page).to_be_visible()
                    expect(page.locator("#заголовок-страницы")).not_to_have_text("")
                    assert page.evaluate(
                        "document.documentElement.scrollWidth <= window.innerWidth"
                    ), f"Горизонтальное переполнение: {route['name']} при ширине {width} px"
                    assert page.evaluate("window.scrollY") == 0, (
                        f"Страница {route['name']} открылась с прокруткой при ширине {width} px"
                    )
                    page.locator("#заголовок-страницы").hover()
                    page.screenshot(
                        path=str(
                            screenshot_dir
                            / f"{page_name.removeprefix('раздел-')}-{width}x{height}.png"
                        ),
                        full_page=True,
                    )

            assert all(method == "GET" for method, _host in requests)
            assert all(host == "127.0.0.1" for _method, host in requests)
            assert page_errors == [], f"Ошибки JavaScript: {page_errors}"
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_store_assistants_show_approved_answers_and_local_diagnostics():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Помощник администратора").click()
            page.locator("#проверить-помощника").click()
            expect(page.locator("#статус-помощника")).to_contain_text("Отчёт сформирован")
            page.locator("#текст-вопроса-помощнику").fill("Что с очередью?")
            page.locator("#вопрос-помощнику button").click()
            expect(page.locator("#статус-вопроса-помощнику")).to_contain_text("Действия не выполнялись")
            expect(page.locator("#ответ-помощника")).to_contain_text("очередь")
            expect(page.locator("#ответ-помощника > li").first).to_have_css("display", "grid")
            expect(page.locator("#ответ-помощника > li strong").first).to_be_visible()
            expect(page.locator("#ответ-помощника > li p").first).to_be_visible()
            screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if screenshot_root:
                directory = Path(screenshot_root)
                directory.mkdir(parents=True, exist_ok=True)
                page.locator("section", has=page.locator("#проверить-помощника")).last.screenshot(
                    path=str(directory / "admin-assistant.png"))
            navigation_link(page, "Сообщения покупателей").click()
            expect(page.locator("#faq-preview-source")).to_have_value("auto")
            page.locator("#faq-preview-source").select_option("approved")
            page.locator("#faq-preview-question").fill("Как получить товар?")
            page.locator("#faq-preview-submit").click()
            expect(page.locator("#faq-preview-answer")).to_contain_text("ДЕМО:")
            expect(page.locator("#faq-preview-status")).to_contain_text("не отправлен")
            if screenshot_root:
                page.locator("section", has=page.locator("#faq-preview-form")).last.screenshot(
                    path=str(directory / "buyer-assistant.png"))
            page.locator("#faq-preview-source").select_option("local_ai")
            page.locator("#faq-preview-submit").click()
            expect(page.locator("#faq-preview-status")).to_contain_text("оператору")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_listing_batch_preview_in_dashboard():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            assert not errors, errors
            page.locator("#товары-черновиков").fill("DEMO-CARD-001")
            page.locator("#исходная-категория-черновика").fill("Steam")
            page.locator("#площадки-черновиков").select_option("both")
            page.locator("#категория-фп-черновика").fill("demo-fp")
            page.locator("#категория-по-черновика").fill("demo-po")
            page.get_by_text("Отдельные цены площадок", exact=True).click()
            page.locator("#цена-funpay-черновика").fill("120,50")
            page.locator("#цена-playerok-черновика").fill("150.75")
            page.locator("#язык-черновика").select_option("en")
            expect(page.locator("#описание-черновика")).to_have_value("Category: {category}\nDelivery: {delivery}")
            page.get_by_role("button", name="Проверить пакет").click()
            expect(page.locator("#результат-черновиков li")).to_have_count(2)
            expect(page.locator("#результат-черновиков li").filter(has_text="FunPay")).to_contain_text("120.50")
            expect(page.locator("#результат-черновиков li").filter(has_text="Playerok")).to_contain_text("150.75")
            expect(page.locator("#результат-черновиков")).to_contain_text("Сверка снимка")
            expect(page.locator("#результат-черновиков")).to_contain_text("План без публикации")
            expect(page.locator("#статус-черновиков")).to_contain_text("Предпросмотр")
            page.get_by_role("button", name="Сверить привязки FunPay через сайт").click()
            expect(page.locator("#статус-черновиков")).to_contain_text("Привязки FunPay прочитаны по запросу")
            expect(page.locator("#результат-черновиков li").filter(has_text="FunPay")).to_contain_text("Не проверено: цена, валюта, количество")
            page.get_by_role("button", name="Сверить привязки Playerok через API").click()
            expect(page.locator("#результат-черновиков li").filter(has_text="Playerok")).to_contain_text("Не проверено: цена, валюта, количество")
            expect(page.locator("#статус-черновиков")).to_contain_text("Привязки Playerok прочитаны по запросу")
            assert not errors
            screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if screenshot_root:
                directory = Path(screenshot_root)
                directory.mkdir(parents=True, exist_ok=True)
                page.locator("section", has=page.locator("#форма-черновиков-лотов")).last.screenshot(
                    path=str(directory / "listing-batch-preview.png"),
                    style=".верхняя-панель { position: static !important; } .пропустить-к-содержимому { display: none !important; }")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_playerok_listing_attention_is_visible_in_dashboard():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()

            def preview_with_blocked_status(route):
                response = route.fetch()
                data = response.json()
                data["rows"][0]["snapshot_check"].update({
                    "playerok_status": "Заблокирован",
                    "playerok_attention": "Проверьте причину блокировки на Playerok.",
                })
                route.fulfill(response=response, json=data)

            page.route("**/api/listings/preview", preview_with_blocked_status)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.locator("#товары-черновиков").fill("DEMO-CARD-001")
            page.locator("#площадки-черновиков").select_option("Playerok")
            page.locator("#исходная-категория-черновика").fill("Steam")
            page.locator("#категория-по-черновика").fill("demo-po")
            page.get_by_role("button", name="Проверить пакет").click()
            result = page.locator("#результат-черновиков")
            expect(result).to_contain_text("Статус Playerok: Заблокирован")
            expect(result).to_contain_text("Проверьте причину блокировки на Playerok.")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_listing_observation_save_requires_explicit_selection(monkeypatch, tmp_path):
    import dashboard_demo
    from services.listing_observations import load_listing_observations, save_listing_observations

    (tmp_path / "listing_snapshots.py").touch()
    original = dashboard_demo.создать_сервер

    def create_server(*args, **kwargs):
        kwargs["поставщик_наблюдений_лотов"] = lambda keys: load_listing_observations(tmp_path, keys)
        kwargs["сохранитель_наблюдений_лотов"] = lambda value, ids: save_listing_observations(tmp_path, value, ids)
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create_server)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.locator("#товары-черновиков").fill("DEMO-CARD-001")
            page.locator("#исходная-категория-черновика").fill("Steam")
            page.locator("#площадки-черновиков").select_option("FunPay")
            page.locator("#категория-фп-черновика").fill("demo-fp")
            save = page.locator("#сохранить-наблюдения")
            expect(save).to_be_hidden()
            page.get_by_role("button", name="Проверить пакет").click()
            expect(save).to_be_visible()
            assert save.bounding_box()["width"] == 18
            assert save.bounding_box()["height"] == 18
            assert not (tmp_path / "var").exists()
            save.check()
            page.get_by_role("button", name="Сверить привязки FunPay через сайт").click()
            expect(page.locator("#статус-черновиков")).to_contain_text("Сохранено наблюдений в проекте: 1")
            expect(save).not_to_be_checked()
            assert (tmp_path / "var" / "listing-observations.sqlite3").is_file()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_listing_draft_journal_in_dashboard(monkeypatch, tmp_path):
    import dashboard_demo
    from services.listing_draft_journal import read_listing_drafts, save_listing_draft

    (tmp_path / "listing_snapshots.py").touch()
    original = dashboard_demo.создать_сервер

    def create_server(*args, **kwargs):
        kwargs["поставщик_журнала_черновиков"] = lambda identity: read_listing_drafts(tmp_path, identity)
        kwargs["сохранитель_черновиков"] = lambda value, revision: save_listing_draft(tmp_path, value, revision)
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create_server)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.get_by_role("button", name="История пакетов").click()
            expect(page.locator("#статус-журнала-лотов")).to_contain_text("Журнал пока пуст")
            page.locator("#товары-черновиков").fill("DEMO-CARD-001")
            page.locator("#исходная-категория-черновика").fill("Steam")
            page.locator("#категория-фп-черновика").fill("demo-fp")
            page.get_by_role("button", name="Проверить пакет").click()
            save = page.get_by_role("button", name="Сохранить проверенный пакет")
            expect(save).to_be_enabled()
            page.locator("#название-черновика").fill("{name} новые")
            expect(save).to_be_disabled()
            page.get_by_role("button", name="Проверить пакет").click()
            expect(save).to_be_enabled()
            assert not (tmp_path / "var").exists()
            save.click()
            expect(page.locator("#статус-журнала-лотов")).to_contain_text("запись №1")
            page.get_by_role("button", name="История пакетов").click()
            page.locator("#журнал-черновиков summary").first.click()
            expect(page.locator("#журнал-черновиков pre")).to_contain_text("новые")
            page.evaluate("""() => {
              const original = window.fetch;
              window.fetch = async (...args) => {
                const response = await original(...args);
                if (args[0] === '/api/listings/preview') {
                  document.documentElement.dataset.previewWaiting = 'true';
                  await new Promise(resolve => { window.releasePreview = resolve; });
                  document.documentElement.dataset.previewReleased = 'true';
                }
                return response;
              };
            }""")
            page.get_by_role("button", name="Проверить пакет").click()
            expect(page.locator("html")).to_have_attribute("data-preview-waiting", "true")
            page.locator("#название-черновика").fill("{name} изменён")
            page.evaluate("window.releasePreview()")
            expect(page.locator("html")).to_have_attribute("data-preview-released", "true")
            expect(save).to_be_disabled()
            expect(page.locator("#результат-черновиков li")).to_have_count(0)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_listing_category_rules_prepare_and_save(monkeypatch, tmp_path):
    import dashboard_demo
    from services.listing_rules import ListingRuleStore
    from services.listing_draft_journal import read_listing_drafts, save_listing_draft

    (tmp_path / "listing_snapshots.py").touch()
    original = dashboard_demo.создать_сервер

    def create_server(*args, **kwargs):
        kwargs["хранилище_правил_лотов"] = ListingRuleStore(tmp_path)
        kwargs["поставщик_журнала_черновиков"] = lambda identity: read_listing_drafts(tmp_path, identity)
        kwargs["сохранитель_черновиков"] = lambda value, revision: save_listing_draft(tmp_path, value, revision)
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create_server)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.locator("#панель-правил-лотов summary").click()
            expect(page.locator("#статус-правил-лотов")).to_contain_text("Правил загружено: 0")
            page.locator("#категория-источника-правила").fill("Steam")
            page.locator("#категория-площадки-правила").fill("demo-fp")
            page.get_by_role("button", name="Сохранить правило").click()
            expect(page.locator("#статус-правил-лотов")).to_contain_text("Правило сохранено")
            page.locator("#панель-правил-лотов summary").click()
            page.locator("#товары-черновиков").fill("DEMO-CARD-001")
            page.locator("#язык-черновика").select_option("en")
            page.get_by_role("button", name="Подготовить пакет по правилам категорий").click()
            expect(page.locator("#результат-черновиков li")).to_have_count(1)
            expect(page.get_by_role("button", name="Сохранить проверенный пакет")).to_be_enabled()
            page.get_by_role("button", name="Сохранить проверенный пакет").click()
            expect(page.locator("#статус-журнала-лотов")).to_contain_text("запись №1")
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_demo_shop_scenarios_run_only_on_request():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            page.on("request", lambda request: requests.append(request.url)
                    if "/api/demo/shop-scenarios" in request.url else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Тестовый магазин").click()
            expect(page.locator("#тестовый-магазин-недоступен")).to_be_hidden()
            expect(page.locator("#демо-магазин-сценарии")).to_contain_text("цифровой выдачи")
            assert requests == []
            page.get_by_role("button", name="Запустить проверки магазина").click()
            expect(page.locator("#статус-сценариев-магазина")).to_contain_text("Проверки пройдены")
            expect(page.locator("#шаги-сценариев-магазина li")).to_have_count(20)
            expect(page.locator("#шаги-сценариев-магазина")).to_contain_text("повтор создания")
            expect(page.locator("#шаги-сценариев-магазина")).to_contain_text("Возвраты FunPay освобождают")
            expect(page.locator("#шаги-сценариев-магазина")).to_contain_text("конфликт склада с FunPay")
            expect(page.locator("#шаги-сценариев-магазина")).to_contain_text("Steam · предложение и таймаут")
            expect(page.locator("#шаги-сценариев-магазина")).to_contain_text("Steam-резерв пяти наборов восстановлен")
            assert len(requests) == 1
            screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if screenshot_root:
                directory = Path(screenshot_root)
                directory.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1440, "height": 1300})
                page.locator("#раздел-тестовый-магазин").evaluate(
                    "element => window.scrollBy(0, element.getBoundingClientRect().top - 92)"
                )
                page.evaluate("document.activeElement?.blur()")
                page.screenshot(path=str(directory / "shop-scenarios.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_demo_panel_update_preview_is_offline():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            external = []
            page.on("request", lambda request: external.append(request.url)
                    if urlsplit(request.url).hostname not in ("127.0.0.1", "localhost") else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Обновления").click()
            page.get_by_role("button", name="Проверить обновления").click()
            expect(page.locator("#статус-обновления-панели")).to_contain_text("опубликованных пакетов")
            navigation_link(page, "Помощник администратора").click()
            expect(page.locator("#заголовок-помощника")).to_be_visible()
            assert not external
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_staged_plugin_toggle_requires_explicit_confirmation(monkeypatch):
    import dashboard_demo

    class Staging:
        enabled = False
        calls = []

        def snapshot(self):
            return {"доступность": "доступна", "модули": [{"название": "catalog", "версия": "1.0.0",
                     "включён": self.enabled, "целостность": "проверена", "подпись_издателя": "подтверждена",
                     "подписка_доступна": self.enabled, "подписка_запрошена": True,
                     "события": ["order.updated", "inventory.reserved"]}], "скрыто": 0}

        def preview(self, name, version):
            self.calls.append((name, version, "preview"))
            return {"message": "Проверено"}

        def replay_events(self, name, version):
            self.calls.append((name, version, "replay"))
            return {"обработано": 1, "состояние": "требуется проверка", "событие": "a" * 64}

        def skip_event(self, name, version, key):
            self.calls.append((name, version, "skip"))

        def change_state(self, name, version, enabled):
            self.calls.append((name, version, enabled))
            self.enabled = enabled
            return self.snapshot()

        def recover(self, name, version, action):
            self.calls.append((name, version, action))
            return self.snapshot()

        def audit(self):
            return [{"name": "catalog", "version": "1.0.0", "action": "включение", "actor_id": 1}]

    staging = Staging()
    class Subscriptions:
        running = False
        review = False

        def status(self):
            if self.review:
                return [{"name": "catalog", "version": "1.0.0", "state": "требуется проверка",
                         "processed": 2, "review_key": "a" * 64}]
            return [{"name": "catalog", "version": "1.0.0", "state": "запущена", "processed": 2}] if self.running else []

        def start(self, name, version):
            assert (name, version) == ("catalog", "1.0.0")
            self.running = True

        def stop(self, name, version):
            assert (name, version) == ("catalog", "1.0.0")
            self.running = False

        def skip_review(self, name, version, key):
            assert (name, version, key) == ("catalog", "1.0.0", "a" * 64)
            self.review = False

        def close(self):
            self.running = False

    subscriptions = Subscriptions()
    original = dashboard_demo.создать_сервер
    def create(*args, **kwargs):
        kwargs["хранилище_модулей"] = lambda: staging
        kwargs["подписки_модулей"] = subscriptions
        return original(*args, **kwargs)
    monkeypatch.setattr(dashboard_demo, "создать_сервер", create)
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Модули").click()
            page.get_by_role("button", name="Загрузить подготовленные расширения").click()
            enable = page.locator("#подготовленные-модули").get_by_role("button", name="Включить")
            expect(enable).to_be_visible()
            expect(page.locator("#подготовленные-модули")).to_contain_text("Изменение заказа")
            expect(page.locator("#подготовленные-модули")).to_contain_text("Резерв создан")
            assert not staging.calls
            page.locator("#подготовленные-модули").get_by_role("button", name="Проверить в изоляции").click()
            expect(page.locator("#журнал-подготовленных-модулей")).to_contain_text("Проверено")
            assert staging.calls == [("catalog", "1.0.0", "preview")]
            staging.calls.clear()
            page.once("dialog", lambda dialog: dialog.dismiss())
            enable.click()
            assert not staging.calls
            page.once("dialog", lambda dialog: dialog.accept())
            enable.click()
            expect(page.locator("#статус-подготовленных-модулей")).to_contain_text("Состояние сохранено")
            expect(page.locator("#подготовленные-модули").get_by_role("button", name="Отключить")).to_be_visible()
            assert staging.calls == [("catalog", "1.0.0", True)]
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Запустить подписку").click()
            expect(page.get_by_role("button", name="Остановить подписку")).to_be_visible()
            assert subscriptions.running
            screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if screenshot_root:
                directory = Path(screenshot_root)
                directory.mkdir(parents=True, exist_ok=True)
                page.locator("#список-подписок-модулей").screenshot(path=str(directory / "plugin-subscription.png"))
            page.get_by_role("button", name="Остановить подписку").click()
            expect(page.locator("#статус-подписок-модулей")).to_contain_text("не запущены")
            assert not subscriptions.running
            subscriptions.review = True
            page.get_by_role("button", name="Обновить подписки").click()
            skip_subscription = page.get_by_role("button", name="Пропустить событие подписки")
            expect(skip_subscription).to_be_visible()
            page.once("dialog", lambda dialog: dialog.dismiss())
            skip_subscription.click()
            assert subscriptions.review
            page.once("dialog", lambda dialog: dialog.accept())
            skip_subscription.click()
            expect(page.locator("#статус-подписок-модулей")).to_contain_text("не запущены")
            assert not subscriptions.review
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#подготовленные-модули").get_by_role("button", name="Обработать события ядра").click()
            expect(page.locator("#журнал-подготовленных-модулей")).to_contain_text("требуется проверка")
            assert staging.calls[-1] == ("catalog", "1.0.0", "replay")
            screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if screenshot_root:
                directory = Path(screenshot_root)
                directory.mkdir(parents=True, exist_ok=True)
                page.locator("#подготовленные-модули").screenshot(path=str(directory / "plugin-events.png"))
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Пропустить событие").click()
            expect(page.locator("#журнал-подготовленных-модулей")).to_contain_text("пропущенным")
            assert staging.calls[-1] == ("catalog", "1.0.0", "skip")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#подготовленные-модули").get_by_role("button", name="Откатить").click()
            expect(page.locator("#статус-подготовленных-модулей")).to_contain_text("Состояние сохранено")
            assert staging.calls[-1] == ("catalog", "1.0.0", "rollback")
            page.get_by_role("button", name="Показать журнал плана").click()
            expect(page.locator("#журнал-подготовленных-модулей")).to_contain_text("включение")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_panel_update_prepares_only_after_explicit_click(monkeypatch):
    import dashboard_demo
    from scripts import update_signatures

    monkeypatch.setattr(update_signatures, "TRUSTED_UPDATE_KEYS", (b"synthetic",))

    original = dashboard_demo.создать_сервер
    calls = []
    def create(*args, **kwargs):
        kwargs["поставщик_обновления_панели"] = lambda: {
            "установлено": "3.0.0", "версия": "3.0.1", "состояние": "доступно",
            "пакет": "synthetic.zip", "sha256": "a" * 64,
        }
        def prepare(version, sha):
            calls.append((version, sha))
            return {"каталог": "var/update-staging/test"}
        kwargs["подготовщик_обновления_панели"] = prepare
        return original(*args, **kwargs)
    monkeypatch.setattr(dashboard_demo, "создать_сервер", create)
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.add_init_script("window.pywebview = {api: {install_prepared_update: async () => ({ok: true})}}")
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Обновления").click()
            prepare = page.get_by_role("button", name="Подготовить пакет")
            expect(prepare).to_be_hidden()
            page.get_by_role("button", name="Проверить обновления").click()
            expect(prepare).to_be_visible()
            assert not calls
            prepare.click()
            expect(page.locator("#статус-обновления-панели")).to_contain_text("var/update-staging/test")
            assert calls == [("3.0.1", "a" * 64)]
            install = page.get_by_role("button", name="Установить и закрыть панель")
            expect(install).to_be_visible()
            install.click()
            expect(page.locator("#статус-обновления-панели")).to_contain_text("Панель закрывается")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_funpay_candidate_demo_is_read_only():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            page.on("request", lambda request: requests.append(request)
                    if "/api/funpay/candidate/" in request.url else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "FunPay").click()
            assert requests == []
            page.get_by_role("button", name="Показать заказы FunPay", exact=True).click()
            rows = page.locator("#строки-заказов tr")
            expect(rows).to_have_count(1)
            order_id = rows.first.locator("strong").first.inner_text()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(target / "funpay-order-1440.png"))
            page.get_by_role("button", name=f"Проверить кандидата для заказа {order_id}").click()
            expect(page.locator("#номер-кандидата-funpay")).to_have_value(order_id)
            assert requests == []
            page.get_by_role("button", name="Проверить кандидата").click()
            expect(page.locator("#статус-кандидата-funpay")).to_contain_text("Кандидат: DEMO-CARD-001")
            expect(page.locator("#статус-кандидата-funpay")).to_contain_text("Привязка не подтверждена")
            assert len(requests) == 1 and requests[0].method == "GET"
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(target / "funpay-candidate-1440.png"))
                page.get_by_role("region", name="Кандидат привязки FunPay").screenshot(
                    path=str(target / "funpay-candidate.png")
                )
            pending = []
            page.route("**/api/funpay/candidate/*", lambda route: pending.append(route))
            page.get_by_role("button", name="Проверить кандидата").click()
            expect(page.locator("#статус-кандидата-funpay")).to_contain_text("Проверяю")
            assert len(pending) == 1
            page.locator("#номер-кандидата-funpay").fill("DEMO1002")
            with page.expect_response(lambda response: "/api/funpay/candidate/" in response.url):
                pending[0].fulfill(status=200, json={
                    "статус": "кандидат", "товар_id": "OLD-CANDIDATE", "наборов": 1,
                })
            page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
            expect(page.locator("#статус-кандидата-funpay")).to_contain_text("Номер изменён")
            expect(page.get_by_role("button", name="Проверить кандидата")).to_be_enabled()
            page.unroute("**/api/funpay/candidate/*")
            page.get_by_role("button", name="Проверить кандидата").click()
            expect(page.locator("#статус-кандидата-funpay")).to_contain_text("Заказ отсутствует в локальном журнале")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                page.get_by_role("region", name="Кандидат привязки FunPay").screenshot(
                    path=str(Path(directory) / "funpay-candidate-reason.png")
                )
            page.locator("#номер-кандидата-funpay").fill("../invalid")
            page.get_by_role("button", name="Проверить кандидата").click()
            expect(page.locator("#статус-кандидата-funpay")).to_contain_text("Введите")
            assert len(requests) == 3
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_automation_stop_status_in_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Автоматизация").click()
            page.get_by_role("button", name="Проверить предохранитель").click()
            expect(page.locator("#статус-остановки")).to_contain_text("Предохранитель не активен")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_delivery_plan_demo_is_read_only_and_switches_with_history():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            page.on("request", lambda request: requests.append((request.method, urlsplit(request.url).path)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Заказы").click()
            plan = page.get_by_role("button", name="План выдачи заказа DEMO-READY-3001")
            plan.click()
            detail = page.locator(".строка-истории-заказа")
            expect(detail).to_contain_text("Цифровой ключ")
            expect(detail).to_contain_text("Выдача не запускается")
            expect(plan).to_have_attribute("aria-expanded", "true")
            history = page.get_by_role("button", name="История заказа DEMO-READY-3001")
            history.click()
            expect(plan).to_have_attribute("aria-expanded", "false")
            expect(history).to_have_attribute("aria-expanded", "true")
            plan.click()
            expect(detail).to_contain_text("Цифровой ключ")
            expect(history).to_have_attribute("aria-expanded", "false")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "delivery-plan-20261230"
                folder.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1440, "height": 900})
                detail.scroll_into_view_if_needed()
                page.evaluate("document.activeElement?.blur()")
                page.screenshot(path=str(folder / "delivery-plan-1440.png"))
                page.set_viewport_size({"width": 390, "height": 844})
                detail.scroll_into_view_if_needed()
                page.screenshot(path=str(folder / "delivery-plan-mobile.png"))
            assert all(method == "GET" for method, path in requests if path == "/api/orders/delivery-plan")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_asf_plugin_evidence_is_explicit_and_clears_on_profile_change():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            errors = []
            page.on("request", lambda request: requests.append(request.url)
                    if "/api/steam/asf-plugin-evidence" in request.url else None)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            navigation_link(page, "Плагины ASF").click()
            page.get_by_role("button", name="Загрузить профили ASF").click()
            profile = page.locator("#выбор-профиля-плагинов-asf")
            profile.select_option("demo-primary")
            assert requests == []
            page.get_by_role("button", name="Сверить проверенные версии").click()
            rows = page.locator("#строки-совместимости-asf")
            expect(rows).to_contain_text("загрузка подтверждена")
            expect(rows).to_contain_text("загрузка не удалась")
            expect(rows).to_contain_text("нет данных")
            expect(page.locator("#статус-совместимости-asf")).to_contain_text("Команды и работа аккаунтов не подтверждены")
            assert len(requests) == 1
            plan_form = page.locator("#форма-плана-плагина-asf")
            expect(plan_form).to_be_visible()
            plan_form.get_by_label("Плагин", exact=True).select_option("ASFEnhance")
            plan_form.get_by_role("button", name="Проверить официальный релиз").click()
            expect(plan_form.locator("#статус-релиза-плагина-asf")).to_contain_text("синтетический релиз")
            plan_form.get_by_label("Версия кандидата").fill("3.0.0.6")
            plan_form.get_by_role("button", name="Проверить план обновления").click()
            expect(plan_form.locator("#результат-плана-плагина-asf")).to_contain_text("обновление не требуется")
            expect(plan_form.locator("#результат-плана-плагина-asf")).to_contain_text("План отката")
            plan_form.get_by_label("Версия кандидата").fill("99.0.0.0")
            plan_form.get_by_role("button", name="Проверить план обновления").click()
            expect(plan_form.locator("#результат-плана-плагина-asf")).to_contain_text("кандидат не найден")
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "asf-plugin-evidence-20261230"
                folder.mkdir(parents=True, exist_ok=True)
                rows.locator("article").first.scroll_into_view_if_needed()
                page.evaluate("document.activeElement?.blur()")
                page.screenshot(path=str(folder / "asf-plugin-evidence-1440.png"))
            profile.select_option("demo-secondary")
            expect(page.locator("#результат-совместимости-asf")).to_be_hidden()
            expect(rows.locator("article")).to_have_count(0)
            assert errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

def test_shop_sandbox_rejects_incomplete_scenario_report():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.route("**/api/demo/shop-scenarios", lambda route: route.fulfill(
                status=200, content_type="application/json",
                body=json.dumps({"количество": 2, "шаги": ["Неполный отчёт"]}, ensure_ascii=False),
            ))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Тестовый магазин").click()
            page.get_by_role("button", name="Запустить проверки магазина").click()
            expect(page.locator("#статус-сценариев-магазина")).to_contain_text("с ошибкой")
            expect(page.locator("#шаги-сценариев-магазина li")).to_have_count(0)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_digital_binding_preview_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.locator("#форма-цифровой-привязки").get_by_label("ID лота", exact=True).fill("900004")
            page.locator("#цифровые-продажи").fill("2")
            page.get_by_role("button", name="Рассчитать", exact=True).click()
            status = page.locator("#статус-цифровой-привязки")
            expect(status).to_contain_text("DEMO-KEY-004")
            expect(status).to_contain_text("единиц: 6")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.get_by_role("region", name="Проверка количества цифрового товара").screenshot(
                    path=str(target / "digital-binding-preview.png")
                )
            page.locator("#цифровая-площадка").select_option("Playerok")
            page.locator("#форма-цифровой-привязки").get_by_label("ID лота", exact=True).fill("demo-item-004")
            page.get_by_role("button", name="Рассчитать", exact=True).click()
            expect(status).to_contain_text("единиц: 6")
            page.locator("#форма-цифровой-привязки").get_by_label("ID лота", exact=True).fill("unknown")
            page.get_by_role("button", name="Рассчитать", exact=True).click()
            expect(status).to_contain_text("Расчёт отклонён")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.get_by_role("button", name="Рассчитать", exact=True)).to_be_visible()
            assert page.evaluate("document.body.scrollWidth <= document.documentElement.clientWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_digital_binding_editor_demo_workflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.locator("#редактор-товар").fill("DEMO-KEY-004")
            page.locator("#редактор-загрузить").click()
            status = page.locator("#редактор-статус")
            expect(status).to_contain_text("Локальная привязка загружена")
            expect(page.locator("#редактор-сохранить")).to_be_disabled()
            page.locator("#редактор-единиц").fill("5")
            page.locator("#редактор-подтверждение").check()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.get_by_role("region", name="Цифровые привязки каталога").screenshot(
                    path=str(target / "digital-binding-editor.png"))
            page.locator("#редактор-сохранить").click()
            expect(status).to_contain_text("Локальная привязка сохранена")
            page.locator("#редактор-площадка").select_option("Playerok")
            expect(page.locator("#редактор-сохранить")).to_be_disabled()
            page.locator("#редактор-загрузить").click()
            expect(page.locator("#редактор-лот")).to_have_value("demo-item-004")
            page.locator("#редактор-подтверждение").check()
            page.locator("#редактор-удалить").click()
            expect(status).to_contain_text("Локальная привязка удалена")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.locator("#редактор-загрузить")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_playerok_steam_reservation_preview_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            button = page.get_by_role("button", name="Проверить Steam-резерв Playerok")
            expect(button).to_be_disabled()
            page.locator("#цифровой-заказ-площадка").select_option("Playerok")
            page.locator("#цифровой-заказ-id").fill("DEMO-STEAM-01")
            button.click()
            status = page.locator("#цифровой-заказ-статус")
            expect(status).to_contain_text("наборов: 1")
            expect(status).to_contain_text("Выдача не запускается")
            confirm = page.get_by_role("button", name="Подтвердить локальный резерв")
            expect(confirm).to_be_enabled()
            confirm.click()
            expect(status).to_contain_text("Локальный резерв создан")
            expect(confirm).to_be_disabled()
            button.click()
            expect(status).to_contain_text("В ядре уже есть резерв")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.get_by_role("region", name="Проверка цифрового заказа").screenshot(
                    path=str(target / "playerok-steam-preview.png"))
            page.locator("#цифровой-заказ-id").fill("UNKNOWN")
            button.click()
            expect(status).to_contain_text("Не удалось подтвердить")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_digital_order_review_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            page.on("request", lambda req: requests.append((req.method, urlsplit(req.url).path)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            status = page.locator("#цифровой-заказ-статус")
            for platform, number in (("FunPay", "DEMODIGITAL1"), ("Playerok", "DEMO-DIGITAL-2")):
                page.locator("#цифровой-заказ-площадка").select_option(platform)
                page.locator("#цифровой-заказ-id").fill(number)
                page.get_by_role("button", name="Проверить цифровой заказ").click()
                expect(status).to_contain_text("единиц: 6")
                expect(status).to_contain_text("Доступно: 8")
                expect(status).to_contain_text("Доступного остатка достаточно.")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.get_by_role("region", name="Проверка цифрового заказа").screenshot(
                    path=str(target / "digital-order-review.png"))
            page.locator("#цифровой-заказ-id").fill("unknown")
            page.get_by_role("button", name="Проверить цифровой заказ").click()
            expect(status).to_contain_text("не найден")
            page.route("**/api/orders/digital-review?*", lambda route: route.fulfill(json={
                "готово": False, "причина": "Связь с лотом не подтверждена.",
                "кандидат": {"товар_id": "key-1", "количество": 6},
            }))
            page.locator("#цифровой-заказ-площадка").select_option("FunPay")
            page.locator("#цифровой-заказ-id").fill("ABCD")
            page.get_by_role("button", name="Проверить цифровой заказ").click()
            expect(status).to_contain_text("Связь с лотом не подтверждена")
            expect(status).to_contain_text("возможное количество: 6")
            expect(status).not_to_contain_text("Доступного остатка достаточно")
            page.set_viewport_size({"width": 390, "height": 844})
            expect(page.get_by_role("button", name="Проверить цифровой заказ")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert [(m, p) for m, p in requests if p == "/api/orders/digital-review"] == [("GET", "/api/orders/digital-review")] * 4
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_digital_order_selection_does_not_request_review():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda req: requests.append(urlsplit(req.url).path))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            page.get_by_role("button", name="Загрузить заказы", exact=True).click()
            for platform, number in (("FunPay", "DEMO1001"), ("Playerok", "DEMO-PO-2001")):
                page.get_by_role("button", name=f"Открыть цифровую проверку заказа {number}").click()
                expect(page.locator("#цифровой-заказ-площадка")).to_have_value(platform)
                expect(page.locator("#цифровой-заказ-id")).to_have_value(number)
                expect(page.locator("#цифровой-заказ-статус")).to_contain_text("Заказ выбран")
            assert "/api/orders/digital-review" not in requests
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_playerok_deal_review_requires_explicit_click():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda req: requests.append(urlsplit(req.url).path))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            button = page.get_by_role("button", name="Сверить с Playerok")
            expect(button).to_be_disabled()
            page.locator("#цифровой-заказ-площадка").select_option("Playerok")
            page.locator("#цифровой-заказ-id").fill("DEMO-DIGITAL-2")
            expect(button).to_be_enabled()
            assert "/api/playerok/deal-review" not in requests
            button.click()
            expect(page.locator("#цифровой-заказ-статус")).to_contain_text("Число продаж")
            assert requests.count("/api/playerok/deal-review") == 1
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                page.get_by_role("region", name="Проверка цифрового заказа").screenshot(
                    path=str(Path(directory) / "playerok-deal-review.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_funpay_order_review_requires_explicit_click():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda req: requests.append(urlsplit(req.url).path))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            button = page.get_by_role("button", name="Сверить с FunPay")
            expect(button).to_be_disabled()
            page.locator("#цифровой-заказ-id").fill("DEMODIGITAL1")
            expect(button).to_be_enabled()
            assert "/api/funpay/order-review" not in requests
            button.click()
            expect(page.locator("#цифровой-заказ-статус")).to_contain_text("Связь с лотом не подтверждена")
            assert requests.count("/api/funpay/order-review") == 1
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                page.get_by_role("region", name="Проверка цифрового заказа").screenshot(
                    path=str(Path(directory) / "funpay-order-review.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_manual_digital_review_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            page.locator("#цифровой-заказ-id").fill("DEMODIGITAL1")
            page.get_by_text("Отметка ручной сверки", exact=True).click()
            page.get_by_role("button", name="Загрузить отметку").click()
            expect(page.locator("#статус-ручной-сверки")).to_contain_text("Отметки нет")
            page.locator("#лот-ручной-сверки").fill("900004")
            page.locator("#продажи-ручной-сверки").fill("2")
            save = page.get_by_role("button", name="Сохранить отметку")
            expect(save).to_be_disabled()
            page.locator("#подтверждение-ручной-сверки").check()
            save.click()
            expect(page.locator("#статус-ручной-сверки")).to_contain_text("Выдача не разрешена")
            page.get_by_role("button", name="Сравнить с остатком склада").click()
            expect(page.locator("#статус-ручной-сверки")).to_contain_text("требуется: 6 · доступно: 8")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.locator("#ручная-сверка").evaluate("el => el.scrollIntoView({block:'center'})")
                page.screenshot(path=str(target / "digital-stock-preview.png"))
            page.locator("#цифровой-заказ-id").fill("OTHER123")
            expect(save).to_be_disabled()
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)



def test_signed_plugin_settings_form(tmp_path):
    from plugin_registry import НастройкаМодуля
    from services.plugin_staging import PluginStaging

    (tmp_path / 'plugin_manager.py').touch()
    staging = PluginStaging(tmp_path)
    package = b'\x00asm synthetic browser fixture'
    manifest = МанифестМодуля(
        'example', '1.0.0', 'test', hashlib.sha256(package).hexdigest(),
        лицензия='MIT', совместимая_версия_проекта='3.0.0',
        настройки=(НастройкаМодуля('enabled', 'bool', True, название='Включено'),
                   НастройкаМодуля('interval', 'int', 10, минимум=1, максимум=60, название='Интервал'),
                   НастройкаМодуля('mode', 'enum', 'quiet', варианты=('quiet', 'normal'), название='Режим', подписи_вариантов=('Тихий', 'Обычный'))))
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    staging.trust_publisher(public, label='Тест', source_evidence='синтетический ключ теста', confirm=True)
    staging.import_signed(manifest, package, key.sign(plugin_manifest_message(manifest)), public)
    from system_status import собрать_снимок
    token = 'synthetic-browser-token-000000000000'
    server = создать_сервер(lambda: собрать_снимок([]), token, порт=0, хранилище_модулей=lambda: staging)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={'width': 1920, 'height': 1080})
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.locator('#форма-доступа summary').click()
            page.locator('#токен').fill(token)
            page.get_by_role('button', name='Обновить состояние').click()
            navigation_link(page, 'Модули').click()
            page.get_by_role('button', name='Загрузить подготовленные расширения').click()
            page.get_by_role('button', name='Настройки расширения').click()
            form = page.locator('#подготовленные-модули form')
            expect(form).to_be_visible()
            form.get_by_label('Интервал').fill('25')
            form.get_by_label('Режим').select_option('normal')
            form.get_by_role('button', name='Сохранить настройки').click()
            expect(form.get_by_role('status')).to_contain_text('Настройки сохранены')
            from services.plugin_settings import read_settings
            assert read_settings(staging, 'example', '1.0.0')['значения']['interval'] == 25
            if os.environ.get('DASHBOARD_SCREENSHOT_DIR'):
                folder = Path(os.environ['DASHBOARD_SCREENSHOT_DIR']) / 'plugin-settings-20261231'
                folder.mkdir(parents=True, exist_ok=True)
                page.locator('#подготовленные-модули').screenshot(path=str(folder / 'настройки-расширения.png'))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)



def test_littlefox_snapshot_connection_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            external = []
            page.on("request", lambda req: external.append(req.url)
                    if urlsplit(req.url).hostname not in ("127.0.0.1", "localhost") else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.locator("#список-littlefox-снимков").click()
            page.locator("#снимок-littlefox").select_option("demo.json")
            page.locator("#валюта-снимка-littlefox").select_option("RUB")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#подключить-снимок-littlefox").click()
            expect(page.locator("#статус-снимка-littlefox")).to_contain_text("подключён к сравнению")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#отключить-снимок-littlefox").click()
            expect(page.locator("#статус-снимка-littlefox")).to_contain_text("отключён от сравнения")
            assert not external
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_gengine_snapshot_preview_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    products = [{"id": i, "name": f"Ключ {i:03}", "denominations": [
        {"id": i + 100, "amount": "10", "unit": "USD", "activation_required": False,
         "listings": [{"id": i + 1000, "price": str(i), "stock": 5}]}]} for i in range(1, 56)]
    raw = json.dumps({"total": 55, "offset": 0, "limit": 100, "items": products}, ensure_ascii=False).encode()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            external = []
            page.on("request", lambda req: external.append(req.url) if urlsplit(req.url).hostname not in ("127.0.0.1", "localhost") else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.locator("#файл-gengine").set_input_files({"name": "snapshot.json", "mimeType": "application/json", "buffer": raw})
            page.locator("#валюта-gengine").select_option("RUB")
            page.get_by_role("button", name="Проверить снимок").click()
            expect(page.locator("#строки-gengine tr")).to_have_count(50)
            page.locator("#далее-gengine").click()
            expect(page.locator("#строки-gengine tr")).to_have_count(5)
            page.locator("#поиск-gengine").fill("Ключ 002")
            page.get_by_role("button", name="Проверить снимок").click()
            expect(page.locator("#строки-gengine tr")).to_have_count(1)
            expect(page.locator("#строки-gengine")).to_contain_text("2 RUB")
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "gengine-preview-20261231"
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("#предпросмотр-gengine").screenshot(path=str(folder / "снимок-каталога.png"))
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.locator("#файл-gengine").set_input_files({"name": "bad.json", "mimeType": "application/json", "buffer": b"{"})
            page.get_by_role("button", name="Проверить снимок").click()
            expect(page.locator("#статус-gengine")).to_contain_text("Проверка отклонена")
            assert not external
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)



def test_gengine_staging_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    raw = json.dumps({"total": 1, "offset": 0, "items": [
        {"id": 1, "name": "Ключ", "denominations": [
            {"id": 2, "amount": "10", "unit": "USD", "activation_required": False,
             "listings": [{"id": 3, "price": "12.50", "stock": 7}]}]}]}, ensure_ascii=False).encode()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.locator("#файл-gengine").set_input_files({"name": "snapshot.json", "mimeType": "application/json", "buffer": raw})
            page.locator("#валюта-gengine").select_option("RUB")
            page.get_by_role("button", name="Проверить снимок").click()
            page.locator("#строки-gengine").get_by_role("button", name="Подготовить").click()
            page.locator("#id-подготовки-gengine").fill("demo-key")
            page.locator("#категория-подготовки-gengine").fill("Ключи")
            page.locator("#цена-подготовки-gengine").fill("20")
            page.get_by_role("button", name="Проверить сопоставление").click()
            expect(page.locator("#статус-подготовки-gengine")).to_contain_text("локальный остаток 0")
            save = page.get_by_role("button", name="Сохранить в подготовленный каталог")
            expect(save).to_be_enabled()
            page.locator("#цена-подготовки-gengine").fill("21")
            expect(save).to_be_disabled()
            page.get_by_role("button", name="Проверить сопоставление").click()
            expect(save).to_be_enabled()
            page.once("dialog", lambda dialog: dialog.accept())
            with page.expect_response("**/api/suppliers/gengine-staging") as response:
                save.click()
            assert response.value.json()["product"]["quantity"] == 0
            expect(page.locator("#статус-подготовки-gengine")).to_contain_text("Товар сохранён")
            expect(save).to_be_disabled()
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "gengine-staging-20261231"
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("#форма-подготовки-gengine").evaluate("(el) => el.scrollIntoView({block: 'center'})")
                page.screenshot(path=str(folder / "подготовка-товара.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)

def test_listing_bilingual_templates_in_dashboard():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.locator("#товары-черновиков").fill("DEMO-CARD-001")
            page.locator("#исходная-категория-черновика").fill("Steam")
            page.locator("#категория-фп-черновика").fill("demo-fp")
            page.locator("#название-черновика").fill("Русский {name}")
            page.locator("#описание-черновика").fill("Описание {category}")
            page.locator("#название-другого-черновика").fill("English {name}")
            page.locator("#описание-другого-черновика").fill("Description {category}")
            page.locator("#язык-черновика").select_option("en")
            expect(page.locator("#название-черновика")).to_have_value("English {name}")
            expect(page.locator("#описание-другого-черновика")).to_have_value("Описание {category}")
            page.locator("#язык-черновика").select_option("ru")
            expect(page.locator("#название-черновика")).to_have_value("Русский {name}")
            page.locator("#язык-черновика").select_option("en")
            with page.expect_request(lambda request: urlsplit(request.url).path == "/api/listings/preview") as pending:
                page.get_by_role("button", name="Проверить пакет").click()
            item = pending.value.post_data_json["items"][0]
            assert item["language"] == "en"
            assert item["title"] == "English {name}"
            assert item["translations"] == {
                "ru": {"title": "Русский {name}", "description": "Описание {category}"},
                "en": {"title": "English {name}", "description": "Description {category}"},
            }
            row = page.locator("#результат-черновиков li")
            expect(row).to_have_count(1)
            row.locator("summary").click()
            expect(row).to_contain_text("Русский")
            expect(row).to_contain_text("English")
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_asf_plugin_archive_review_requires_explicit_action():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            calls = []
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))

            def archive_response(route):
                request = route.request
                calls.append((request.headers, request.post_data_buffer))
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "название": "ASFEnhance", "версия": "3.0.0.6", "sha256": "a" * 64,
                    "файлов": 1, "каталогов": 1, "распаковано_байт": 18,
                    "лицензия": "AGPL-3.0", "хеш_издателя": True, "источник": "https://example.test/release",
                    "разрешено_исполнение": False,
                }, ensure_ascii=False))

            page.route("**/api/steam/asf-plugin-archive-review", archive_response)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Плагины ASF").click()
            page.get_by_role("button", name="Загрузить профили ASF").click()
            page.locator("#выбор-профиля-плагинов-asf").select_option("demo-primary")
            page.get_by_role("button", name="Сверить проверенные версии").click()
            form = page.locator("#форма-плана-плагина-asf")
            expect(form).to_be_visible()
            form.get_by_label("Плагин", exact=True).select_option("ASFEnhance")
            form.get_by_label("Версия кандидата").fill("3.0.0.6")
            button = form.get_by_role("button", name="Проверить архив без установки")
            expect(button).to_be_disabled()
            form.get_by_label("Локальный ZIP кандидата").set_input_files({
                "name": "candidate.zip", "mimeType": "application/zip", "buffer": b"synthetic zip",
            })
            expect(button).to_be_enabled()
            assert not calls
            button.click()
            output = form.locator("#результат-архива-плагина-asf")
            expect(output).to_contain_text("Установка и извлечение отключены")
            expect(output).to_contain_text("Хеш издателя · зафиксирован")
            assert len(calls) == 1
            headers, body = calls[0]
            assert headers["x-asf-plugin-name"] == "ASFEnhance"
            assert headers["x-asf-plugin-version"] == "3.0.0.6"
            assert headers["content-type"] == "application/zip" and body == b"synthetic zip"
            form.get_by_label("Версия кандидата").fill("99.0.0.0")
            expect(button).to_be_disabled()
            expect(output).to_be_empty()
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)

def test_asf_plugin_backup_dll_hash_review_is_local():
    import hashlib

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            errors, uploads = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: uploads.append(request.url)
                    if request.method == "POST" and "dll" in request.url.lower() else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Плагины ASF").click()
            page.get_by_role("button", name="Загрузить профили ASF").click()
            page.locator("#выбор-профиля-плагинов-asf").select_option("demo-primary")
            page.get_by_role("button", name="Сверить проверенные версии").click()
            form = page.locator("#форма-плана-плагина-asf")
            expect(form).to_be_visible()
            form.get_by_label("Плагин", exact=True).select_option("ASFEnhance")
            current = form.get_by_label("Текущая DLL плагина")
            backup = form.get_by_label("Резервная DLL плагина")
            button = form.get_by_role("button", name="Сверить SHA-256 копии")
            output = form.locator("#результат-сверки-dll-asf")
            def file(name, data):
                return {"name": name, "mimeType": "application/octet-stream", "buffer": data}

            current.set_input_files(file("ASFEnhance.dll", b"test dll"))
            backup.set_input_files(file("other.dll", b"test dll"))
            expect(button).to_be_disabled()
            expect(output).to_contain_text("Выберите DLL указанного плагина")
            backup.set_input_files(file("asfenhance.dll", b"test dll"))
            expect(button).to_be_enabled()
            button.click()
            expect(output).to_contain_text(hashlib.sha256(b"test dll").hexdigest())
            expect(output).to_contain_text("совпадают по размеру и SHA-256")
            expected = form.get_by_label("Ожидаемый SHA-256 установленной DLL")
            expected.fill("bad")
            expect(button).to_be_disabled()
            expected.fill(hashlib.sha256(b"test dll").hexdigest())
            button.click()
            expect(output).to_contain_text("Обе DLL совпадают с ожидаемым SHA-256")
            expected.fill("0" * 64)
            button.click()
            expect(output).to_contain_text("Ожидаемый SHA-256 не совпадает")
            backup.set_input_files(file("ASFEnhance.dll", b"changed"))
            expect(output).to_be_empty()
            button.click()
            expect(output).to_contain_text("Копия не подтверждена")
            form.get_by_label("Плагин", exact=True).select_option("ASFFreeGames")
            expect(output).to_be_empty()
            expect(button).to_be_disabled()
            assert not uploads and not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


@pytest.mark.parametrize("platform,order,lot,expected", [
    ("FunPay", "DEMODIGITAL1", "900004", "Лот остаётся ручной отметкой"),
    ("Playerok", "DEMO-DIGITAL-2", "demo-item-004", "Число продаж остаётся ручной отметкой"),
])
def test_manual_review_marketplace_requires_explicit_click(platform, order, lot, expected):
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            requests = []
            page.on("request", lambda req: requests.append(req.post_data_json)
                    if urlsplit(req.url).path == "/api/orders/digital-review-staging" else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            page.locator("#цифровой-заказ-площадка").select_option(platform)
            page.locator("#цифровой-заказ-id").fill(order)
            page.get_by_text("Отметка ручной сверки", exact=True).click()
            button = page.get_by_role("button", name="Сверить оплату с площадкой")
            expect(button).to_be_disabled()
            page.get_by_role("button", name="Загрузить отметку").click()
            expect(page.locator("#статус-ручной-сверки")).to_contain_text("Отметки нет")
            page.locator("#лот-ручной-сверки").fill(lot)
            page.locator("#продажи-ручной-сверки").fill("2")
            page.locator("#подтверждение-ручной-сверки").check()
            page.get_by_role("button", name="Сохранить отметку").click()
            expect(button).to_be_enabled()
            assert [r["action"] for r in requests] == ["status", "save"]
            button.click()
            expect(page.locator("#статус-площадки-отметки")).to_contain_text(expected)
            expect(page.locator("#статус-площадки-отметки")).to_contain_text("Выдача не разрешена")
            assert [r["action"] for r in requests] == ["status", "save", "marketplace"]
            page.locator("#продажи-ручной-сверки").fill("3")
            expect(button).to_be_disabled()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_catalog_activity_editor_demo_workflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests = []
            page.on("request", lambda req: requests.append(urlsplit(req.url).path))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Каталог").click()
            assert "/api/catalog/activity-editor" not in requests
            page.locator("#активность-товар").fill("DEMO-SUB-005")
            page.locator("#активность-загрузить").click()
            status = page.locator("#активность-результат")
            expect(status).to_contain_text("Отметка отсутствует")
            save = page.locator("#активность-сохранить")
            expect(save).to_be_disabled()
            page.locator("#активность-статус").select_option("active")
            expect(save).to_be_disabled()
            page.locator("#активность-подтверждение").check()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory) / "catalog-activity"
                target.mkdir(parents=True, exist_ok=True)
                page.get_by_role("region", name="Активность товара").screenshot(path=str(target / "editor.png"))
            save.click()
            expect(status).to_contain_text("Локальная отметка сохранена")
            page.locator("#активность-загрузить").click()
            expect(status).to_contain_text("Активен")
            page.locator("#активность-статус").select_option("inactive")
            expect(save).to_be_disabled()
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)



def test_littlefox_staging_demo_quote_and_save():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            actions = []
            page.on("request", lambda request: actions.append(json.loads(request.post_data)["action"])
                    if request.url.endswith("/api/suppliers/staging")
                    and request.method == "POST" and request.post_data else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.get_by_role("button", name="Загрузить настройки и подготовленные товары").click()
            page.locator("#источник-импорта").select_option(label="ДЕМО: LittleFox")
            page.get_by_role("button", name="Прочитать каталог поставщика").click()
            expect(page.locator("#товар-импорта option")).to_have_count(1)
            expect(page.locator("#количество-littlefox")).to_be_visible()
            expect(page.locator("#пакет-импорта-поставщика")).to_be_visible()
            expect(page.locator("#пояснение-пакета-littlefox")).to_be_visible()
            page.locator("#количество-littlefox").fill("5")
            page.locator("#id-импорта").fill("local-lf-42")
            page.locator("#категория-импорта").fill("Ключи")
            page.locator("#цена-импорта").fill("150")
            page.locator("#выдача-импорта").fill("key")
            page.locator("#риск-импорта").fill("manual")
            page.get_by_role("button", name="Проверить сопоставление").click()
            preview = page.locator("#предпросмотр-импорта")
            expect(preview).to_contain_text("Итого у поставщика")
            expect(preview).to_contain_text("550,00")
            expect(preview).to_contain_text("Оптовый порог · от 5")
            expect(preview).to_contain_text("Локальный остаток · 0")
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "catalog-activity"
                folder.mkdir(parents=True, exist_ok=True)
                preview.scroll_into_view_if_needed()
                page.screenshot(path=str(folder / "littlefox-preview.png"))
            save = page.get_by_role("button", name="Сохранить в подготовленный каталог")
            expect(save).to_be_enabled()
            page.locator("#количество-littlefox").fill("6")
            expect(save).to_be_disabled()
            page.get_by_role("button", name="Проверить сопоставление").click()
            expect(preview).to_contain_text("660,00")
            save.click()
            expect(page.locator("#статус-импорта")).to_contain_text("Товар сохранён")
            expect(page.locator("#подготовленные-товары")).to_contain_text("local-lf-42")
            assert "littlefox_preview" in actions and "littlefox_save" in actions
            assert "preview" not in actions and "save" not in actions
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)

def test_financial_full_csv_download_demo():
    import csv
    import io

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Финансы").click()
            button = page.locator("#csv-финансов")
            page.locator("#период-финансов").select_option("7d")
            expect(button).to_be_disabled()
            page.locator("#загрузить-финансы").click()
            expect(button).to_be_enabled()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(directory) / "financial-full-csv"
                folder.mkdir(parents=True, exist_ok=True)
                button.scroll_into_view_if_needed()
                page.screenshot(path=str(folder / "finance-export.png"))
            with page.expect_download() as event:
                button.click()
            download = event.value
            assert download.suggested_filename == "steam-cart-finance-7d.csv"
            contents = Path(download.path()).read_bytes()
            assert contents.startswith(bytes.fromhex("efbbbf"))
            rows = list(csv.reader(io.StringIO(contents.decode("utf-8-sig")), delimiter=";"))
            assert rows[0][0:2] == ["Раздел", "Группа"]
            assert any(row[0] == "Сводка" for row in rows[1:])
            expect(page.locator("#статус-csv-финансов")).to_contain_text("подготовлен")
            page.locator("#период-финансов").select_option("30d")
            expect(button).to_be_disabled()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_littlefox_batch_staging_demo_quote_and_save():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            actions = []
            page.on("request", lambda request: actions.append(json.loads(request.post_data)["action"])
                    if request.url.endswith("/api/suppliers/staging")
                    and request.method == "POST" and request.post_data else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.get_by_role("button", name="Загрузить настройки и подготовленные товары").click()
            page.locator("#источник-импорта").select_option(label="ДЕМО: LittleFox")
            page.get_by_role("button", name="Прочитать каталог поставщика").click()
            page.get_by_text("Пакетная подготовка товаров", exact=True).click()
            page.locator("#товары-пакета-импорта").select_option(["42"])
            row = page.locator(".строка-пакета-импорта").first
            for field, value in (("product_id", "local-batch-lf"), ("category", "Ключи"),
                                 ("sale_price", "150"), ("delivery_method", "Вручную"), ("risk_level", "Низкий")):
                row.locator(f'[data-field="{field}"]').fill(value)
            row.locator("[data-quantity]").fill("5")
            page.get_by_role("button", name="Проверить пакет").click()
            preview = page.locator("#предпросмотр-пакета-импорта")
            expect(preview).to_contain_text("550,00")
            save = page.get_by_role("button", name="Сохранить пакет")
            expect(save).to_be_enabled()
            row.locator("[data-quantity]").fill("6")
            expect(save).to_be_disabled()
            page.get_by_role("button", name="Проверить пакет").click()
            expect(preview).to_contain_text("660,00")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(directory) / "littlefox-batch"
                folder.mkdir(parents=True, exist_ok=True)
                preview.scroll_into_view_if_needed()
                page.screenshot(path=str(folder / "littlefox-batch.png"))
            save.click()
            expect(page.locator("#статус-пакета-импорта")).to_contain_text("Пакет сохранён")
            expect(page.locator("#подготовленные-товары")).to_contain_text("local-batch-lf")
            assert "littlefox_preview_batch" in actions and "littlefox_save_batch" in actions
            assert "preview_batch" not in actions and "save_batch" not in actions
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_admin_period_report_download_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Помощник администратора").click()
            page.locator("#период-помощника").select_option("7d")
            page.locator("#проверить-помощника").click()
            expect(page.locator("#статус-помощника")).to_contain_text("Отчёт сформирован")
            expect(page.locator("#факты-помощника")).to_contain_text("Финансовые записи")
            download_button = page.locator("#скачать-отчёт-помощника")
            expect(download_button).to_be_enabled()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(directory) / "admin-period-report"
                folder.mkdir(parents=True, exist_ok=True)
                download_button.scroll_into_view_if_needed()
                page.screenshot(path=str(folder / "admin-report.png"))
            with page.expect_download() as event:
                download_button.click()
            download = event.value
            assert download.suggested_filename == "steam-cart-admin-7d.txt"
            content = Path(download.path()).read_text(encoding="utf-8-sig")
            assert "Последние 7 дней" in content and "Рекомендации" in content
            page.locator("#период-помощника").select_option("30d")
            expect(download_button).to_be_disabled()
            expect(page.locator("#факты-помощника li")).to_have_count(0)
            page.locator("#текст-вопроса-помощнику").fill("Какая прибыль?")
            page.locator("#вопрос-помощнику button").click()
            expect(page.locator("#статус-вопроса-помощнику")).to_contain_text("Ответ составлен")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)

def test_platform_pricing_comparison_demo(tmp_path):
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests, errors = [], []
            page.on("request", lambda request: requests.append((request.method, urlsplit(request.url).path)))
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            group = page.locator('[data-nav-group="финансы"] .группа-переключатель')
            if group.get_attribute("aria-expanded") == "false":
                group.click()
            navigation_link(page, "Цены").click()
            page.locator("#режим-цены").select_option("competitive")
            page.locator("#целевая-маржа").fill("0.2")
            page.locator("#комиссия-поставщика").fill("2")
            page.locator("#предел-изменения").fill("100")
            page.locator("#комиссия-funpay").fill("0.1")
            page.locator("#комиссия-playerok").fill("0.15")
            page.get_by_role("button", name="Сравнить сценарии площадок").click()
            rows = page.locator("#строки-цен-площадок tr")
            expect(rows).to_have_count(10)
            expect(rows.nth(0)).to_contain_text("FunPay")
            expect(rows.nth(1)).to_contain_text("Playerok")
            expect(rows.nth(0)).to_contain_text("0.1")
            expect(rows.nth(1)).to_contain_text("0.15")
            expect(page.locator("#статус-цен-площадок")).to_contain_text("Расчёт не сохранён")
            assert not errors, errors
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"]) / "platform-pricing"
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("div.card", has=page.locator("#сравнить-цены-площадок")).screenshot(
                    path=str(folder / "comparison.png")
                )
            page.locator("#комиссия-playerok").fill("0.8")
            expect(rows).to_have_count(0)
            page.get_by_role("button", name="Сравнить сценарии площадок").click()
            expect(page.locator("#статус-цен-площадок")).to_contain_text("Сравнение недоступно")
            assert all(method == "GET" for method, _ in requests)
            assert any(path == "/api/platform-pricing-preview" for _, path in requests)
            page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_buyer_details_editor_demo_workflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors, actions = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: actions.append(json.loads(request.post_data)["действие"])
                    if request.url.endswith("/api/catalog/buyer-details-editor")
                    and request.method == "POST" and request.post_data else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Каталог").click()
            assert not actions
            page.locator("#сведения-товар").fill("DEMO-SUB-005")
            page.locator("#сведения-загрузить").click()
            status = page.locator("#сведения-статус")
            expect(status).to_contain_text("Локальные сведения загружены")
            save = page.locator("#сведения-сохранить")
            confirm = page.locator("#сведения-подтверждение")
            description = page.locator('[data-detail="description_ru"]')
            expect(save).to_be_disabled()
            description.fill("Демонстрационное описание")
            expect(save).to_be_disabled()
            confirm.check()
            expect(save).to_be_enabled()
            page.locator('[data-detail="region_en"]').fill("EU")
            expect(confirm).not_to_be_checked()
            expect(save).to_be_disabled()
            confirm.check()
            save.click()
            expect(status).to_contain_text("Сохранено")
            page.locator("#сведения-загрузить").click()
            expect(description).to_have_value("Демонстрационное описание")
            expect(page.locator('[data-detail="region_en"]')).to_have_value("EU")
            assert actions == ["read", "save", "read"]
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory) / "buyer-details"
                target.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1440, "height": 1250})
                page.locator('[data-detail="description_ru"]').fill("ДЕМО: подписка на один месяц.")
                page.locator('[data-detail="description_en"]').fill("DEMO: one-month subscription.")
                page.locator('[data-detail="activation_ru"]').fill("ДЕМО: инструкция выдаётся оператором.")
                page.locator('[data-detail="activation_en"]').fill("DEMO: the operator provides instructions.")
                page.locator('[data-detail="warranty_ru"]').fill("ДЕМО: условия уточняются у продавца.")
                page.locator('[data-detail="warranty_en"]').fill("DEMO: ask the seller for terms.")
                page.locator('[data-detail="region_ru"]').fill("ДЕМО: регион не указан.")
                page.locator('[data-detail="region_en"]').fill("DEMO: region not specified.")
                confirm.check()
                save.click()
                expect(status).to_contain_text("Сохранено")
                page.evaluate("""() => {
                  const card = document.querySelector('#заголовок-сведений-товара');
                  window.scrollBy(0, card.getBoundingClientRect().top - 95);
                }""")
                page.screenshot(path=str(target / "editor.png"))
            assert not errors, errors
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_manual_digital_stock_demo_workflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            actions, errors = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: actions.append(json.loads(request.post_data)["действие"])
                    if request.url.endswith("/api/warehouse/manual-digital-import")
                    and request.method == "POST" and request.post_data else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Склад").click()
            assert not actions
            page.locator("#загрузить-товары-импорта").click()
            status = page.locator("#статус-импорта-склада")
            expect(status).to_contain_text("Выберите товар")
            page.locator("#товар-импорта-склада").select_option("DEMO-KEY-004")
            page.locator("#партия-импорта-склада").fill("demo-batch-001")
            keys = page.locator("#ключи-импорта-склада")
            keys.fill("DEMO-KEY-SECRET")
            confirm = page.locator("#подтверждение-импорта-склада")
            save = page.locator("#сохранить-импорт-склада")
            expect(save).to_be_disabled()
            confirm.check()
            expect(save).to_be_enabled()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory) / "manual-stock"
                target.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1440, "height": 1050})
                page.locator("#форма-импорта-склада").evaluate(
                    "el => el.parentElement.scrollIntoView({block:'center'})"
                )
                page.screenshot(path=str(target / "form.png"))
            save.click()
            expect(keys).to_have_value("")
            expect(status).to_contain_text("Зачислено единиц: 1")
            expect(status).not_to_contain_text("DEMO-KEY-SECRET")
            expect(save).to_be_disabled()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                page.screenshot(path=str(Path(directory) / "manual-stock" / "saved.png"))
            page.locator("#показать-остатки-склада").click()
            expect(page.locator("#строки-остатков-склада")).to_contain_text("DEMO-KEY-004")
            page.locator("#проверить-уникальность-склада").click()
            expect(page.locator("#статус-уникальности-склада")).to_contain_text("повторов: 0")
            expect(page.locator("#статус-уникальности-склада")).to_contain_text("единиц: 1")
            expect(page.locator("#статус-уникальности-склада")).not_to_contain_text("DEMO-KEY-SECRET")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory) / "stock-uniqueness"
                target.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1440, "height": 1050})
                page.locator("#статус-уникальности-склада").evaluate(
                    "el => el.scrollIntoView({block:'center'})"
                )
                page.screenshot(path=str(target / "stock-uniqueness.png"))
            assert actions == ["list", "apply", "audit"]
            assert not errors, errors
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_catalog_product_editor_demo_workflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 1050})
            errors, actions, submitted = [], [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: (actions.append(json.loads(request.post_data)["действие"]),
                                                  submitted.append(json.loads(request.post_data)))
                    if request.url.endswith("/api/catalog/product-editor")
                    and request.method == "POST" and request.post_data else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Каталог").click()
            assert not actions
            page.locator("#товар-обновить-список").click()
            status = page.locator("#товар-редактор-статус")
            expect(status).to_contain_text("Список товаров загружен")
            hint = page.locator("#товар-создание .подсказка-цены").bounding_box()
            label = page.locator('#товар-создание label').first.bounding_box()
            assert hint and label and hint["width"] > 1.8 * label["width"]
            fields = {"product_id":"DEMO-NEW-001", "name":"Демонстрационный товар", "category":"Подписки",
                      "purchase_price":"12,34", "sale_price":"20,50", "currency":"RUB"}
            for key, value in fields.items():
                page.locator(f'[data-product="{key}"]').fill(value)
            confirm = page.locator("#товар-создание-подтверждение")
            create = page.locator("#товар-создать")
            expect(create).to_be_disabled()
            confirm.check()
            expect(create).to_be_enabled()
            page.locator('[data-product="purchase_price"]').fill("12,3,4")
            confirm.check()
            create.click()
            expect(status).to_contain_text("Введите цену")
            assert actions == ["status"]
            page.locator('[data-product="purchase_price"]').fill("12,34")
            confirm.check()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory) / "catalog-editor"
                target.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1440, "height": 1250})
                page.evaluate("""() => {
                  const card = document.querySelector('#заголовок-редактора-каталога');
                  window.scrollBy(0, card.getBoundingClientRect().top - 95);
                }""")
                page.screenshot(path=str(target / "editor.png"))
            create.click()
            expect(status).to_contain_text("Неактивный товар создан")
            assert submitted[-2]["поля"]["purchase_price"] == "12.34"
            assert submitted[-2]["поля"]["sale_price"] == "20.50"
            expect(page.locator("#товар-выбор")).to_have_value("DEMO-NEW-001")
            expect(page.locator('#товар-выбор option:checked')).to_have_text("Демонстрационный товар · Подписки")
            page.locator("#товар-загрузить").click()
            expect(status).to_contain_text("Товар загружен")
            page.locator("#товар-имя").fill("Изменённый товар")
            save = page.locator("#товар-сохранить")
            edit_confirm = page.locator("#товар-правка-подтверждение")
            expect(save).to_be_disabled()
            edit_confirm.check()
            page.locator("#товар-категория").fill("Ключи")
            expect(edit_confirm).not_to_be_checked()
            edit_confirm.check()
            save.click()
            expect(status).to_contain_text("Название и категория сохранены")
            expect(page.locator("#товар-имя")).to_have_value("Изменённый товар")
            assert actions == ["status", "create", "status", "read", "update", "status"]
            assert not errors, errors
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_catalog_draft_details_demo_workflow():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 1050})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Каталог").click()
            page.locator("#товар-обновить-список").click()
            status = page.locator("#товар-редактор-статус")
            expect(status).to_contain_text("Список товаров загружен")
            fields = {"product_id":"DEMO-DRAFT-001", "name":"Тестовый черновик", "category":"Подписки",
                      "purchase_price":"12.34", "sale_price":"20.50", "currency":"RUB"}
            for key, value in fields.items():
                page.locator(f'[data-product="{key}"]').fill(value)
            page.locator("#товар-создание-подтверждение").check()
            page.locator("#товар-создать").click()
            expect(status).to_contain_text("Неактивный товар создан")
            page.locator("#товар-загрузить").click()
            expect(status).to_contain_text("Товар загружен")
            save = page.locator("#товар-черновик-сохранить")
            confirm = page.locator("#товар-черновик-подтверждение")
            price = page.locator('[data-draft="sale_price"]')
            expect(price).to_have_value("20.50")
            expect(save).to_be_disabled()
            price.fill("20,50")
            confirm.check()
            expect(save).to_be_disabled()
            price.fill("25,0,0")
            confirm.check()
            save.click()
            expect(status).to_contain_text("Введите цену")
            price.fill("25,00")
            confirm.check()
            expect(save).to_be_enabled()
            page.locator('[data-draft="risk_level"]').select_option("medium")
            expect(confirm).not_to_be_checked()
            confirm.check()
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory) / "catalog-draft"
                target.mkdir(parents=True, exist_ok=True)
                page.locator("#товар-черновик").scroll_into_view_if_needed()
                page.screenshot(path=str(target / "editor.png"))
            save.click()
            expect(status).to_contain_text("Параметры локального черновика сохранены")
            expect(price).to_have_value("25.00")
            expect(save).to_be_disabled()
            # Изменение из другой вкладки делает текущий снимок устаревшим.
            page2 = browser.new_page()
            page2.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page2, "Каталог").click()
            page2.locator("#товар-обновить-список").click()
            expect(page2.locator("#товар-редактор-статус")).to_contain_text("Список товаров загружен")
            page2.locator("#товар-выбор").select_option("DEMO-DRAFT-001")
            page2.locator("#товар-загрузить").click()
            expect(page2.locator("#товар-редактор-статус")).to_contain_text("Товар загружен")
            page2.locator('[data-draft="sale_price"]').fill("27.00")
            page2.locator("#товар-черновик-подтверждение").check()
            page2.locator("#товар-черновик-сохранить").click()
            expect(page2.locator("#товар-редактор-статус")).to_contain_text("Параметры локального черновика сохранены")
            price.fill("26.00")
            confirm.check()
            save.click()
            expect(status).to_contain_text("Каталог изменился")
            expect(save).to_be_disabled()
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_finance_currency_selection_and_csv(tmp_path):
    base = {"confirmed": True, "cost": "4", "commission": "1", "refunds": "0",
            "expenses": "0", "product": "Тест", "occurred_at": "2026-01-01T10:00:00Z"}
    records = [{**base, "currency": "RUB", "revenue": "10"},
               {**base, "currency": "USD", "revenue": "20"}]
    (tmp_path / "financial_records.json").write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    token = "financial-currency-browser-token-0123456789-abcdef"
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=token)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            errors, requests = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: requests.append(request.url))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.locator("#форма-доступа button[type=submit]").click()
            expect(page.locator("nav")).to_be_visible()
            page.locator("#форма-доступа").evaluate("element => element.open = false")
            group = page.locator('[data-nav-group="финансы"] .группа-переключатель')
            if group.get_attribute("aria-expanded") == "false":
                group.click()
            navigation_link(page, "Финансы").click()
            page.locator("#загрузить-финансы").click()
            currency = page.locator("#валюта-финансов")
            status = page.locator("#статус-финансов")
            expect(currency.locator("option")).to_have_count(3)
            expect(page.locator("#строки-финансов tr")).to_have_count(0)
            currency.select_option("USD")
            expect(status).to_contain_text("Валюта изменена")
            expect(page.locator("#csv-финансов")).to_be_disabled()
            page.locator("#загрузить-финансы").click()
            expect(status).to_contain_text("Отчёт загружен")
            expect(page.locator("#строки-финансов")).to_contain_text("Доллар США ($)")
            expect(page.locator("#строки-финансов")).to_contain_text("20")
            assert any("/api/finance?currency=USD" in url for url in requests)
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.set_viewport_size({"width": 1440, "height": 1800})
                page.evaluate("window.scrollTo(0, 0)")
                page.screenshot(path=str(target / "finance-currencies.png"))
                page.set_viewport_size({"width": 1440, "height": 1000})
            with page.expect_download() as downloaded:
                page.locator("#csv-финансов").click()
            download = downloaded.value
            assert download.suggested_filename == "steam-cart-finance-all-USD.csv"
            contents = Path(download.path()).read_text(encoding="utf-8-sig")
            assert "USD" in contents and "RUB" not in contents
            assert any("/api/finance/export.csv?period=all&currency=USD" in url for url in requests)
            currency.select_option("RUB")
            expect(page.locator("#строки-финансов tr")).to_have_count(0)
            page.locator("#загрузить-финансы").click()
            expect(status).to_contain_text("Отчёт загружен")
            expect(page.locator("#строки-финансов")).to_contain_text("Российский рубль (₽)")
            expect(currency).to_have_value("RUB")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_demo_pricing_rules_editor_applies_scoped_rules():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            for width in (1440, 390):
                page = browser.new_page(viewport={"width": width, "height": 900})
                errors, writes = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("request", lambda request: writes.append(request.post_data_json)
                        if request.method == "POST" and request.url.endswith("/api/pricing-rules") else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                if width <= 700:
                    page.locator("#выбор-группы-навигации").select_option(label="Финансы")
                else:
                    group = page.locator('[data-nav-group="финансы"] .группа-переключатель')
                    if group.get_attribute("aria-expanded") == "false":
                        group.click()
                navigation_link(page, "Цены").click()
                page.locator("#панель-правил-цен summary").click()
                expect(page.locator("#статус-правил-цен")).to_contain_text("Правил загружено")
                assert not writes
                page.locator("#область-правила-цен").select_option("category")
                page.locator("#ключ-правила-цен").fill("Игры")
                page.locator("#валюта-правила-цен").select_option("RUB")
                for identity, value in (("маржа-правила-цен", "0.2"), ("поставщик-правила-цен", "0"),
                                        ("прибыль-правила-цен", "1"), ("funpay-правила-цен", "0.1"),
                                        ("playerok-правила-цен", "0.15"), ("предел-правила-цен", "100")):
                    page.locator("#" + identity).fill(value)
                page.get_by_role("button", name="Сохранить локальное правило").click()
                expect(page.locator("#статус-правил-цен")).to_contain_text("сохранено")
                assert len(writes) == 1 and writes[0]["confirm"] is True
                assert writes[0]["rule"]["scope"] == "category"
                assert writes[0]["rule"]["min_profit"] == "1"
                expect(page.locator("#ключ-правила-цен")).to_have_attribute("readonly", "")
                page.locator("#список-правил-цен").select_option("")
                page.locator("#область-правила-цен").select_option("product")
                page.locator("#ключ-правила-цен").fill("DEMO-KEY-003")
                page.locator("#валюта-правила-цен").select_option("*")
                for identity, value in (("маржа-правила-цен", "0.3"), ("поставщик-правила-цен", "0"),
                                        ("прибыль-правила-цен", "0"), ("funpay-правила-цен", "0.1"),
                                        ("playerok-правила-цен", "0.15"), ("предел-правила-цен", "100")):
                    page.locator("#" + identity).fill(value)
                page.get_by_role("button", name="Сохранить локальное правило").click()
                expect(page.locator("#статус-правил-цен")).to_contain_text("сохранено")
                assert len(writes) == 2 and writes[1]["rule"]["scope"] == "product"
                page.locator("#режим-цены").select_option("safe")
                for identity, value in (("целевая-маржа", "0.2"), ("комиссия-поставщика", "0"),
                                        ("предел-изменения", "100"), ("комиссия-funpay", "0.1"),
                                        ("комиссия-playerok", "0.15")):
                    page.locator("#" + identity).fill(value)
                page.get_by_role("button", name="Сравнить сценарии площадок").click()
                rows = page.locator("#строки-цен-площадок tr")
                expect(rows).to_have_count(10)
                expect(page.locator("#строки-цен-площадок")).to_contain_text("Правило товара: DEMO-KEY-003")
                expect(page.locator("#строки-цен-площадок")).to_contain_text("Правило категории: Игры")
                screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
                if screenshot_root and width == 1440:
                    directory = Path(screenshot_root)
                    directory.mkdir(parents=True, exist_ok=True)
                    page.locator("#панель-правил-цен").evaluate(
                        "element => window.scrollBy(0, element.closest('section').getBoundingClientRect().top - 92)")
                    page.evaluate("document.activeElement?.blur()")
                    page.screenshot(path=str(directory / "pricing-rules.png"))
                page.once("dialog", lambda dialog: dialog.accept())
                page.get_by_role("button", name="Удалить выбранное правило").click()
                expect(page.locator("#статус-правил-цен")).to_contain_text("удалено")
                expect(rows).to_have_count(0)
                page.locator("#список-правил-цен").select_option(index=1)
                page.once("dialog", lambda dialog: dialog.accept())
                page.get_by_role("button", name="Удалить выбранное правило").click()
                expect(page.locator("#статус-правил-цен")).to_contain_text("удалено")
                assert len(writes) == 4 and not errors
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_shop_playground_demo_replay():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 1600})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Тестовый магазин").click()
            help_panel = page.locator("#справка-песочницы")
            assert not help_panel.evaluate("element => element.open")
            help_panel.locator("summary").click()
            expect(help_panel).to_contain_text("Сбой обновления проверяет откат")
            assert help_panel.evaluate("element => element.open")
            help_panel.locator("summary").click()
            status = page.locator("#статус-песочницы")
            stock = page.locator("#склад-песочницы")
            select = page.locator("#действие-песочницы")
            add = page.locator("#добавить-действие-песочницы")
            for index, (action, quantity) in enumerate((
                ("stock", 3), ("order", 2), ("pay", None), ("process", None), ("process", None),
                ("repeat", None), ("process", None),
            ), 1):
                select.select_option(action)
                if quantity is not None:
                    page.locator("#количество-песочницы").fill(str(quantity))
                add.click()
                expect(status).to_contain_text("Действий в сценарии: " + str(index))
            expect(stock).to_contain_text("использовано: 2")
            expect(stock).to_contain_text("Доступно: 1")
            expect(page.locator("#заказы-песочницы")).to_contain_text("Выдан")
            select.select_option("api_error")
            expect(page.locator("#номер-песочницы-поле")).to_be_hidden()
            add.click()
            expect(status).to_contain_text("Действий в сценарии: 8")
            expect(page.locator("#шаги-песочницы li").last).to_contain_text("ошибка API площадки")
            page.locator("#отменить-действие-песочницы").click()
            expect(status).to_contain_text("Действий в сценарии: 7")
            for index, (action, message) in enumerate((("backup", "копия"), ("update_failure", "обновления"),
                                                       ("restore", "восстановлены")), 8):
                select.select_option(action)
                expect(page.locator("#площадка-песочницы-поле")).to_be_hidden()
                expect(page.locator("#номер-песочницы-поле")).to_be_hidden()
                add.click()
                expect(status).to_contain_text("Действий в сценарии: " + str(index))
                expect(page.locator("#шаги-песочницы li").last).to_contain_text(message)
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.locator("#песочница-магазина").screenshot(path=str(target / "shop-playground.png"))
            page.locator("#отменить-действие-песочницы").click()
            expect(status).to_contain_text("Действий в сценарии: 9")
            page.locator("#сбросить-песочницу").click()
            expect(status).to_contain_text("Действий в сценарии: 0")
            expect(stock).to_contain_text("Доступно: 0")
            for index, action in enumerate(("stock", "order", "process", "payment_fail", "process", "pay", "process"), 1):
                select.select_option(action)
                if action in ("stock", "order"):
                    page.locator("#количество-песочницы").fill("1")
                add.click()
                expect(status).to_contain_text("Действий в сценарии: " + str(index))
                if index == 5:
                    expect(page.locator("#шаги-песочницы li").last).to_contain_text("Оплата не прошла")
            expect(stock).to_contain_text("использовано: 1")
            expect(page.locator("#заказы-песочницы")).to_contain_text("Выдан")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                page.locator("#песочница-магазина").screenshot(path=str(Path(directory) / "payment-retry.png"))
            page.locator("#сбросить-песочницу").click()
            expect(status).to_contain_text("Действий в сценарии: 0")
            for index, action in enumerate(("supplier_timeout", "supplier_compare", "supplier_recover", "supplier_compare"), 1):
                select.select_option(action)
                if action == "supplier_timeout" or action == "supplier_recover":
                    expect(page.locator("#поставщик-песочницы-поле")).to_be_visible()
                    page.locator("#поставщик-песочницы").select_option("A")
                add.click()
                expect(status).to_contain_text("Действий в сценарии: " + str(index))
                if index == 2:
                    expect(page.locator("#поставщики-песочницы")).to_contain_text("Таймаут каталога")
            expect(page.locator("#поставщики-песочницы tr")).to_have_count(2)
            expect(page.locator("#поставщики-песочницы")).to_contain_text("63,00")
            expect(page.locator("#поставщики-песочницы")).to_contain_text("Рекомендация DRY RUN")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                page.locator("#песочница-магазина").screenshot(path=str(Path(directory) / "supplier-comparison.png"))
            page.locator("#сбросить-песочницу").click()
            expect(status).to_contain_text("Действий в сценарии: 0")
            for index, action in enumerate(("stock", "order", "process", "pay", "unknown", "process",
                                            "reconcile_delivered"), 1):
                select.select_option(action)
                if action in ("stock", "order"):
                    page.locator("#количество-песочницы").fill("1")
                add.click()
                expect(status).to_contain_text("Действий в сценарии: " + str(index))
            expect(stock).to_contain_text("использовано: 1")
            expect(page.locator("#шаги-песочницы li").last).to_contain_text("подтверждена без повторной отправки")
            page.get_by_text("Сохранить или загрузить сценарий").click()
            page.locator("#выгрузить-сценарий-песочницы").click()
            exchange = page.locator("#текст-сценария-песочницы")
            saved = exchange.input_value()
            assert json.loads(saved)["version"] == 1
            assert len(json.loads(saved)["actions"]) == 7
            page.locator("#сбросить-песочницу").click()
            expect(status).to_contain_text("Действий в сценарии: 0")
            page.locator("#загрузить-сценарий-песочницы").click()
            expect(page.locator("#статус-обмена-сценарием")).to_contain_text("проверен и загружен")
            expect(stock).to_contain_text("использовано: 1")
            exchange.fill('{"version":2,"actions":[]}')
            page.locator("#загрузить-сценарий-песочницы").click()
            expect(page.locator("#статус-обмена-сценарием")).to_contain_text("Неверный формат")
            exchange.fill('{"version":1,"actions":[{"type":"external"}]}')
            page.locator("#загрузить-сценарий-песочницы").click()
            expect(page.locator("#статус-обмена-сценарием")).to_contain_text("Сценарий отклонён")
            expect(status).to_contain_text("Действий в сценарии: 7")
            expect(stock).to_contain_text("использовано: 1")
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_local_steam_legacy_labels_require_explicit_source_and_fresh_snapshot(tmp_path, monkeypatch):
    import dashboard_local

    monkeypatch.setattr(dashboard_local, "get_asf_ipc_scope", lambda _: "not-configured")
    config = tmp_path / "steam_accounts.json"
    config.write_text(json.dumps({"active": "new", "accounts": {"new": {
        "display_name": "Новый профиль", "steam_id": "76561198000000001", "asf_bot": "new-bot",
    }}}), encoding="utf-8")
    config_before = config.read_bytes()
    metadata = tmp_path / "steam_account_metadata.json"
    original = json.dumps({"version": 1, "accounts": {
        "old": {"группа": "Склад", "роль": "Фарм"},
        "other": {"группа": "Архив", "роль": ""},
    }}, ensure_ascii=False).encode("utf-8")
    metadata.write_bytes(original)
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 1050})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#загрузить-профили-steam").click()
            source = page.locator("#источник-старых-меток-steam")
            prepare = page.locator("#подготовить-старые-метки-steam")
            group = page.locator("#группа-профиля-steam")
            save = page.locator("#сохранить-метки-профиля-steam")
            status = page.locator("#статус-меток-профиля-steam")
            expect(source).to_be_visible()
            expect(prepare).to_be_disabled()
            expect(group).to_have_value("")
            assert metadata.read_bytes() == original
            source.select_option("old")
            prepare.click()
            expect(group).to_have_value("Склад")
            source.select_option("other")
            expect(group).to_have_value("")
            source.select_option("old")
            prepare.click()
            expect(group).to_have_value("Склад")
            assert metadata.read_bytes() == original
            changed = original.replace("Склад".encode(), "Новый склад".encode())
            metadata.write_bytes(changed)
            with page.expect_response("**/api/steam/account-metadata") as response:
                save.click()
            assert response.value.status == 412
            expect(status).to_contain_text("Правка отклонена")
            assert metadata.read_bytes() == changed
            source.select_option("old")
            prepare.click()
            expect(group).to_have_value("Новый склад")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory) / "steam-legacy-labels"
                target.mkdir(parents=True, exist_ok=True)
                page.locator("#форма-меток-профиля-steam").evaluate(
                    "el => el.scrollIntoView({block:'center'})"
                )
                page.screenshot(path=str(target / "legacy-labels.png"))
            with page.expect_response("**/api/steam/account-metadata") as response:
                save.click()
            assert response.value.status == 200
            expect(status).to_contain_text("сохранены локально")
            document = json.loads(metadata.read_text(encoding="utf-8"))
            assert document["legacy"] == {"other": {"группа": "Архив", "роль": ""}}
            assert list(document["accounts"].values())[0]["steam_id"] == "76561198000000001"
            assert metadata.with_name(metadata.name + ".v1-backup").read_bytes() == changed
            assert config.read_bytes() == config_before
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

def test_local_ai_settings_can_be_saved_and_disabled_in_panel(tmp_path, monkeypatch):
    monkeypatch.delenv("STEAM_CART_LOCAL_AI_MODEL", raising=False)
    (tmp_path / "bot.py").touch()
    server, token = создать_локальный_сервер(tmp_path, порт=0, каталог_проекта=tmp_path)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            navigation_link(page, "Помощник администратора").click()
            expect(page.locator("#статус-настроек-ии")).to_contain_text("отключена")
            page.locator("#модель-ии").fill("qwen3:8b")
            page.locator("#настройки-ии [type=submit]").click()
            expect(page.locator("#статус-настроек-ии")).to_contain_text("сохранена")
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("section", has=page.locator("#заголовок-настройки-ии")).last.screenshot(
                    path=str(folder / "локальная-модель.png"))
            page.locator("#загрузить-настройки-ии").click()
            expect(page.locator("#модель-ии")).to_have_value("qwen3:8b")
            page.locator("#отключить-ии").click()
            expect(page.locator("#статус-настроек-ии")).to_contain_text("отключена")
            assert errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)

def test_finance_delivery_reconciliation_demo_is_read_only():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests, errors = [], []
            page.on("request", lambda req: requests.append(req.method))
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Финансы").click()
            status = page.locator("#статус-финансовой-сверки")
            expect(status).to_contain_text("ещё не выполнена")
            page.get_by_role("button", name="Сверить выдачи").click()
            expect(status).to_contain_text("Сверка завершена")
            expect(page.locator("#результат-финансовой-сверки")).to_contain_text("Без финансовой записи")
            assert all(method == "GET" for method in requests) and not errors
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("section", has=page.locator("#заголовок-финансовой-сверки")).last.screenshot(
                    path=str(folder / "финансовая-сверка.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_asf_full_backup_comparison_is_explicit(monkeypatch):
    import hashlib
    import io
    import zipfile
    from services.asf_plugin_update_plan import _CANDIDATES

    def archive(content):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr("plugin/main.dll", b"main")
            z.writestr("plugin/dependency.dll", content)
        return data.getvalue()

    reference = archive(b"dependency")
    key = ("asfenhance", "3.0.0.6")
    monkeypatch.setitem(_CANDIDATES, key, dict(_CANDIDATES[key], sha256=hashlib.sha256(reference).hexdigest()))
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            requests, errors = [], []
            page.on("request", lambda req: requests.append(req.url) if "asf-plugin-bundle-review" in req.url else None)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Плагины ASF").click()
            page.get_by_role("button", name="Загрузить профили ASF").click()
            page.locator("#выбор-профиля-плагинов-asf").select_option("demo-primary")
            page.get_by_role("button", name="Сверить проверенные версии").click()
            form = page.locator("#форма-плана-плагина-asf")
            form.get_by_label("Плагин", exact=True).select_option("ASFEnhance")
            form.get_by_label("Версия кандидата").fill("3.0.0.6")
            def file(data):
                return {"name": "plugin.zip", "mimeType": "application/zip", "buffer": data}
            form.get_by_label("Локальный ZIP кандидата").set_input_files(file(reference))
            form.get_by_label("Резервный ZIP плагина").set_input_files(file(archive(b"dependency")))
            button = form.get_by_role("button", name="Сверить состав и содержимое")
            output = form.locator("#результат-сверки-архивов-asf")
            expect(button).to_be_enabled()
            assert not requests
            button.click()
            expect(output).to_contain_text("Содержимое совпадает")
            assert len(requests) == 1
            rollback = form.get_by_role("button", name="Проверить восстановление")
            rehearsal = form.locator("#результат-репетиции-asf")
            expect(rollback).to_be_enabled()
            rollback.click()
            expect(rehearsal).to_contain_text("демо в памяти")
            expect(rehearsal).to_contain_text("Файлов: 2")
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("#проверка-комплекта-asf").screenshot(path=str(folder / "asf-rollback-rehearsal.png"))
            form.get_by_label("Резервный ZIP плагина").set_input_files(file(archive(b"changed")))
            expect(rollback).to_be_disabled()
            expect(rehearsal).to_be_empty()
            expect(output).to_be_empty()
            button.click()
            expect(output).to_contain_text("Изменены: 1")
            expect(rollback).to_be_disabled()
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("#проверка-комплекта-asf").screenshot(path=str(folder / "asf-backup-comparison.png"))
            form.get_by_label("Версия кандидата").fill("99.0.0.0")
            expect(button).to_be_disabled()
            expect(output).to_be_empty()
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_supplier_catalog_report_reads_demo_catalogs():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.locator("#количество-отчёта-поставщиков").fill("3")
            page.get_by_role("button", name="Рассчитать по каталогам поставщиков").click()
            expect(page.locator("#строки-отчёта-поставщиков tr")).to_have_count(2)
            expect(page.locator("#строки-отчёта-поставщиков")).to_contain_text("Рекомендация DRY RUN")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_funpay_steam_link_requires_preview_and_only_changes_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Заказы").click()
            number = page.locator("#номер-связи-funpay-steam")
            preview = page.get_by_role("button", name="Проверить связь резерва")
            apply = page.get_by_role("button", name="Подтвердить связь с ядром")
            status = page.locator("#статус-связи-funpay-steam")
            expect(apply).to_be_disabled()
            number.fill("DEMOFP01")
            preview.click()
            expect(status).to_contain_text("План подтверждён")
            expect(apply).to_be_enabled()
            number.fill("UNKNOWN1")
            expect(apply).to_be_disabled()
            number.fill("DEMOFP01")
            preview.click()
            expect(apply).to_be_enabled()
            apply.click()
            expect(status).to_contain_text("Резерв связан")
            expect(apply).to_be_disabled()
            preview.click()
            expect(status).to_contain_text("Резерв связан")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_steam_stock_import_requires_preview_and_only_changes_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Инвентарь Steam").click()
            preview = page.get_by_role("button", name="Проверить план импорта")
            apply = page.get_by_role("button", name="Подтвердить локальный импорт")
            status = page.locator("#статус-импорта-склада-steam")
            expect(apply).to_be_disabled()
            preview.click()
            expect(status).to_contain_text("новых: 2")
            expect(status).to_contain_text("исключено: 1")
            expect(apply).to_be_enabled()
            apply.click()
            expect(status).to_contain_text("импорт завершён")
            expect(apply).to_be_disabled()
            preview.click()
            expect(status).to_contain_text("новых: 0")
            expect(apply).to_be_disabled()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_supplier_mapping_catalog_selection_only_fills_form():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            writes = []
            page.on("request", lambda request: writes.append(request.url)
                    if request.method == "POST" else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.get_by_text("Настроить сопоставления товаров", exact=True).click()
            expect(page.locator("#список-сопоставлений li")).to_have_count(2)
            search = page.get_by_label("Поиск товара в каталоге")
            search.fill("DEMO-CARD-001")
            page.get_by_role("button", name="Найти товары").click()
            product = page.locator("#товар-сопоставления")
            expect(product.locator("option")).to_have_count(2)
            product.select_option(index=1)
            page.get_by_role("button", name="Подставить в форму").click()
            expect(page.get_by_label("ID сравниваемого товара")).to_have_value("DEMO-CARD-001")
            expect(page.get_by_label("Цена продажи для расчёта")).to_have_value("100.00")
            expect(page.get_by_label("Валюта продажи")).to_have_value("RUB")
            expect(page.locator("#список-сопоставлений li")).to_have_count(2)
            search.fill("нет такого товара")
            expect(page.get_by_role("button", name="Подставить в форму")).to_be_disabled()
            page.get_by_role("button", name="Найти товары").click()
            expect(page.locator("#статус-товаров-сопоставления")).to_contain_text("не найдены")
            def catalog_page(route):
                from urllib.parse import parse_qs
                offset = int(parse_qs(urlsplit(route.request.url).query)["offset"][0])
                products = [{"товар_id": f"TEST-{i}", "название": f"Товар {i}",
                             "цена_продажи": "10", "валюта": "RUB"}
                            for i in range(offset, min(offset + 25, 26))]
                route.fulfill(json={"товары": products, "всего": 26})
            page.route("**/api/catalog?*", catalog_page)
            search.fill("TEST")
            page.get_by_role("button", name="Найти товары").click()
            expect(page.locator("#статус-товаров-сопоставления")).to_contain_text("1–25 из 26")
            page.get_by_role("button", name="Следующая страница").click()
            expect(page.locator("#статус-товаров-сопоставления")).to_contain_text("26–26 из 26")
            page.get_by_role("button", name="Предыдущая страница").click()
            expect(page.locator("#статус-товаров-сопоставления")).to_contain_text("1–25 из 26")
            assert not writes
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_supplier_mapping_editor_saves_only_demo_settings():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.get_by_text("Настроить сопоставления товаров", exact=True).click()
            expect(page.locator("#список-сопоставлений li")).to_have_count(2)
            page.locator("#список-сопоставлений li").first.get_by_role("button", name="Изменить").click()
            page.get_by_label("Риск (0–1)").fill("0.04")
            page.get_by_role("button", name="Применить к списку").click()
            page.get_by_role("button", name="Сохранить сопоставления").click()
            expect(page.locator("#статус-сопоставлений")).to_contain_text("сохранены")
            page.get_by_role("button", name="Рассчитать по каталогам поставщиков").click()
            expect(page.locator("#строки-отчёта-поставщиков")).to_contain_text("4 %")
            page.locator("#список-сопоставлений li").last.get_by_role("button", name="Изменить").click()
            page.get_by_label("ID сравниваемого товара").fill("demo-second")
            page.get_by_label("Цена продажи для расчёта").fill("200")
            page.get_by_role("button", name="Применить к списку").click()
            page.get_by_role("button", name="Сохранить сопоставления").click()
            expect(page.locator("#статус-сопоставлений")).to_contain_text("сохранены")
            page.get_by_role("button", name="Рассчитать по каталогам поставщиков").click()
            group = page.locator("#товар-отчёта-поставщиков")
            expect(group).to_be_visible()
            group.select_option(label="demo-second")
            expect(page.locator("#строки-отчёта-поставщиков tr")).to_have_count(1)
            expect(page.locator("#статус-отчёта-поставщиков")).to_contain_text("200")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_funpay_attestation_is_explicit_in_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "FunPay").click()
            page.get_by_role("button", name="Загрузить аттестации").click()
            form = page.locator("#форма-аттестации-funpay")
            expect(form).to_be_visible()
            form.locator("[name=order]").fill("ABCD")
            form.locator("[name=seller]").fill("42")
            form.locator("[name=lot]").fill("456")
            form.locator("[name=quantity]").fill("2")
            form.locator("[name=reference]").fill("review-123")
            form.locator("[name=confirm]").check()
            form.get_by_role("button", name="Записать аттестацию").click()
            expect(page.locator("#статус-аттестаций-funpay")).to_contain_text("записана")
            expect(page.locator("#список-аттестаций-funpay")).to_contain_text("Подтверждена оператором")
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Отозвать", exact=True).click()
            expect(page.locator("#статус-аттестаций-funpay")).to_contain_text("отозвана")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_funpay_attestation_review_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "FunPay").click()
            review = page.locator("#проверка-аттестации-funpay")
            status = page.locator("#результат-проверки-аттестации-funpay")
            review.locator("[name=order]").fill("DEMODIGITAL1")
            review.get_by_role("button", name="Сверить аттестацию").click()
            expect(status).to_contain_text("Аттестация отсутствует")
            page.get_by_role("button", name="Загрузить аттестации").click()
            form = page.locator("#форма-аттестации-funpay")
            expect(form).to_be_visible()
            form.locator("[name=order]").fill("DEMODIGITAL1")
            form.locator("[name=seller]").fill("42")
            form.locator("[name=lot]").fill("456")
            form.locator("[name=quantity]").fill("2")
            form.locator("[name=reference]").fill("review-123")
            form.locator("[name=confirm]").check()
            form.get_by_role("button", name="Записать аттестацию").click()
            expect(page.locator("#статус-аттестаций-funpay")).to_contain_text("записана")
            review.get_by_role("button", name="Сверить аттестацию").click()
            expect(status).to_contain_text("Количество совпадает")
            expect(status).to_contain_text("лот по аттестации 456")
            review.locator("[name=order]").fill("UNKNOWN1")
            expect(status).to_contain_text("Номер изменён")
            review.get_by_role("button", name="Сверить аттестацию").click()
            expect(status).to_contain_text("не найден")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_gengine_project_snapshot_library_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Найти снимки в проекте").click()
            page.locator("#снимки-проекта-gengine").select_option("demo.json")
            page.get_by_role("button", name="Загрузить снимок проекта").click()
            expect(page.locator("#статус-gengine")).to_contain_text("Снимок проекта загружен")
            page.locator("#валюта-gengine").select_option("RUB")
            page.get_by_role("button", name="Проверить снимок").click()
            expect(page.locator("#строки-gengine tr")).to_have_count(1)
            expect(page.locator("#строки-gengine")).to_contain_text("Пробный ключ")
            page.get_by_role("button", name="Подготовить", exact=True).click()
            expect(page.locator("#область-подготовки-gengine")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.locator("#файл-gengine").set_input_files({"name": "local.json", "mimeType": "application/json", "buffer": b"{}"})
            expect(page.locator("#имя-файла-gengine")).to_contain_text("local.json")
            expect(page.locator("#результат-gengine")).to_be_hidden()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_gengine_source_connection_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Поставщики").click()
            page.get_by_role("button", name="Найти снимки в проекте").click()
            page.locator("#снимки-проекта-gengine").select_option("demo.json")
            page.get_by_role("button", name="Загрузить снимок проекта").click()
            expect(page.locator("#статус-gengine")).to_contain_text("Снимок проекта загружен")
            page.locator("#валюта-gengine").select_option("RUB")
            page.get_by_role("button", name="Проверить снимок").click()
            expect(page.locator("#строки-gengine")).to_contain_text("1:2:3")
            page.get_by_role("button", name="Подключить к сравнению").click()
            expect(page.locator("#статус-gengine")).to_contain_text("Снимок подключён")
            page.get_by_role("button", name="Отключить от сравнения").click()
            expect(page.locator("#статус-gengine")).to_contain_text("Снимок отключён")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
def test_playerok_reviewed_quantity_in_demo():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Playerok").click()
            page.get_by_role("button", name="Загрузить подтверждения").click()
            form = page.locator("#форма-подтверждения-playerok")
            expect(form).to_be_visible()
            for name, value in (("deal", "deal-1"), ("item", "listing-1"),
                                ("quantity", "2"), ("reference", "review-123")):
                form.locator(f"[name={name}]").fill(value)
            form.locator("[name=confirm]").check()
            if os.environ.get("PLAYEROK_REVIEW_SCREENSHOT"):
                page.locator("#подтверждения-playerok").evaluate(
                    "el => window.scrollBy(0, el.getBoundingClientRect().top - 160)"
                )
                page.screenshot(path=os.environ["PLAYEROK_REVIEW_SCREENSHOT"])
            form.get_by_role("button", name="Записать подтверждение").click()
            expect(page.locator("#список-подтверждений-playerok")).to_contain_text("deal-1")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#список-подтверждений-playerok").get_by_role("button", name="Отозвать").click()
            expect(page.locator("#список-подтверждений-playerok")).to_contain_text("Отозвано")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_system_alerts_keep_all_items_and_prioritize_critical():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})

            def extra_alerts(route):
                response = route.fetch()
                data = response.json()
                data["компоненты"].extend(
                    {"имя": f"Проверка {i}", "состояние": "предупреждение", "подробности": ""}
                    for i in range(10)
                )
                data["компоненты"].append({"имя": "FunPay проверка", "состояние": "ошибка", "подробности": ""})
                data["сводка_очереди_funpay"]["ручная_проверка"] = 2
                route.fulfill(json=data)

            page.route("**/api/status", extra_alerts)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            expect(page.locator("#сводка")).to_be_visible()
            navigation_link(page, "Система").click()
            alerts = page.locator("#системные-предупреждения li")
            expect(alerts.filter(has_text="Проверка 9")).to_have_count(1)
            expect(alerts.filter(has_text="FunPay проверка")).to_contain_text("Критично")
            assert alerts.count() > 8
            expect(page.locator("#счётчик-уведомлений")).to_have_text(str(alerts.count()))
            page.get_by_role("button", name="Проверить очередь FunPay").click()
            expect(page.locator("#queue-review-source")).to_have_value("funpay")
            expect(page.locator("#queue-review-state")).to_have_value("manual_review")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_live_critical_alerts_acknowledge_recover_and_revoke_access():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            state = {"mode": "normal", "requests": 0, "errors": 0}
            cached_status = None

            def status(route):
                nonlocal cached_status
                state["requests"] += 1
                if state["mode"] == "unauthorized":
                    route.fulfill(status=401, json={})
                    return
                if state["mode"] == "unavailable":
                    route.fulfill(status=503, json={})
                    return
                if cached_status is None:
                    cached_status = route.fetch().json()
                data = {**cached_status, "компоненты": list(cached_status["компоненты"])}
                data["ошибки"] = state["errors"]
                if state["mode"] == "critical":
                    data["компоненты"].append({
                        "имя": "FunPay тест", "состояние": "ошибка", "подробности": ""
                    })
                route.fulfill(json=data)

            # Управляем только таймером планировщика. Таймаут fetch остаётся реальным.
            page.add_init_script("""(() => {
              const set = window.setTimeout.bind(window), clear = window.clearTimeout.bind(window);
              let scheduled = null, nextId = -1;
              window.setTimeout = (callback, delay, ...args) => {
                if (typeof callback === 'function' && String(callback).includes('pollAlertMonitor')) {
                  const id = nextId--; scheduled = {id, callback, delay, args}; return id;
                }
                return set(callback, delay, ...args);
              };
              window.clearTimeout = id => {
                if (scheduled && id === scheduled.id) scheduled = null;
                else clear(id);
              };
              window.testAlertTick = () => {
                if (!scheduled) return null;
                const task = scheduled; scheduled = null;
                task.callback(...task.args); return task.delay;
              };
            })();""")
            page.route("**/api/status", status)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            expect(page.locator("#сообщение")).to_contain_text("Снимок состояния обновлён")
            banner = page.locator("#новые-критические-замечания")
            # Дожидаемся завершения каждого асинхронного опроса перед следующим
            # запуском следующего опроса.
            page.evaluate("""() => {
              const status = document.querySelector('#состояние-мониторинга-замечаний');
              new MutationObserver(() => {
                if (status.textContent.includes('проверены') || status.textContent.includes('недоступна'))
                  status.dataset.testPollComplete = 'yes';
              }).observe(status, {childList:true});
            }""")
            def poll():
                page.evaluate("document.querySelector('#состояние-мониторинга-замечаний').dataset.testPollComplete = 'no'")
                delay = page.evaluate("window.testAlertTick()")
                assert 59000 <= delay <= 60000
                expect(page.locator("#состояние-мониторинга-замечаний")).to_have_attribute("data-test-poll-complete", "yes")

            expect(banner).to_be_hidden()
            state["mode"] = "critical"
            poll()
            expect(banner).to_contain_text("FunPay тест: ошибка")
            page.get_by_role("button", name="Отметить просмотренными").click()
            expect(banner).to_be_hidden()
            poll()
            navigation_link(page, "Система").click()
            expect(page.locator("#состояние-мониторинга-замечаний")).to_contain_text("проверены")
            expect(banner).to_be_hidden()
            state["errors"] = 3
            poll()
            expect(banner).to_contain_text("Ошибок в локальном снимке: 3")
            page.get_by_role("button", name="Отметить просмотренными").click()
            state["errors"] = 2
            poll()
            expect(page.locator("#состояние-мониторинга-замечаний")).to_contain_text("проверены")
            expect(banner).to_be_hidden()
            state["errors"] = 4
            poll()
            expect(banner).to_contain_text("Ошибок в локальном снимке: 4")
            state["errors"] = 0
            state["mode"] = "unavailable"
            poll()
            expect(page.locator("#состояние-мониторинга-замечаний")).to_contain_text("недоступна")
            state["mode"] = "normal"
            poll()
            expect(page.locator("#состояние-мониторинга-замечаний")).to_contain_text("проверены")
            state["mode"] = "critical"
            poll()
            expect(banner).to_contain_text("FunPay тест: ошибка")
            token = page.locator("#токен").input_value()
            page.locator("#форма-доступа > summary").click()
            page.locator("#токен").fill("changed")
            expect(banner).to_be_hidden()
            requests = state["requests"]
            assert page.evaluate("window.testAlertTick()") is None
            assert state["requests"] == requests
            page.locator("#токен").fill(token)
            page.locator("#форма").evaluate("form => form.requestSubmit()")
            expect(page.locator("#сообщение")).to_contain_text("Снимок состояния обновлён")
            expect(page.locator("#состояние-мониторинга-замечаний")).to_contain_text("каждые 60 секунд")
            state["mode"] = "unauthorized"
            delay = page.evaluate("window.testAlertTick()")
            assert 59000 <= delay <= 60000
            expect(page.locator("#сводка")).to_be_hidden()
            expect(banner).to_be_hidden()
            expect(page.locator("#сообщение")).to_contain_text("Токен не принят")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def test_store_restore_check_is_explicit_and_clears_password():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 950})
            requests = []
            page.on("request", lambda req: requests.append((req.method, urlsplit(req.url).path)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Резервные копии").click()
            password = page.locator("#пароль-восстановления-магазина")
            status = page.locator("#статус-восстановления-магазина")
            expect(status).to_contain_text("ещё не выполнялась")
            password.fill("short")
            page.locator("#проверить-восстановление-магазина").click()
            expect(status).to_contain_text("32 символов")
            assert ("POST", "/api/system/store-restore-check") not in requests
            password.fill("synthetic-browser-restore-01234567890123456789")
            page.locator("#проверить-восстановление-магазина").click()
            expect(status).to_contain_text("Демо · Проверка восстановления завершена.")
            expect(password).to_have_value("")
            expect(page.locator("#сохранённый-статус-восстановления")).to_contain_text("Последняя успешная проверка")
            navigation_link(page, "Главная").click()
            navigation_link(page, "Резервные копии").click()
            expect(page.locator("#сохранённый-статус-восстановления")).to_contain_text("Последняя успешная проверка")
            assert requests.count(("POST", "/api/system/store-restore-check")) == 1
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                target = Path(directory)
                target.mkdir(parents=True, exist_ok=True)
                page.locator('[aria-labelledby="заголовок-восстановления-магазина"]').evaluate(
                    "element => window.scrollTo(0, window.scrollY + element.getBoundingClientRect().top - 100)")
                page.screenshot(path=str(target / "проверка-восстановления.png"))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_shop_playground_crash_recovery_in_browser():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Тестовый магазин").click()
            select = page.locator("#действие-песочницы")
            add = page.locator("#добавить-действие-песочницы")
            steps = page.locator("#шаги-песочницы li")
            for index, kind in enumerate(("stock", "order", "process", "pay", "crash", "process",
                                          "process", "restart", "reconcile_delivered"), 1):
                select.select_option(kind)
                if kind == "crash":
                    expect(page.locator("#номер-песочницы-поле")).to_be_hidden()
                    expect(page.locator("#площадка-песочницы-поле")).to_be_visible()
                add.click()
                expect(page.locator("#статус-песочницы")).to_contain_text(f"Действий в сценарии: {index}")
            expect(steps.nth(5)).to_contain_text("процесс остановлен")
            expect(steps.nth(6)).to_contain_text("Сначала перезапустите")
            expect(steps.nth(7)).to_contain_text("ручную проверку")
            expect(page.locator("#склад-песочницы")).to_contain_text("использовано: 1")
            expect(page.locator("#заказы-песочницы")).to_contain_text("Выдан")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
