"""Проверки черновика FunPay на изолированной демонстрационной панели."""
import urllib.error

import pytest

from tests.test_store_assistants_dashboard import demo_server, request


def test_preview_is_authenticated_scoped_and_never_sent(monkeypatch):
    with demo_server(monkeypatch) as base:
        path = "/api/funpay/inbox/reply-preview"
        body = {"chat_id": "123456789", "товар_id": "DEMO-CARD-001", "язык": "ru"}
        result = request(base, path, body)
        assert result["состояние"] == "готово"
        assert result["сообщение_id"] == "3"
        assert result["ответ"].startswith("ДЕМО:")
        assert result["не_отправлено"] is True
        assert result["требуется_оператор"] is False
        for changes, auth, code in (
            ({}, False, 401),
            ({"chat_id": "01"}, True, 400),
            ({"товар_id": "missing"}, True, 404),
            ({"язык": "xx"}, True, 400),
            ({"вопрос": "подмена"}, True, 400),
            ({"chat_id": "999"}, True, 503),
        ):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(base, path, {**body, **changes}, authorized=auth)
            assert error.value.code == code


def test_preview_does_not_translate_unmatched_question(monkeypatch):
    with demo_server(monkeypatch) as base:
        result = request(base, "/api/funpay/inbox/reply-preview",
                         {"chat_id": "123456789", "товар_id": "DEMO-CARD-001", "язык": "en"})
        assert result["не_отправлено"] is True
        assert result["требуется_оператор"] is True
        assert result["ответ"] is None


def test_browser_funpay_reply_preview(monkeypatch):
    import os
    from pathlib import Path
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import expect, sync_playwright
    from browser_navigation import navigation_link

    with demo_server(monkeypatch) as base, sync_playwright() as driver:
        channel = os.environ.get("DASHBOARD_BROWSER_CHANNEL")
        browser = driver.chromium.launch(**({"channel": channel} if channel else {}))
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors, requests = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda req: requests.append((req.method, req.url)))
            page.goto(base + "/")
            navigation_link(page, "Каталог").click()
            page.locator("#показать-каталог").click()
            expect(page.locator("#faq-preview-product option").first).to_be_attached()
            navigation_link(page, "Сообщения покупателей").click()
            page.locator("#funpay-chat-id").fill("123456789")
            page.locator("#funpay-inbox-load").click()
            expect(page.locator("#funpay-inbox-status")).to_contain_text("Показано сообщений")
            page.locator("#funpay-reply-product").select_option("DEMO-CARD-001")
            page.locator("#funpay-reply-preview").click()
            expect(page.locator("#funpay-reply-answer")).to_contain_text("ДЕМО:")
            expect(page.locator("#funpay-reply-status")).to_contain_text("Проверьте")
            output = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if output:
                directory = Path(output)
                directory.mkdir(parents=True, exist_ok=True)
                page.locator("section", has=page.locator("#funpay-reply-form")).last.screenshot(
                    path=str(directory / "funpay-reply-preview.png"))
            page.locator("#funpay-reply-language").select_option("en")
            expect(page.locator("#funpay-reply-answer")).to_be_hidden()
            page.locator("#funpay-reply-preview").click()
            expect(page.locator("#funpay-reply-status")).to_contain_text("оператору")
            page.locator("#funpay-chat-id").fill("999")
            expect(page.locator("#funpay-reply-preview")).to_be_disabled()
            assert not errors
            assert all(url.startswith(base + "/") for _, url in requests)
            assert all(method == "GET" or url.endswith("/api/funpay/inbox/reply-preview")
                       for method, url in requests)
        finally:
            browser.close()
