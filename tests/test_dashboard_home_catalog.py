"""Проверка счётчика активных товаров на главной в изолированном демо."""
import os
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from dashboard_demo import создать_демо_сервер


@contextmanager
def demo_page():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            options = {}
            if os.name == "nt" and not Path(driver.chromium.executable_path).exists():
                options["channel"] = "msedge"
            browser = driver.chromium.launch(**options)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                yield page
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_home_active_products_open_filtered_catalog():
    with demo_page() as page:
        count = page.locator("#обзор-активных-товаров")
        expect(count).to_have_text("3")
        page.locator("#обзор-активные-товары").click()
        active = page.locator("#фильтры-каталога [data-activity='active']")
        expect(active).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#строки-каталога tr")).to_have_count(3)


@pytest.mark.parametrize("response", [
    {"status": 503, "json": {}},
    {"status": 200, "json": {"всего": 5, "активны": 4, "неактивны": 1, "без_статуса": 1}},
    {"status": 200, "json": {"всего": 5, "активны": True, "неактивны": 1, "без_статуса": 3}},
])
def test_home_active_products_clear_unconfirmed_counts(response):
    with demo_page() as page:
        count = page.locator("#обзор-активных-товаров")
        expect(count).to_have_text("3")
        page.route("**/api/catalog/summary", lambda route: route.fulfill(**response))
        with page.expect_response("**/api/catalog/summary"):
            page.get_by_role("button", name="Обновить снимок").click()
        expect(count).to_have_text("—")
