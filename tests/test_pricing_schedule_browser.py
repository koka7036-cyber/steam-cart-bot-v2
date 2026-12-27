"""Проверка расписания пробных цен в панели."""
from browser_navigation import navigation_link
import os
from pathlib import Path
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright
from dashboard_demo import создать_демо_сервер


def test_pricing_schedule_in_dashboard():
    server = создать_демо_сервер(порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            group = page.locator('[data-nav-group="автоматизация"] .группа-переключатель')
            if group.get_attribute("aria-expanded") == "false":
                group.click()
            navigation_link(page, "Автоматизация").click()
            page.get_by_role("button", name="Обновить расписания").click()
            expect(page.locator("#статус-расписаний")).to_contain_text("Включено 0")
            expect(page.locator("#статус-планировщика")).to_have_text("Не подтверждено")
            def show_worker(route):
                response = route.fetch()
                payload = response.json()
                payload["worker"] = {"state": worker_state, "fresh": 1 if worker_state == "active" else 0,
                                     "last_seen": 100}
                route.fulfill(response=response, json=payload)
            page.route("**/api/automation/pricing-schedules", show_worker)
            for worker_state, label in (("active", "Есть свежий сигнал"), ("stale", "Сигнал устарел"),
                                        ("stopped", "Остановлен")):
                page.get_by_role("button", name="Обновить расписания").click()
                expect(page.locator("#статус-планировщика")).to_have_text(label)
                expect(page.locator("#сигнал-планировщика")).to_contain_text("Последний сигнал")
            page.unroute("**/api/automation/pricing-schedules", show_worker)
            page.get_by_role("button", name="Сохранить расписание").click()
            expect(page.locator("#список-расписаний li")).to_have_count(1)
            def show_failure(route):
                response = route.fetch()
                payload = response.json()
                payload["schedules"][0].update(last_error="source_unavailable", error_at=100, retry_at=160)
                route.fulfill(response=response, json=payload)
            page.route("**/api/automation/pricing-schedules", show_failure)
            page.get_by_role("button", name="Обновить расписания").click()
            expect(page.locator("#список-расписаний")).to_contain_text("Источник недоступен")
            page.unroute("**/api/automation/pricing-schedules", show_failure)
            page.get_by_role("button", name="Выполнить один готовый расчёт").click()
            expect(page.locator("#история-расписаний li")).to_have_count(1)
            page.get_by_role("button", name="Показать расчёт").click()
            expect(page.locator("#результат-расписания")).not_to_be_empty()
            page.get_by_role("button", name="Изменить", exact=True).click()
            page.locator("#включено-расписание").uncheck()
            page.get_by_role("button", name="Сохранить расписание").click()
            expect(page.locator("#список-расписаний")).to_contain_text("выключено")
            assert not errors
            if os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                folder.mkdir(parents=True, exist_ok=True)
                page.locator("section", has=page.locator("#форма-расписания")).last.screenshot(
                    path=str(folder / "pricing-schedule.png"),
                    style=".верхняя-панель { position: static !important; } .пропустить-к-содержимому { display: none !important; }")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
