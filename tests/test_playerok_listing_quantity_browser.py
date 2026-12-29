import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from browser_navigation import navigation_link


def test_manual_listing_quantity_in_dashboard():
    from dashboard_demo import создать_демо_сервер

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            navigation_link(page, "Лоты").click()
            page.get_by_text("Ручная отметка количества лота Playerok").click()
            page.get_by_role("button", name="Показать отметки").click()
            expect(page.locator("#статус-списка-отметок-playerok")).to_contain_text("Отметок пока нет")
            page.locator("#товар-количества-playerok").fill("DEMO-CARD-001")
            page.get_by_role("button", name="Проверить привязку").click()
            expect(page.locator("#привязка-количества-playerok")).to_contain_text("demo-item-001")
            page.locator("#число-лота-playerok").fill("3")
            page.locator("#номер-проверки-лота-playerok").fill("review-123")
            page.locator("#подтвердить-количество-лота-playerok").check()
            page.get_by_role("button", name="Сохранить отметку").click()
            expect(page.locator("#привязка-количества-playerok")).to_contain_text("Отметка: 3")
            expect(page.locator("#таблица-отметок-playerok")).to_contain_text("Действует")
            page.get_by_role("button", name="Открыть", exact=True).click()
            expect(page.locator("#привязка-количества-playerok")).to_contain_text("Отметка: 3")
            page.locator("#подтвердить-количество-лота-playerok").check()
            page.get_by_role("button", name="Отозвать отметку").click()
            expect(page.locator("#привязка-количества-playerok")).to_contain_text("Отметки нет")
            expect(page.locator("#таблица-отметок-playerok")).to_contain_text("Отозвана")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
