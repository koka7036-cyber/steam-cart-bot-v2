import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from browser_navigation import navigation_link


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_manual_listing_quantity_in_dashboard(width, height):
    from dashboard_demo import создать_демо_сервер

    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": width, "height": height})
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
            expect(page.get_by_role("columnheader", name="Действует до")).to_have_count(1)
            dates = page.locator("#таблица-отметок-playerok tbody tr td").all_text_contents()
            assert "T" not in dates[4] and "T" not in dates[5]
            if width < 760:
                assert page.locator("#таблица-отметок-playerok").evaluate(
                    "(element) => element.scrollWidth > element.clientWidth"
                )
            page.get_by_role("button", name="Открыть", exact=True).click()
            expect(page.locator("#привязка-количества-playerok")).to_contain_text("Отметка: 3")
            page.locator("#подтвердить-количество-лота-playerok").check()
            page.get_by_role("button", name="Отозвать отметку").click()
            expect(page.locator("#привязка-количества-playerok")).to_contain_text("Отметки нет")
            expect(page.locator("#таблица-отметок-playerok")).to_contain_text("Отозвана")
            page.locator("#токен").evaluate("(element) => { element.value = ''; element.dispatchEvent(new Event('input')); }")
            expect(page.locator("#таблица-отметок-playerok")).to_be_empty()
            expect(page.locator("#товар-количества-playerok")).to_have_value("")
            expect(page.get_by_role("button", name="Отозвать отметку")).to_be_disabled()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
