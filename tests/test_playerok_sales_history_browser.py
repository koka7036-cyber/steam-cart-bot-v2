"""Браузерная проверка истории Playerok в изолированном демо."""
from browser_navigation import navigation_link
from threading import Thread
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright
from dashboard_demo import создать_демо_сервер


def test_playerok_sales_demo_navigation():
    server = создать_демо_сервер(порт=0)
    worker = Thread(target=lambda: server.serve_forever(poll_interval=0.02), daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            try:
                page = browser.new_page()
                requests = []
                page.on("request", lambda req: requests.append((req.method, urlsplit(req.url).path)))
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                navigation_link(page, "Playerok").click()
                expect(page.locator("#playerok-sales-status")).to_have_text("История ещё не загружалась.")
                expect(page.locator("#playerok-sales-next")).to_be_disabled()
                assert not any(path == "/api/playerok/sales-history" for _, path in requests)
                page.get_by_role("button", name="Загрузить первую страницу").click()
                expect(page.locator("#playerok-sales-rows tr")).to_have_count(24)
                expect(page.locator("#playerok-sales-next")).to_be_enabled()
                page.get_by_role("button", name="Следующая страница").click()
                expect(page.locator("#playerok-sales-rows tr")).to_have_count(1)
                expect(page.locator("#playerok-sales-next")).to_be_disabled()
                page.get_by_role("button", name="Загрузить первую страницу").click()
                expect(page.locator("#playerok-sales-rows tr")).to_have_count(24)
                assert [method for method, path in requests if path == "/api/playerok/sales-history"] == ["GET"] * 3
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
