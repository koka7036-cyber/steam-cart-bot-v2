import json
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from browser_navigation import navigation_link


def test_other_listing_is_included_in_steam_preview():
    import dashboard_demo

    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.locator("#товары-черновиков").fill("DEMO-CARD-001")
            page.locator("#площадки-черновиков").select_option("FunPay")
            page.locator("#исходная-категория-черновика").fill("Steam")
            page.locator("#категория-фп-черновика").fill("demo-fp")
            page.locator("#лотов-черновика").fill("10")
            page.locator("#учесть-остальные-лоты").check()
            page.get_by_role("button", name="Проверить пакет").click()
            page.get_by_role("button", name="Проверить полные наборы через ASF").click()
            expect(page.locator("#результат-черновиков")).to_contain_text("Продажи в пакете: 7")
            expect(page.locator("#результат-черновиков")).to_contain_text("Потребность остальных лотов: 1")
            with page.expect_request(lambda request: request.url.endswith("/api/listings/preview")) as pending:
                page.get_by_role("button", name="Повторно проверить ASF и подставить").click()
            body = json.loads(pending.value.post_data)
            assert body["include_other"] and body["read_steam"] and body["items"][0]["lots"] == 7
            expect(page.locator("#результат-черновиков")).to_contain_text("локальная проверка пройдена")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
