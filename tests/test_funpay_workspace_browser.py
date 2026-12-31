"""Рабочий экран FunPay через локальный HTTP-вход с имитацией API."""
import os
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from dashboard_local import создать_локальный_сервер
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_sandbox_actions_wait_for_previous_request(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    token = "synthetic-queue-browser-token-0000000000"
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
            page.locator('[data-workspace-tab="operations"]').click()
            pending = []

            def hold(route):
                body = route.request.post_data_json if route.request.method == "POST" else None
                if isinstance(body, dict) and body.get("action") == "sandbox_queue":
                    pending.append(route)
                else:
                    route.continue_()

            page.route("**/api/workspace", hold)
            page.locator("#operations-seed").click()
            expect(page.locator("#operations-process")).to_be_disabled()
            expect(page.locator("#operations-deliver")).to_be_disabled()
            assert len(pending) == 1
            pending.pop().continue_()
            expect(page.locator("#operations-test-result")).to_contain_text("Готовы:")
            expect(page.locator("#operations-process")).to_be_enabled()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()


def test_official_catalog_search_and_order_read(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile")
    workspace = SellerWorkspace(root)
    monkeypatch.setattr(workspace, "secret", lambda service: "synthetic-session" if service in
                        ("funpay_official", "littlefox") else "")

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
            expect(page.locator("#operations-start")).to_be_hidden()
            page.get_by_role("button", name="Заказы и сверка").click()
            expect(page.locator("#operations-start")).to_be_visible()
            expect(page.locator("#operations-process-local")).not_to_be_checked()
            hold = {"active": True}

            def hold_route(route):
                body = route.request.post_data_json if route.request.method == "POST" else None
                if not isinstance(body, dict):
                    route.continue_()
                    return
                if body.get("action") == "operations_playerok_retry":
                    assert body == {"action": "operations_playerok_retry", "order": "test-42", "confirm": True}
                    hold["active"] = False
                    route.fulfill(json={"ok": True})
                elif body.get("action") == "operations_status":
                    response = route.fetch()
                    data = response.json()
                    data["playerok_holds"] = {"test-42": "lot_unverified"} if hold["active"] else {}
                    route.fulfill(response=response, json=data)
                else:
                    route.continue_()

            page.route("**/api/workspace", hold_route)
            page.on("dialog", lambda dialog: dialog.accept())
            page.locator("#operations-refresh").click()
            expect(page.locator("#operations-playerok-holds")).to_contain_text("test-42")
            expect(page.locator("#operations-playerok-holds")).to_contain_text("Лот не подтверждён")
            page.get_by_role("button", name="Разрешить повторное чтение").click()
            expect(page.locator("#operations-playerok-holds")).to_be_empty()
            page.unroute("**/api/workspace", hold_route)
            page.get_by_role("button", name="Чтение площадок").click()
            expect(page.locator("#operations-start")).to_be_hidden()
            page.locator("#workspace-funpay-official-catalog").click()
            expect(page.locator("#workspace-funpay-games")).to_contain_text("Карточки")
            page.locator("#workspace-funpay-search").fill("нет такого раздела")
            expect(page.locator("#workspace-funpay-page")).to_contain_text("разделов: 0")
            page.locator("#workspace-funpay-order-id").fill("ABC123")
            page.locator("#workspace-funpay-official-order button").click()
            expect(page.locator("#workspace-market-results")).to_contain_text("ABC123")
            expect(page.locator("#workspace-market-results")).to_contain_text("количество: 2")
            page.get_by_role("button", name="Поставщики", exact=True).click()
            page.locator("#supplier-source").select_option("littlefox")
            expect(page.locator("#supplier-refresh-start")).to_be_disabled()
            requests = []

            def refresh_route(route):
                body = route.request.post_data_json
                if body.get("action") not in ("supplier_refresh_start", "supplier_refresh_stop"):
                    route.continue_()
                    return
                requests.append(body)
                running = body["action"] == "supplier_refresh_start"
                route.fulfill(json={"supplier_refresh": {"littlefox": {
                    "running": running, "state": "Обновление не удалось. Повтор позже." if running else "Выключено"}}})

            page.route("**/api/workspace", refresh_route)
            page.on("dialog", lambda dialog: dialog.accept())
            page.locator("#supplier-refresh-confirm").check()
            page.locator("#supplier-refresh-start").click()
            expect(page.locator("#supplier-refresh-state")).to_contain_text("Обновление не удалось")
            page.locator("#supplier-refresh-stop").click()
            expect(page.locator("#supplier-refresh-state")).to_contain_text("Выключено")
            assert requests == [
                {"action": "supplier_refresh_start", "source": "littlefox", "currency": "RUB", "confirm": True},
                {"action": "supplier_refresh_stop", "source": "littlefox"}]
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()
