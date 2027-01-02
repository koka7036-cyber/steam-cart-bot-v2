"""Проверка результата чтения модуля в изолированном интерфейсе."""
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from dashboard_local import создать_локальный_сервер
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_unconfirmed_plugin_read_explains_result(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    token = "synthetic-plugin-health-browser-token"
    server, _ = создать_локальный_сервер(
        root, порт=0, токен=token, каталог_проекта=root, рабочий_профиль=workspace,
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#состояние-снимка")).to_have_attribute("data-state", "ok")
            page.evaluate("location.hash = '#seller-plugins'")
            module = page.locator(".builtin-plugin").filter(has_text="FunPay · официальный API")
            module.get_by_role("button", name="Проверить чтение").click()
            expect(module).to_contain_text("Связь не подтверждена")
            expect(page.locator("#builtin-plugin-message")).to_contain_text("Связь не подтверждена")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()
