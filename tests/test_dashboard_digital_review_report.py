"""Проверка итогового отчёта ручной сверки на синтетических заказах."""
from browser_navigation import navigation_link
import threading
from urllib.parse import urlsplit

import pytest

from dashboard_demo import создать_демо_сервер


@pytest.mark.parametrize(("platform", "order", "lot", "lot_text", "count_text"), [
    ("FunPay", "DEMODIGITAL1", "900004", "требует ручной сверки", "На площадке: 2 · совпадает."),
    ("Playerok", "DEMO-DIGITAL-2", "demo-item-004", "подтверждён площадкой",
     "Число продаж площадкой не подтверждено."),
])
def test_digital_review_report_stays_in_staging(platform, order, lot, lot_text, count_text):
    playwright = pytest.importorskip("playwright.sync_api")
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge")
            try:
                page = browser.new_page()
                requests = []
                page.on("request", lambda req: requests.append(req))
                base = f"http://127.0.0.1:{server.server_port}"
                page.goto(base + "/")
                navigation_link(page, "Заказы").click()
                page.locator("#цифровой-заказ-площадка").select_option(platform)
                page.locator("#цифровой-заказ-id").fill(order)
                page.get_by_text("Отметка ручной сверки", exact=True).click()
                load = page.locator("#загрузить-ручную-сверку")
                save = page.locator("#сохранить-ручную-сверку")
                report = page.get_by_role("button", name="Сформировать итог сверки")
                output = page.locator("#отчёт-ручной-сверки")
                status = page.locator("#статус-ручной-сверки")
                playwright.expect(report).to_be_disabled()
                load.click()
                playwright.expect(status).to_contain_text("Отметки нет")
                page.locator("#лот-ручной-сверки").fill(lot)
                page.locator("#продажи-ручной-сверки").fill("2")
                playwright.expect(save).to_be_disabled()
                page.locator("#подтверждение-ручной-сверки").check()
                save.click()
                playwright.expect(status).to_contain_text("Выдача не разрешена")
                playwright.expect(report).to_be_enabled()

                staging = "/api/orders/digital-review-staging"
                start = len(requests)
                with page.expect_response(lambda response: urlsplit(response.url).path == staging
                                          and response.request.post_data_json.get("action") == "report") as response:
                    report.click()
                data = response.value.json()
                assert response.value.status == 200
                assert data["выдача_разрешена"] is False
                assert data["оплата_подтверждена"] is True
                assert data["лот_подтвержден"] is (platform == "Playerok")
                assert data["продаж_площадки"] == (2 if platform == "FunPay" else None)
                assert data["число_совпало"] is (True if platform == "FunPay" else None)
                assert data["отметка"]["продаж"] == 2
                assert data["отметка"]["количество"] == 6
                assert data["склад"]["требуется"] == 6
                assert data["склад"]["доступно"] == 8
                playwright.expect(output).to_contain_text(lot_text)
                playwright.expect(output).to_contain_text(count_text)
                playwright.expect(output).to_contain_text("Выдача не разрешена. Резерв не создавался.")
                report_requests = requests[start:]
                assert len(report_requests) == 1
                assert report_requests[0].method == "POST"
                assert urlsplit(report_requests[0].url).path == staging

                # Изменённые поля аннулируют сохранённый итог и требуют новой отметки.
                page.locator("#продажи-ручной-сверки").fill("3")
                playwright.expect(report).to_be_disabled()
                playwright.expect(output).to_be_empty()
                playwright.expect(page.locator("#подтверждение-ручной-сверки")).not_to_be_checked()
                page.locator("#подтверждение-ручной-сверки").check()
                save.click()
                playwright.expect(status).to_contain_text("Выдача не разрешена")
                playwright.expect(report).to_be_enabled()

                def conflict(route):
                    if route.request.post_data_json.get("action") == "report":
                        route.fulfill(status=409, body="Conflict")
                    else:
                        route.continue_()

                page.route("**/api/orders/digital-review-staging", conflict)
                report.click()
                playwright.expect(output).to_contain_text("Отметка устарела. Загрузите её заново.")
                playwright.expect(report).to_be_disabled()
                posts = [req for req in requests if req.method != "GET"]
                assert all(req.method == "POST" and urlsplit(req.url).path == staging for req in posts)
                assert [req.post_data_json["action"] for req in posts] == ["status", "save", "report", "save", "report"]
                assert all(urlsplit(req.url).netloc == urlsplit(base).netloc for req in requests)
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
