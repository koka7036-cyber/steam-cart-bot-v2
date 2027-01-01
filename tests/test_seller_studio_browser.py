"""Проверка подготовки и имитации изменения лота в изолированном профиле."""
import os
import sqlite3
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from dashboard_local import создать_локальный_сервер
from services.seller_studio import SellerStudio
from services.seller_workspace import SellerWorkspace, initialize_workspace


@pytest.mark.parametrize("viewport", [(1440, 900), (960, 640), (720, 600)])
def test_seller_navigation_routes_and_remembers_page(tmp_path, viewport):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    token = "isolated-navigation-browser-test-token"
    server, _ = создать_локальный_сервер(root, порт=0, токен=token, каталог_проекта=root,
                                         рабочий_профиль=workspace)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width": viewport[0], "height": viewport[1]})
            url = f"http://127.0.0.1:{server.server_port}/"

            def unlock():
                page.locator("#форма-доступа").evaluate("element => element.open = true")
                page.locator("#токен").fill(token)
                page.get_by_role("button", name="Обновить состояние").click()
                expect(page.locator("#состояние-снимка")).to_have_attribute("data-state", "ok")

            page.goto(url)
            unlock()
            nav = page.get_by_role("navigation", name="Основная навигация")
            primary = nav.locator('[data-nav-group="основное"]')
            routes = [("Главная", "рабочий-стол"), ("Товары и лоты", "студия-лотов"),
                      ("Заказы", "раздел-заказы"), ("Переписка", "seller-messages"),
                      ("Склад", "раздел-склад"), ("Финансы", "раздел-финансы"),
                      ("Плагины", "seller-plugins"), ("Настройки", "раздел-настройки")]
            for name, route in routes:
                link = primary.get_by_role("link", name=name, exact=True)
                link.focus()
                page.keyboard.press("Enter")
                expect(page.locator(f'[data-page="{route}"]')).to_be_visible()
                expect(link).to_have_attribute("aria-current", "page")
            # Новый запуск без адреса раздела возвращает последний выбранный экран.
            assert page.evaluate("localStorage.getItem('steam-cart-page')") == "раздел-настройки"
            page.goto(url)
            assert page.evaluate("localStorage.getItem('steam-cart-page')") == "раздел-настройки", page.url
            unlock()
            expect(page.locator('[data-page="раздел-настройки"]')).to_be_visible()
            expect(page.get_by_role("link", name="Подключения и настройки магазина")).to_be_visible()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()


def test_seller_prepares_and_confirms_synthetic_listing(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    workspace.operations().sandbox_queue("seed")
    token = "isolated-studio-browser-test-token"
    server, _ = создать_локальный_сервер(root, порт=0, токен=token, каталог_проекта=root,
                                         рабочий_профиль=workspace)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#состояние-снимка")).to_have_attribute("data-state", "ok")
            page.goto(f"http://127.0.0.1:{server.server_port}/#студия-лотов")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#studio-refresh").click()
            page.locator("#studio-offer").select_option("sandbox-queue-product")
            page.locator("#studio-lot").select_option("sandbox-queue-product:FunPay")
            page.locator("#studio-name").fill("Тестовый лот")
            page.locator("#studio-description").fill("Тестовое описание")
            page.locator("#studio-price").fill("3")
            # Комиссия обязательна, нулевое значение должно быть введено явно.
            assert page.locator("#studio-fee").evaluate("element => element.validity.valueMissing")
            page.locator("#studio-form button[type=submit]").click()
            expect(page.locator("#studio-preview")).to_be_empty()
            page.locator("#studio-fee").fill("0")
            page.locator("#studio-quantity").fill("2")
            page.locator("#studio-form button[type=submit]").click()
            expect(page.locator("#studio-preview")).to_contain_text("Прибыль за количество")
            expect(page.locator("#studio-preview")).to_contain_text("закупка за количество")
            page.locator("#studio-save").click()
            page.get_by_role("button", name="Подготовить изменение цены и остатка").click()
            page.get_by_role("button", name="Подтвердить имитацию изменения").click()
            expect(page.locator("#studio-actions")).to_contain_text("Имитация выполнена")
            # Проверяем отправку формы учёта на локальный имитатор маршрута.
            submitted = []

            def finance_route(route):
                body = route.request.post_data_json
                if body.get("action") != "finance_confirm":
                    route.continue_()
                    return
                submitted.append(body)
                route.fulfill(json={"ok": True})

            page.route("**/api/workspace", finance_route)
            page.evaluate("location.hash = '#раздел-финансы'")
            form = page.locator("#studio-finance-confirm")
            expect(form).to_be_visible()
            form.locator("[name=platform]").select_option("FunPay")
            form.locator("[name=currency]").select_option("RUB")
            form.locator("[name=product]").select_option("sandbox-queue-product")
            for name, value in {"order_id": "test-123",
                                "revenue": "100", "cost": "50,25", "commission": "10",
                                "refunds": "0", "expenses": "0", "evidence": "receipt-123"}.items():
                form.locator(f"[name={name}]").fill(value)
            form.get_by_role("button", name="Подтвердить и записать").click()
            expect(page.locator("#studio-finance-result")).to_contain_text("записана")
            assert submitted == [{"action": "finance_confirm", "confirm": True, "data": {
                "platform": "FunPay", "currency": "RUB", "order_id": "test-123", "product": "sandbox-queue-product",
                "revenue": "100", "cost": "50.25", "commission": "10", "refunds": "0",
                "expenses": "0", "evidence": "receipt-123"}}]
            browser.close()
        with sqlite3.connect(SellerStudio(workspace).path) as db:
            assert db.execute("SELECT COUNT(*), MAX(revision) FROM sandbox_listings").fetchone() == (1, 1)
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()


def test_studio_retains_selection_and_marks_stale_snapshot(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    workspace.operations().sandbox_queue("seed")
    token = "isolated-studio-snapshot-test-token"
    server, _ = создать_локальный_сервер(root, порт=0, токен=token, каталог_проекта=root,
                                         рабочий_профиль=workspace)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#studio-overview-status")).to_contain_text("обновлён")
            page.get_by_role("link", name="Товары и лоты", exact=True).click()
            page.locator("#studio-offer").select_option("sandbox-queue-product")
            page.locator("#studio-lot").select_option("sandbox-queue-product:FunPay")
            page.locator("#studio-search").fill("sandbox-queue")
            expect(page.locator("#studio-offer")).to_have_value("sandbox-queue-product")
            expect(page.locator("#studio-lot")).to_have_value("sandbox-queue-product:FunPay")
            page.locator("#studio-search").fill("нет такого товара")
            expect(page.locator("#studio-offer")).to_have_value("")
            expect(page.locator("#studio-lot")).to_have_value("")
            expect(page.locator("#studio-binding-read")).to_be_disabled()
            page.get_by_role("link", name="Главная", exact=True).click()

            def fail_snapshot(route):
                if route.request.method == "POST" and route.request.post_data_json.get("action") == "studio_status":
                    route.fulfill(status=503, json={"error": "Тестовый сбой"})
                else:
                    route.continue_()

            page.route("**/api/workspace", fail_snapshot)
            page.locator("#обновить-снимок").click()
            expect(page.locator("#studio-overview-status")).to_contain_text("могут быть устаревшими")
            expect(page.locator("#studio-overview-status")).to_have_attribute("data-state", "error")
            expect(page.locator("#studio-overview .studio-tile").first).to_be_visible()
            page.unroute("**/api/workspace", fail_snapshot)
            page.locator("#обновить-снимок").click()
            expect(page.locator("#studio-overview-status")).to_contain_text("обновлён")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()
