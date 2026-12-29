import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from browser_navigation import navigation_link
from services.sqlite_trading_read_model import ОстаткиТовараЯдра


def test_listing_stock_suggestion_applies_only_to_local_preview(monkeypatch):
    import dashboard_demo

    original = dashboard_demo.создать_сервер

    def create_server(*args, **kwargs):
        kwargs["поставщик_остатков_склада"] = lambda _limit: (
            ОстаткиТовараЯдра("DEMO-KEY-004", 24, 2, 0, 0),
        )
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create_server)
    server = dashboard_demo.создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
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
            expect(page.locator("#результат-черновиков")).to_contain_text("4 продаж по 3 ед.")
            with page.expect_request(lambda request: request.url.endswith("/api/listings/preview")) as pending:
                apply.click()
            import json
            items = json.loads(pending.value.post_data)["items"]
            assert [item["lots"] for item in items] == [4, 4]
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
