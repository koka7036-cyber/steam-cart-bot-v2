"""Рабочий экран FunPay через локальный HTTP-вход с имитацией API."""
import os
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from dashboard_local import создать_локальный_сервер
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_official_catalog_search_and_order_read(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile")
    workspace = SellerWorkspace(root)
    monkeypatch.setattr(workspace, "secret", lambda service: "synthetic-session" if service == "funpay_official" else "")

    class Client:
        def __init__(self, key):
            assert key == "synthetic-session"

        def catalog(self):
            return {"locale": "ru", "games": [{"game_id": 1, "name": "Steam", "sections": [
                {"type_id": "game", "local_id": 2, "name": "Карточки"}]}]}

        def orders(self, uids, *, include):
            return {uids[0]: {"order_uid": uids[0], "status": "paid", "currency": "RUB",
                              "amount": "10", "type_data": {"amount": "2"}}}

        def close(self):
            pass

    monkeypatch.setattr("funpay_official_api.FunPayOfficialClient", Client)
    token = "synthetic-funpay-workspace-browser-token"
    server, _ = создать_локальный_сервер(root, порт=0, токен=token, каталог_проекта=root,
                                         рабочий_профиль=workspace)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/#подключение-магазина")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#состояние-снимка")).to_have_attribute("data-state", "ok")
            page.locator("#workspace-funpay-official-catalog").click()
            expect(page.locator("#workspace-funpay-games")).to_contain_text("Карточки")
            page.locator("#workspace-funpay-search").fill("нет такого раздела")
            expect(page.locator("#workspace-funpay-page")).to_contain_text("разделов: 0")
            page.locator("#workspace-funpay-order-id").fill("ABC123")
            page.locator("#workspace-funpay-official-order button").click()
            expect(page.locator("#workspace-market-results")).to_contain_text("ABC123")
            expect(page.locator("#workspace-market-results")).to_contain_text("количество: 2")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()
