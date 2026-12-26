"""Браузерная проверка истории FunPay в изолированной демоверсии."""
from browser_navigation import navigation_link
from threading import Thread
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright
from dashboard_demo import создать_демо_сервер


def test_funpay_sales_demo_navigation():
    server = создать_демо_сервер(порт=0)
    thread = Thread(target=lambda: server.serve_forever(poll_interval=0.02), daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            try:
                page = browser.new_page()
                requests = []
                page.on("request", lambda req: requests.append((req.method, urlsplit(req.url).path)))
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                navigation_link(page, "FunPay").click()
                expect(page.locator("#funpay-sales-status")).to_have_text("История ещё не загружалась.")
                expect(page.locator("#funpay-sales-next")).to_be_disabled()
                assert not any(path == "/api/funpay/sales-history" for _, path in requests)
                page.locator("#funpay-sales-first").click()
                expect(page.locator("#funpay-sales-rows tr")).to_have_count(24)
                expect(page.locator("#funpay-sales-rows tr").first).to_contain_text("Оплачен")
                expect(page.locator("#funpay-sales-next")).to_be_enabled()
                page.locator("#funpay-sales-next").click()
                expect(page.locator("#funpay-sales-rows tr")).to_have_count(1)
                expect(page.locator("#funpay-sales-next")).to_be_disabled()
                page.locator("#funpay-sales-first").click()
                expect(page.locator("#funpay-sales-rows tr")).to_have_count(24)
                page.route("**/api/funpay/sales-history?**", lambda route: route.fulfill(status=503, body="{}"))
                page.locator("#funpay-sales-first").click()
                expect(page.locator("#funpay-sales-status")).to_have_text("История FunPay временно недоступна.")
                assert [method for method, path in requests if path == "/api/funpay/sales-history"] == ["GET"] * 4
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
