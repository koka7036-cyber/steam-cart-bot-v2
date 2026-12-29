import os
from pathlib import Path
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from browser_navigation import navigation_link


def test_listing_stock_suggestion_applies_only_to_local_preview():
    import dashboard_demo
    server = dashboard_demo.создать_демо_сервер(порт=0)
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
            page.locator("#товары-черновиков").fill("DEMO-KEY-004")
            page.locator("#площадки-черновиков").select_option("both")
            page.locator("#исходная-категория-черновика").fill("Игры")
            page.locator("#категория-фп-черновика").fill("demo-fp")
            page.locator("#категория-по-черновика").fill("demo-po")
            page.locator("#лотов-черновика").fill("6")
            page.get_by_role("button", name="Проверить пакет").click()
            apply = page.get_by_role("button", name="Подставить рассчитанные количества в черновик")
            expect(apply).to_be_visible()
            expect(page.locator("#результат-черновиков li")).to_have_count(2)
            expect(page.locator("#результат-черновиков")).to_contain_text("2 продаж по 3 ед.")
            if directory := os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                destination = Path(directory)
                destination.mkdir(parents=True, exist_ok=True)
                page.locator("#статус-черновиков").evaluate(
                    "(element) => window.scrollBy(0, element.getBoundingClientRect().top - 100)"
                )
                page.screenshot(path=str(destination / "listing-stock-suggestion.png"))
            with page.expect_request(lambda request: request.url.endswith("/api/listings/preview")) as pending:
                apply.click()
            import json
            items = json.loads(pending.value.post_data)["items"]
            assert [item["lots"] for item in items] == [2, 2]
            expect(apply).to_be_hidden()
            expect(page.locator("#результат-черновиков li").first).to_contain_text("локальная проверка пройдена")
            page.locator("#лотов-черновика").fill("2")
            expect(page.locator("#результат-черновиков li")).to_have_count(0)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
