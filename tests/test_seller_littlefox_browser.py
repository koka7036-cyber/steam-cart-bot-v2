"""Выбор дальнего товара и запоздавший расчёт в изолированном окне."""
import asyncio
import os
import threading
from datetime import datetime, timezone

import pytest

pytest.importorskip("playwright.async_api")
from playwright.async_api import async_playwright, expect

from dashboard_local import создать_локальный_сервер
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_search_beyond_first_page_and_ignore_stale_preview(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    workspace.operations()._supplier_results["littlefox"] = {
        "count": 130, "currency": "RUB", "updated": datetime.now(timezone.utc).isoformat(),
        "offers": [{"id": str(i), "name": f"Карточка {i}", "price": "12.50", "stock": i}
                   for i in range(1, 131)]}
    token = "isolated-littlefox-browser-test-token"
    server, _ = создать_локальный_сервер(root, порт=0, токен=token, каталог_проекта=root,
                                         рабочий_профиль=workspace)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    async def scenario():
        async with async_playwright() as driver:
            browser = await driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = await browser.new_page()
            first_seen, release = asyncio.Event(), asyncio.Event()

            async def delay_first(route):
                body = route.request.post_data_json or {}
                if body.get("action") == "studio_preview" and body["draft"]["price"] == "20":
                    response = await route.fetch()
                    first_seen.set()
                    await release.wait()
                    await route.fulfill(response=response)
                else:
                    await route.continue_()

            await page.route("**/api/workspace", delay_first)
            await page.goto(f"http://127.0.0.1:{server.server_port}/")
            await page.locator("#форма-доступа").evaluate("element => element.open = true")
            await page.locator("#токен").fill(token)
            await page.get_by_role("button", name="Обновить состояние").click()
            await expect(page.locator("#состояние-снимка")).to_have_attribute("data-state", "ok")
            await page.goto(f"http://127.0.0.1:{server.server_port}/#студия-лотов")
            await page.locator("#форма-доступа").evaluate("element => element.open = true")
            await page.locator("#токен").fill(token)
            await page.get_by_role("button", name="Обновить состояние").click()
            await page.locator("#studio-refresh").click()
            await page.locator("#studio-source").select_option("littlefox")
            await page.locator("#studio-search").fill("Карточка 125")
            await page.locator("#studio-rows button").click()
            await expect(page.locator("#studio-offer-info")).to_contain_text("125")
            await page.locator("#studio-name").fill("Тест")
            await page.locator("#studio-description").fill("Описание")
            await page.locator("#studio-price").fill("20")
            await page.locator("#studio-fee").fill("0")
            await page.locator("#studio-form button[type=submit]").click()
            await asyncio.wait_for(first_seen.wait(), timeout=10)
            await page.locator("#studio-price").fill("30")
            await page.locator("#studio-form button[type=submit]").click()
            await expect(page.locator("#studio-preview")).to_contain_text("17.50")
            release.set()
            await page.wait_for_timeout(300)
            await expect(page.locator("#studio-preview")).to_contain_text("17.50")
            await expect(page.locator("#studio-save")).to_be_enabled()
            await browser.close()

    try:
        asyncio.run(scenario())
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()
