"""Переходы из предупреждений главной без изменения торговых данных."""
import os
import re
import threading
from pathlib import Path
from urllib.parse import unquote

import pytest

from dashboard_demo import создать_демо_сервер


def test_lease_warnings_open_filtered_queue_without_mutation():
    playwright = pytest.importorskip("playwright.sync_api")
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as driver:
            options = {} if Path(driver.chromium.executable_path).exists() else {"channel": "msedge"}
            browser = driver.chromium.launch(**options)
            try:
                page = browser.new_page()
                requests = []
                page.on("request", lambda request: requests.append((request.method, request.url)))
                def status_with_playerok_leases(route):
                    response = route.fetch()
                    data = response.json()
                    data["проблемы_аренды"]["Playerok"] = {"истекло": 2, "неизвестно": 1}
                    route.fulfill(response=response, json=data)
                page.route("**/api/status", status_with_playerok_leases)
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                warnings = page.locator("#обзор-предупреждения")
                for label, source, state, text in (
                    ("Проверить истёкшие аренды FunPay", "funpay", "expired", "Аренда истекла"),
                    ("Проверить неподтверждённые аренды FunPay", "funpay", "unknown_lease", "Аренда не подтверждена"),
                    ("Проверить истёкшие аренды Playerok", "playerok", "expired", "Аренда истекла"),
                    ("Проверить неподтверждённые аренды Playerok", "playerok", "unknown_lease", "Аренда не подтверждена"),
                ):
                    warnings.get_by_role("button", name=label).click()
                    playwright.expect(page.locator("#queue-review-source")).to_have_value(source)
                    playwright.expect(page.locator("#queue-review-state")).to_have_value(state)
                    playwright.expect(page.locator("#queue-review-rows")).to_contain_text(text)
                    page.locator('a[href="#сводка"]').first.click()
                assert all(method == "GET" for method, _ in requests)
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_overview_warnings_open_read_only_destinations():
    playwright = pytest.importorskip("playwright.sync_api")
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as driver:
            options = {} if Path(driver.chromium.executable_path).exists() else {"channel": "msedge"}
            browser = driver.chromium.launch(**options)
            try:
                page = browser.new_page()
                requests = []
                page.on("request", lambda request: requests.append((request.method, request.url)))
                def status_with_stale_worker(route):
                    response = route.fetch()
                    payload = response.json()
                    payload['компоненты'].append({'имя': 'Планировщик пробных цен',
                                                  'состояние': 'предупреждение', 'подробности': 'Сигнал устарел.'})
                    route.fulfill(response=response, json=payload)

                page.route(re.compile(r"/api/status(?:[?].*)?$"), status_with_stale_worker)
                # Подставляем только агрегаты и лишние поля для проверки отсутствия утечек.
                page.route(re.compile(r"/api/orders/summary(?:[?].*)?$"), lambda route: route.fulfill(
                    status=200, json={
                        "доступна": True, "источник": "ядро", "всего": 3, "в_работе": 1,
                        "ручная_проверка": 1, "выдача_не_подтверждена": 1,
                        "details_json": "private-order-detail",
                    }))
                page.route(re.compile(r"/api/finance(?:[?].*)?$"), lambda route: route.fulfill(
                    status=200, json={"статус": "нужна_проверка", "details_json": "private-finance-detail"}))
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                warnings = page.locator("#обзор-предупреждения")
                delivery = warnings.get_by_role("button", name="Проверить выдачи без подтверждения")
                queue = warnings.get_by_role("button", name="Проверить очередь Playerok")
                finance = warnings.get_by_role("button", name="Открыть финансовую сверку")
                for button in (delivery, queue, finance):
                    playwright.expect(button).to_be_visible()
                playwright.expect(warnings).to_contain_text("Есть выдачи без подтверждения: 1.")
                playwright.expect(warnings).to_contain_text("В очереди Playerok ручная проверка: 1.")
                playwright.expect(warnings).to_contain_text("Финансовые итоги требуют сверки.")
                assert "private-" not in warnings.inner_text()

                delivery.click()
                playwright.expect(page.locator('[data-page="раздел-заказы"]')).to_be_visible()
                playwright.expect(page.locator("#фильтр-состояния-заказов")).to_have_value("delivery_uncertain")
                assert unquote(page.url).endswith("#раздел-заказы")

                page.locator('a[href="#сводка"]').first.click()
                playwright.expect(queue).to_be_visible()
                queue.click()
                playwright.expect(page.locator('[data-page="раздел-очереди"]')).to_be_visible()
                playwright.expect(page.locator("#queue-review-source")).to_have_value("playerok")
                playwright.expect(page.locator("#queue-review-load")).to_be_focused()
                assert not any("/api/queues/playerok/review" in url for _, url in requests)
                assert unquote(page.url).endswith("#раздел-очереди")

                page.locator('a[href="#сводка"]').first.click()
                playwright.expect(finance).to_be_visible()
                finance.click()
                playwright.expect(page.locator('[data-page="раздел-финансы"]')).to_be_visible()
                assert unquote(page.url).endswith("#раздел-финансы")
                assert "private-order-detail" not in page.locator("body").inner_text()
                assert "private-finance-detail" not in page.locator("body").inner_text()
                playwright.expect(page.locator("#валюта-финансов")).to_be_focused()
                page.locator('a[href="#сводка"]').first.click()
                pricing = warnings.get_by_role("button", name="Открыть планировщик цен")
                playwright.expect(pricing).to_be_visible()
                if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                    folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                    folder.mkdir(parents=True, exist_ok=True)
                    warnings.screenshot(path=str(folder / "pricing-warning.png"))
                pricing.click()
                playwright.expect(page.locator('[data-page="раздел-автоматизация"]')).to_be_visible()
                playwright.expect(page.locator("#обновить-расписания")).to_be_focused()
                assert all(method == "GET" for method, _ in requests), requests
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
