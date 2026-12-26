"""Проверки выбора валюты и конфликтов пакетных лотов в локальном демо."""
from browser_navigation import navigation_link
import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from dashboard_demo import создать_демо_сервер


@contextmanager
def demo_page():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            options = {}
            if os.name == "nt" and not Path(driver.chromium.executable_path).exists():
                options["channel"] = "msedge"
            browser = driver.chromium.launch(**options)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            try:
                yield page
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_overview_currency_is_filtered_and_preserved_across_periods():
    with demo_page() as page:
        requests = []

        def finance(route):
            query = parse_qs(urlsplit(route.request.url).query)
            requests.append(query)
            period = query["period"][0]
            currency = query.get("currency", [""])[0]
            response = route.fetch(url=f"http://127.0.0.1:{urlsplit(route.request.url).port}/api/finance?period={period}")
            data = response.json()
            data["доступные_валюты"] = ["RUB", "EUR"] if period == "7d" else ["RUB"]
            if not currency:
                data.update({"статус": "нужна_проверка", "валюта": None, "выручка": None, "прибыль": None,
                             "динамика": []})
            elif currency == "EUR" and period == "7d":
                data["валюта"] = "EUR"
            elif currency == "EUR":
                data.update({"статус": "пусто", "валюта": None, "выручка": None, "прибыль": None,
                             "динамика": []})
            if "расходы_магазина" in data:
                data["расходы_магазина"]["чистая_прибыль_магазина"] = None
            route.fulfill(response=response, json=data)

        page.route("**/api/finance?*", finance)
        page.locator("#период-обзора").select_option("30d")
        page.locator("#период-обзора").select_option("7d")
        currency = page.locator("#валюта-обзора")
        expect(currency.locator("option")).to_have_count(3)
        expect(page.locator("#обзор-выручка")).to_have_text("Выберите валюту")
        currency.select_option("EUR")
        expect(page.locator("#обзор-выручка")).to_contain_text("€")
        expect(page.locator("#обзор-чистая-прибыль")).to_have_text("Нет данных")
        page.locator("#период-обзора").select_option("30d")
        expect(page.locator("#обзор-выручка")).to_have_text("Нет данных")
        expect(currency).to_have_value("EUR")
        expect(currency.locator("option:checked")).to_contain_text("нет записей")
        currency.select_option("RUB")
        expect(page.locator("#обзор-выручка")).to_contain_text("₽")
        assert any(q.get("currency") == ["EUR"] and q["period"] == ["30d"] for q in requests)


def test_listing_batch_conflicts_disable_save_until_new_preview():
    with demo_page() as page:
        actions = []
        conflict = {"platform": "FunPay", "title": "<script>одинаковое</script>", "product_ids": ["a", "b"]}
        state = {"conflicts": [conflict]}

        def staging(route):
            body = json.loads(route.request.post_data)
            action = body.get("action")
            actions.append(action)
            if action != "listing_batch_preview":
                route.fulfill(status=400, json={})
                return
            data = {"revision": "test-revision", "snapshots": [
                {"product_id": "a", "rows": [{"platform": "FunPay", "title": "Лот", "price": "10",
                                               "currency": "RUB", "issues": []}]}
            ]}
            if state["conflicts"] is not None:
                data["conflicts"] = state["conflicts"]
            route.fulfill(json=data)

        navigation_link(page, "Поставщики").click()
        page.get_by_role("button", name="Загрузить настройки и подготовленные товары").click()
        expect(page.locator("#область-подготовки-поставщика")).to_be_visible()
        page.route("**/api/suppliers/staging", staging)
        page.evaluate("""() => renderSupplierListingBatch([
          {product: {product_id:'a', name:'Первый'}, revision:'r1'},
          {product: {product_id:'b', name:'Второй'}, revision:'r2'}
        ])""")
        page.get_by_text("Пакетная подготовка черновиков лотов", exact=True).click()
        box = page.locator("#пакет-черновиков-поставщика")
        box.get_by_label("Товары (до 50)").select_option(["a", "b"])
        preview = box.get_by_role("button", name="Проверить черновики")
        save = box.get_by_role("button", name="Сохранить пакет черновиков")
        preview.click()
        expect(box.get_by_role("status")).to_contain_text("FunPay · <script>одинаковое</script> · Товары: a, b")
        expect(save).to_be_disabled()
        state["conflicts"] = None
        preview.click()
        expect(box.get_by_role("status")).to_contain_text("Не удалось проверить совпадения")
        expect(save).to_be_disabled()
        state["conflicts"] = []
        preview.click()
        expect(save).to_be_enabled()
        box.get_by_label("Единиц в лоте").fill("2")
        expect(save).to_be_disabled()
        assert "listing_batch_save" not in actions


def test_asf_installation_shows_runtime_requirements_without_starting_asf():
    with demo_page() as page:
        requests = []
        page.on("request", lambda request: requests.append(request.url))
        page.goto(page.url.split("#")[0] + "#раздел-steam-asf-система")
        page.locator("#проверить-установки-asf").click()
        result = page.locator("#список-установок-asf")
        expect(result).to_contain_text("Microsoft.NETCore.App 11.0.0 · кандидаты: 11.0.1")
        expect(result).to_contain_text("Microsoft.AspNetCore.App 11.0.0 · кандидаты: 11.0.1")
        expect(result).to_contain_text("Архитектура и запуск ASF не проверены")
        assert not any("start" in url or "trade" in url for url in requests)

        def unknown(route):
            route.fulfill(json={"проверено": True, "установки": [
                {"каталог": "Тест", "версия": None, "состояние": "не определено",
                 "требования_dotnet": {"состояние": "не определено", "требования": []}}]})

        page.route("**/api/system/asf-installations*", unknown)
        page.locator("#проверить-установки-asf").click()
        expect(result).to_contain_text("Требования .NET не определены")
