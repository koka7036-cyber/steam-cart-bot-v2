"""Браузерная проверка сверки цен привязанных лотов."""
from browser_navigation import navigation_link
import os
from pathlib import Path
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright
from dashboard_demo import создать_демо_сервер


def test_listing_price_reconciliation_in_dashboard():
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
                page.on("request", lambda request: writes.append(request.url) if request.method != "GET" else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                if width <= 700:
                    page.locator("#выбор-группы-навигации").select_option(label="Финансы")
                else:
                    group = page.locator('[data-nav-group="финансы"] .группа-переключатель')
                    if group.get_attribute("aria-expanded") == "false":
                        group.click()
                navigation_link(page, "Цены").click()
                for identity, value in (("целевая-маржа", "0.2"), ("комиссия-поставщика", "0"),
                                        ("предел-изменения", "100"), ("комиссия-funpay", "0.1"),
                                        ("комиссия-playerok", "0.15")):
                    page.locator("#" + identity).fill(value)
                page.locator("#режим-цены").select_option("safe")
                reconcile = page.get_by_role("button", name="Сверить с ценами лотов")
                expect(reconcile).to_be_disabled()
                page.get_by_role("button", name="Сравнить сценарии площадок").click()
                expect(reconcile).to_be_enabled()
                reconcile.click()
                rows = page.locator("#строки-сверки-цен-лотов tr")
                expect(rows).to_have_count(10)
                expect(page.locator("#строки-сверки-цен-лотов")).to_contain_text("Снимок подтверждён")
                expect(page.locator("#строки-сверки-цен-лотов")).to_contain_text("900001")
                if width == 1440 and os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                    folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                    folder.mkdir(parents=True, exist_ok=True)
                    page.locator("#таблица-сверки-цен-лотов").screenshot(path=str(folder / "listing-prices.png"))
                page.locator("#целевая-маржа").fill("0.3")
                expect(reconcile).to_be_disabled()
                expect(rows).to_have_count(0)
                assert not errors and not writes
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
