"""Проверка источника вопроса Playerok без сети и отправки сообщений."""
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

import pytest

import dashboard_demo
from tests.test_store_assistants_dashboard import FakeModel, demo_server


def _snapshot(base, chat="DEMO-CHAT-001"):
    request = urllib.request.Request(
        base + "/api/playerok/inbox/messages?chat_id=" + chat,
        headers={"Authorization": "Bearer " + dashboard_demo._ДЕМО_ТОКЕН},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response), response.headers["ETag"][1:-1]


def _preview(base, body, *, authorized=True):
    headers = {"Content-Type": "application/json"}
    if authorized:
        headers["Authorization"] = "Bearer " + dashboard_demo._ДЕМО_ТОКЕН
    request = urllib.request.Request(base + "/api/catalog/faq-preview", headers=headers,
                                     data=json.dumps(body).encode())
    try:
        response = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        raw = response.read()
        return response.status, json.loads(raw) if response.status == 200 else raw


def _body(version):
    return {"товар_id": "DEMO-CARD-001", "вопрос": "Как получить товар?", "источник": "approved",
            "язык": "ru", "playerok_источник": {"чат_id": "DEMO-CHAT-001",
            "сообщение_id": "DEMO-MESSAGE-001", "версия": version}}


def test_selected_playerok_question_is_rechecked_before_preview(monkeypatch):
    with demo_server(monkeypatch, FakeModel()) as base:
        snapshot, version = _snapshot(base)
        assert snapshot["сообщения"][0]["текст"] == "Как получить товар?"
        body = _body(version)
        for source in ("approved", "local_ai"):
            body["источник"] = source
            status, result = _preview(base, body)
            assert status == 200 and result["ответ"].startswith("ДЕМО:") and result["не_отправлено"]
        assert _preview(base, body, authorized=False)[0] == 401
        assert _preview(base, {**body, "вопрос": "Изменённый вопрос"})[0] == 412
        assert _preview(base, {**body, "playerok_источник": {
            **body["playerok_источник"], "сообщение_id": "other",
        }})[0] == 412
        assert _preview(base, {**body, "playerok_источник": {
            **body["playerok_источник"], "версия": "0" * 64,
        }})[0] == 412
        for invalid in (None, {}, {"чат_id": "x"}, {**body["playerok_источник"], "версия": "bad"},
                        {**body["playerok_источник"], "чат_id": "x\n"}):
            assert _preview(base, {**body, "playerok_источник": invalid})[0] == 400


def test_changed_playerok_snapshot_rejects_old_question(monkeypatch):
    original = dashboard_demo.создать_сервер
    changed = False

    def create(*args, **kwargs):
        provider = kwargs["поставщик_чата_playerok"]

        def read(view, chat_id):
            result = provider(view, chat_id)
            if changed and view == "сообщения":
                result["сообщения"][-1]["текст"] = "Новое сообщение магазина"
            return result

        kwargs["поставщик_чата_playerok"] = read
        return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", create)
    with demo_server(monkeypatch) as base:
        _, version = _snapshot(base)
        changed = True
        assert _preview(base, _body(version))[0] == 412
        _, fresh = _snapshot(base)
        assert fresh != version
        assert _preview(base, _body(fresh))[0] == 200


def test_browser_playerok_transfer_checks_source(monkeypatch):
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import expect, sync_playwright
    from browser_navigation import navigation_link

    with demo_server(monkeypatch) as base, sync_playwright() as driver:
        browser = driver.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(base + "/")
            navigation_link(page, "Каталог").click()
            page.locator("#показать-каталог").click()
            navigation_link(page, "Сообщения покупателей").click()
            page.locator("#обновить-чаты-playerok").click()
            page.get_by_role("button", name="Открыть чат ДЕМО: Покупатель").click()
            page.get_by_role("button", name="Перенести текст в черновик").first.click()
            page.locator("#faq-preview-product").select_option("DEMO-CARD-001")
            page.locator("#faq-preview-source").select_option("approved")
            page.locator("#faq-preview-submit").click()
            expect(page.locator("#faq-preview-answer")).to_contain_text("ДЕМО:")
            screenshot_root = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if screenshot_root:
                directory = Path(screenshot_root)
                directory.mkdir(parents=True, exist_ok=True)
                page.locator("section[aria-labelledby='faq-preview-title']").screenshot(
                    path=str(directory / "playerok-faq-source.png"), animations="disabled",
                )
            page.route("**/api/catalog/faq-preview", lambda route: route.fulfill(status=412))
            page.locator("#faq-preview-submit").click()
            expect(page.locator("#faq-preview-status")).to_contain_text("Переписка Playerok изменилась")
            expect(page.locator("#faq-preview-answer")).to_be_empty()
            page.locator("#faq-preview-question").fill("Вопрос изменён вручную")
            expect(page.locator("#inbox-origin")).to_be_hidden()
        finally:
            browser.close()
