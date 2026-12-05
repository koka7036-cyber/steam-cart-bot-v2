"""Browser acceptance check for the isolated manager demo."""
from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер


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
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda error: browser_errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
            page.get_by_label("Локальный токен доступа").fill(_ДЕМО_ТОКЕН)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            page.get_by_text("Демо режим", exact=True).wait_for()

            page.locator("#показать-заказы").click()
            page.locator("#строки-заказов tr").first.wait_for()
            page.locator("#показать-каталог").click()
            page.locator("#строки-каталога tr").first.wait_for()
            page.locator("#показать-остатки-склада").click()
            page.locator("#строки-остатков-склада tr").first.wait_for()
            page.locator("#загрузить-финансы").click()
            page.locator("#строки-финансов tr").first.wait_for()
            page.locator("#показать-сравнение").click()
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
            assert desktop["orderRows"] == 2
            page.evaluate("window.scrollTo(0, 0)")
            page.screenshot(path=str(screenshot_dir / "dashboard-desktop.png"), full_page=True)

            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("window.scrollTo(0, 0)")
            mobile = page.evaluate("""() => ({
              overflow: document.documentElement.scrollWidth > window.innerWidth,
              navigationDisplay: getComputedStyle(document.querySelector('nav')).display,
              navigationOverflow: getComputedStyle(document.querySelector('nav')).overflowX,
            })""")
            assert mobile["overflow"] is False
            assert mobile["navigationDisplay"] == "flex"
            assert mobile["navigationOverflow"] in {"auto", "scroll"}
            page.screenshot(path=str(screenshot_dir / "dashboard-mobile.png"), full_page=True)
            assert browser_errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
