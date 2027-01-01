"""Выбор товара и связанного лота в синтетическом профиле без внешних запросов."""
import os
import threading
from datetime import datetime, timezone

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import expect, sync_playwright

from dashboard_local import создать_локальный_сервер
from services.seller_workspace import SellerWorkspace, initialize_workspace


def test_background_catalog_refresh_preserves_reviewed_binding(tmp_path):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    workspace.operations().sandbox_queue("seed")
    token = "isolated-binding-refresh-browser-test-token"
    server, _ = создать_локальный_сервер(root, порт=0, токен=token, каталог_проекта=root,
                                         рабочий_профиль=workspace)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page()
            page.add_init_script("""{
              const original=window.setInterval;
              window.setInterval=(callback,delay,...args)=>{
                if(delay===30000){window.testStudioTick=()=>callback(...args); return 0;}
                return original(callback,delay,...args);
              };
            }""")
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа").evaluate("element => element.open = true")
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            expect(page.locator("#состояние-снимка")).to_have_attribute("data-state", "ok")
            page.evaluate("location.hash = '#студия-лотов'")
            page.locator("#studio-binding-product").select_option("sandbox-queue-product")
            page.locator("#studio-binding-lot").select_option("sandbox-queue-product")
            page.locator("#studio-binding-read").click()
            expect(page.locator("#studio-binding-save")).to_be_enabled()
            status = page.locator("#studio-binding-status").text_content()
            # Обычное обновление может прийти одновременно с фоновым.
            # При неизменном локальном каталоге оно не должно сбрасывать проверку.
            page.evaluate("""() => {
              window.snapshotUpdates=0;
              const status = document.querySelector('#studio-snapshot-status');
              status.dataset.testSnapshotUpdates = '0';
              new MutationObserver(()=>{
                status.dataset.testSnapshotUpdates = String(++window.snapshotUpdates);
              }).observe(status, {childList:true});
            }""")
            def is_studio_status(response):
                return (response.url.endswith("/api/workspace") and response.request.method == "POST"
                        and response.request.post_data_json.get("action") == "studio_status")

            # Запускаем фоновый тик отдельно, чтобы он не мог подменить ответ на нажатие.
            with page.expect_response(is_studio_status) as background_response:
                page.evaluate("window.testStudioTick()")
            assert background_response.value.ok
            expect(page.locator('#studio-snapshot-status[data-test-snapshot-updates]:not([data-test-snapshot-updates="0"])')).to_be_attached()
            expect(page.locator("#studio-binding-status")).to_have_text(status)
            expect(page.locator("#studio-binding-save")).to_be_enabled()
            page.evaluate("document.querySelector('#studio-snapshot-status').dataset.testSnapshotUpdates = '0'")
            with page.expect_response(is_studio_status) as click_response:
                page.locator("#studio-refresh").click()
            assert click_response.value.ok
            expect(page.locator('#studio-snapshot-status[data-test-snapshot-updates]:not([data-test-snapshot-updates="0"])')).to_be_attached()
            expect(page.locator("#studio-binding-status")).to_have_text(status)
            expect(page.locator("#studio-binding-save")).to_be_enabled()
            # Изменился другой источник, выбранная привязка осталась прежней.
            workspace.operations()._supplier_results["littlefox"] = {
                "count": 1, "currency": "RUB", "updated": "2026-01-01T00:00:00+00:00",
                "offers": [{"id": "lf-1", "name": "Тест", "price": "1", "stock": 1}],
            }
            page.evaluate("document.querySelector('#studio-snapshot-status').dataset.testSnapshotUpdates = '0'")
            with page.expect_response(is_studio_status) as changed_response:
                page.evaluate("window.testStudioTick()")
            assert changed_response.value.ok
            expect(page.locator('#studio-snapshot-status[data-test-snapshot-updates]:not([data-test-snapshot-updates="0"])')).to_be_attached()
            page.locator("#studio-source").select_option("littlefox")
            expect(page.locator("#studio-source-status")).to_contain_text("предложений: 1")
            expect(page.locator("#studio-binding-product")).to_have_value("sandbox-queue-product")
            expect(page.locator("#studio-binding-lot")).to_have_value("sandbox-queue-product")
            expect(page.locator("#studio-binding-status")).to_have_text(status)
            expect(page.locator("#studio-binding-save")).to_be_enabled()
            page.locator("#studio-binding-units").fill("2")
            expect(page.locator("#studio-binding-save")).to_be_disabled()
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()


@pytest.mark.parametrize("viewport", [{"width": 1280, "height": 800}, {"width": 900, "height": 650}])
def test_source_search_link_and_unknown_stock(tmp_path, viewport):
    root = initialize_workspace(tmp_path / "profile", isolated=True)
    workspace = SellerWorkspace(root, isolated=True)
    workspace.operations().sandbox_queue("seed")
    workspace.operations()._supplier_results["littlefox"] = {
        "count": 70, "currency": "USD", "updated": datetime.now(timezone.utc).isoformat(),
        "offers": [{"id": "lf-125", "name": "Карточка", "price": "12.50", "stock": None},
                   {"id": "lf-126", "name": "Другая карточка", "price": "15", "stock": 4}]
                  + [{"id": f"lf-{n}", "name": f"Товар {n}", "price": "10", "stock": None}
                     for n in range(68)]}
    token = "isolated-studio-selection-browser-test-token"
    server, _ = создать_локальный_сервер(root, порт=0, токен=token, каталог_проекта=root,
                                         рабочий_профиль=workspace)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport=viewport)
            page.add_init_script("""{
              const original=window.setInterval;
              window.setInterval=(callback,delay,...args)=>original(callback,delay===30000?500:delay,...args);
            }""")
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
            page.locator("#studio-source").select_option("littlefox")
            expect(page.locator("#studio-source-status")).to_contain_text("предложений: 70")
            expect(page.locator("#studio-read")).to_be_disabled()
            expect(page.locator("#studio-count")).to_contain_text("из 70")
            page.locator("#studio-more").click()
            expect(page.locator("#studio-count")).to_contain_text("Показано 60 из 70")
            page.locator("#studio-more").click()
            expect(page.locator("#studio-count")).to_contain_text("Показано 70 из 70")
            page.locator("#studio-stock-filter").select_option("available")
            expect(page.locator("#studio-count")).to_contain_text("из 1")
            expect(page.locator("#studio-rows")).to_contain_text("Другая карточка")
            page.locator("#studio-stock-filter").select_option("unknown")
            expect(page.locator("#studio-rows")).to_contain_text("Карточка")
            page.locator("#studio-stock-filter").select_option("all")
            page.locator("#studio-search").fill("lf-125")
            expect(page.locator("#studio-count")).to_contain_text("из 1")
            expect(page.locator("#studio-rows")).to_contain_text("Неизвестен")
            page.locator("#studio-rows button").click()
            expect(page.locator("#studio-offer-info")).to_contain_text("остаток неизвестен")
            expect(page.locator("#studio-name")).to_have_value("Карточка")
            expect(page.locator("#studio-price-currency")).to_contain_text("USD")
            page.locator("#studio-description").fill("Описание")
            page.locator("#studio-price").fill("20")
            page.locator("#studio-fee").fill("0")
            page.locator("#studio-form button[type=submit]").click()
            expect(page.locator("#studio-preview")).to_contain_text("Наличие не подтверждено")
            expect(page.locator("#studio-preview")).to_contain_text("без конвертации")
            expect(page.locator("#studio-preview")).to_contain_text("закупка за количество 12.50 USD")
            # Фоновое чтение локального снимка обновляет каталог и сохраняет введённые поля.
            snapshot = workspace.operations()._supplier_results["littlefox"]
            snapshot["offers"].append({"id": "lf-new", "name": "Новый товар", "price": "9", "stock": 1})
            snapshot["count"] = 71
            expect(page.locator("#studio-source-status")).to_contain_text("предложений: 71")
            expect(page.locator("#studio-name")).to_have_value("Карточка")
            expect(page.locator("#studio-description")).to_have_value("Описание")
            expect(page.locator("#studio-price")).to_have_value("20")
            expect(page.locator("#studio-offer")).to_have_value("lf-125")
            page.locator("#studio-source").select_option("local")
            page.locator("#studio-search").fill("sandbox-queue-product")
            page.locator("#studio-rows button").click()
            expect(page.locator("#studio-lot")).to_have_value("sandbox-queue-product:FunPay")
            page.locator("#studio-search").fill("нет такого товара")
            expect(page.locator("#studio-count")).to_contain_text("Ничего не найдено")
            expect(page.locator("#studio-lot")).to_have_value("")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        workspace.close()
