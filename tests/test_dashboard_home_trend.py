"""Проверки выбора дневного графика на главной в изолированном демо."""
import os
import re
import threading
from contextlib import contextmanager
from pathlib import Path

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
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                yield page
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_home_trend_orders_and_back_with_invalid_counts():
    with demo_page() as page:
        chart = page.locator("#обзор-динамика")
        selector = page.locator("#обзор-тренд-режим")
        expect(chart.locator("svg")).to_be_visible()
        state = {"count": 2}

        def finance(route):
            response = route.fetch()
            data = response.json()
            data["динамика"] = [
                {"дата": "2026-12-24", "заказов": state["count"], "выручка": "20", "прибыль": "5"},
                {"дата": "2026-12-25", "заказов": 4, "выручка": "40", "прибыль": "10"},
            ]
            route.fulfill(response=response, json=data)

        page.route("**/api/finance?*", finance)
        with page.expect_response("**/api/finance?*"):
            page.get_by_role("button", name="Обновить снимок").click()
        selector.select_option(label="Число заказов")
        expect(page.locator("#обзор-тренд-подпись")).to_have_text("Заказов")
        expect(chart.locator("svg")).to_have_attribute("aria-label", re.compile("заказ", re.I))
        expect(chart.locator("svg rect")).to_have_count(2)
        expect(chart.locator('svg g[role="listitem"]').first).to_have_attribute(
            "aria-label", "2026-12-24: заказов 2")
        invalid_counts = (-1, 1.5, None, "2", True)
        for index, invalid in enumerate(invalid_counts):
            state["count"] = invalid
            with page.expect_response("**/api/finance?*"):
                page.get_by_role("button", name="Обновить снимок").click()
            expect(chart.locator("svg")).to_have_count(0)
            expect(chart).to_contain_text(re.compile("недоступн|сверк", re.I))
            if index < len(invalid_counts) - 1:
                state["count"] = 2
                with page.expect_response("**/api/finance?*"):
                    page.get_by_role("button", name="Обновить снимок").click()
                expect(chart.locator("svg")).to_have_attribute("aria-label", re.compile("заказ", re.I))
        selector.select_option(label="Выручка и прибыль")
        expect(page.locator("#обзор-тренд-подпись")).to_have_text("Прибыль")
        expect(chart.locator("svg")).to_have_attribute("aria-label", re.compile("выручк", re.I))
        expect(chart.locator("svg rect")).to_have_count(4)
