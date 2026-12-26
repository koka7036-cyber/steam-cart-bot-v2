"""Выбор точного товара в панели цен."""
from browser_navigation import navigation_link
import os
from pathlib import Path
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright
from dashboard_demo import создать_демо_сервер


def test_product_filter_in_dashboard():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            group = page.locator('[data-nav-group="финансы"] .группа-переключатель')
            if group.get_attribute("aria-expanded") == "false":
                group.click()
            navigation_link(page, "Цены").click()
            for identity, value in (("целевая-маржа", "0.2"), ("комиссия-поставщика", "0"),
                                    ("предел-изменения", "100"), ("комиссия-funpay", "0.1"),
                                    ("комиссия-playerok", "0.15"), ("товар-цен-площадок", "DEMO-CARD-001")):
                page.locator("#" + identity).fill(value)
            page.locator("#режим-цены").select_option("safe")
            page.get_by_role("button", name="Сравнить сценарии площадок").click()
            expect(page.locator("#строки-цен-площадок tr")).to_have_count(2)
            page.get_by_role("button", name="Сверить с ценами лотов").click()
            expect(page.locator("#строки-сверки-цен-лотов tr")).to_have_count(2)
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("#сверить-цены-лотов").locator(
                    "xpath=ancestor::div[contains(@class,'card')][1]"
                ).screenshot(path=str(folder / "product-pricing.png"))
            page.locator("#товар-цен-площадок").fill("missing")
            expect(page.locator("#строки-цен-площадок tr")).to_have_count(0)
            page.get_by_role("button", name="Сравнить сценарии площадок").click()
            expect(page.locator("#статус-цен-площадок")).to_contain_text("не найден")
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
