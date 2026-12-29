import json
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from browser_navigation import navigation_link


def test_steam_stock_is_checked_only_on_explicit_request():
    import dashboard_demo

    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors, requests = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: requests.append(json.loads(request.post_data))
                    if request.url.endswith("/api/listings/preview") and request.post_data else None)
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.locator("#товары-черновиков").fill("DEMO-CARD-001")
            page.locator("#площадки-черновиков").select_option("both")
            page.locator("#исходная-категория-черновика").fill("Steam")
            page.locator("#категория-фп-черновика").fill("demo-fp")
            page.locator("#категория-по-черновика").fill("demo-po")
            page.locator("#лотов-черновика").fill("6")
            page.get_by_role("button", name="Проверить пакет").click()
            check = page.get_by_role("button", name="Проверить полные наборы через ASF")
            expect(check).to_be_visible()
            assert requests and not any(request.get("read_steam") for request in requests)
            check.click()
            apply = page.get_by_role("button", name="Повторно проверить ASF и подставить")
            expect(apply).to_be_visible()
            expect(page.locator("#результат-черновиков")).to_contain_text(
                "Свободных наборов: 8 · Продажи в пакете: 4 · Наборов на продажу: 1"
            )
            apply.click()
            expect(apply).to_be_hidden()
            assert requests[-1]["read_steam"] is True
            assert [item["lots"] for item in requests[-1]["items"]] == [4, 4]
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
