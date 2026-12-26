"""Проверка сохранения и просмотра истории пробных цен в браузере."""
from browser_navigation import navigation_link
import os
from pathlib import Path
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright
from dashboard_demo import создать_демо_сервер


def test_pricing_proposal_history_in_dashboard():
    server = создать_демо_сервер(порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            for width in (1440, 390):
                page = browser.new_page(viewport={"width": width, "height": 900})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("dialog", lambda dialog: dialog.accept())
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                if width <= 700:
                    page.locator("#выбор-группы-навигации").select_option(label="Финансы")
                else:
                    group = page.locator('[data-nav-group="финансы"] .группа-переключатель')
                    if group.get_attribute("aria-expanded") == "false":
                        group.click()
                navigation_link(page, "Цены").click()
                for identity, value in (("целевая-маржа", "0.2"), ("комиссия-поставщика", "0"),
                                        ("предел-изменения", "100"), ("комиссия-funpay", "0.1"),
                                        ("комиссия-playerok", "0.15")):
                    page.locator("#" + identity).fill(value)
                page.locator("#режим-цены").select_option("safe")
                save = page.get_by_role("button", name="Сохранить пробный расчёт")
                expect(save).to_be_disabled()
                page.get_by_role("button", name="Сравнить сценарии площадок").click()
                expect(save).to_be_enabled()
                save.click()
                expect(page.locator("#статус-цен-площадок")).to_contain_text("сохранён")
                expect(page.locator("#строки-истории-цен tr")).not_to_have_count(0)
                expect(page.locator("#история-предложений-цен")).to_have_attribute("open", "")
                if width == 1440 and os.environ.get("DASHBOARD_SCREENSHOT_DIR"):
                    folder = Path(os.environ["DASHBOARD_SCREENSHOT_DIR"])
                    folder.mkdir(parents=True, exist_ok=True)
                    page.locator("#история-предложений-цен").screenshot(path=str(folder / "pricing-history.png"))
                page.locator("#целевая-маржа").fill("0.3")
                expect(save).to_be_disabled()
                assert not errors
                page.close()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
