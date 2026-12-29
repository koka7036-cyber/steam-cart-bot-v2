"""Проверки черновика FunPay на изолированной демонстрационной панели."""
import json
import re
import urllib.error
import urllib.request
from unittest.mock import Mock

import pytest

import dashboard_demo
from tests.test_store_assistants_dashboard import demo_server


BODY = {"chat_id": "123456789", "товар_id": "DEMO-CARD-001", "язык": "ru"}


def _snapshot(base):
    req = urllib.request.Request(
        base + "/api/funpay/inbox/messages?chat_id=" + BODY["chat_id"],
        headers={"Authorization": f"Bearer {dashboard_demo._ДЕМО_ТОКЕН}"},
    )
    with urllib.request.urlopen(req, timeout=3) as response:
        etag = response.headers["ETag"]
        assert re.fullmatch(r'"[0-9a-f]{64}"', etag)
        assert response.headers["Cache-Control"] == "no-store"
        return json.load(response), etag


def _preview(base, etag, *, authorized=True, expected=200, **changes):
    headers = {"Content-Type": "application/json"}
    if authorized:
        headers["Authorization"] = f"Bearer {dashboard_demo._ДЕМО_ТОКЕН}"
    if etag is not None:
        headers["If-Match"] = etag
    req = urllib.request.Request(base + "/api/funpay/inbox/reply-preview", headers=headers,
                                 data=json.dumps({**BODY, **changes}).encode())
    try:
        response = urllib.request.urlopen(req, timeout=3)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        assert response.status == expected
        return json.load(response) if expected == 200 else response.read()


@pytest.fixture
def tracked_demo(monkeypatch):
    create = dashboard_demo.создать_сервер
    readers = {}

    def capture(*args, **kwargs):
        for key in ("поставщик_чата_funpay", "поставщик_каталога", "поставщик_базы_ответов"):
            readers[key] = kwargs[key] = Mock(wraps=kwargs[key])
        return create(*args, **kwargs)

    monkeypatch.setattr(dashboard_demo, "создать_сервер", capture)
    with demo_server(monkeypatch) as base:
        yield base, readers


def test_preview_is_authenticated_scoped_and_never_sent(monkeypatch):
    with demo_server(monkeypatch) as base:
        _, etag = _snapshot(base)
        result = _preview(base, etag)
        assert result["состояние"] == "готово"
        assert result["сообщение_id"] == "3"
        assert result["ответ"].startswith("ДЕМО:")
        assert result["не_отправлено"] is True
        assert result["требуется_оператор"] is False
        _preview(base, etag, expected=503, chat_id="999")


def test_preview_rejects_bad_requests_before_reading_sources(tracked_demo):
    base, readers = tracked_demo
    _, etag = _snapshot(base)
    for reader in readers.values():
        reader.reset_mock()
    _preview(base, None, authorized=False, expected=401)
    _preview(base, None, expected=428)
    for invalid in ("*", "W/" + etag, etag[1:-1], etag + ", " + etag, '"short"'):
        _preview(base, invalid, expected=400)
    for changes in ({"chat_id": "01"}, {"язык": "xx"}, {"вопрос": "подмена"}):
        _preview(base, etag, expected=400, **changes)
    for reader in readers.values():
        reader.assert_not_called()
    _preview(base, etag, expected=404, товар_id="missing")
    readers["поставщик_чата_funpay"].assert_not_called()
    readers["поставщик_базы_ответов"].assert_not_called()


def test_preview_rejects_message_edits_and_new_messages_until_reloaded(tracked_demo):
    base, readers = tracked_demo
    snapshot, etag = _snapshot(base)
    chat = readers["поставщик_чата_funpay"]
    rows = snapshot["сообщения"]
    last = rows[-1]
    for changed in (
        [*rows[:-1], {**last, "текст": "Другой вопрос"}],
        [*rows[:-1], {**last, "отправитель": "ДЕМО: Магазин"}],
        [*rows, {**last, "сообщение_id": "4"}],
    ):
        chat.return_value = {**snapshot, "сообщения": changed}
        assert _preview(base, etag, expected=412) == b""
    _, refreshed = _snapshot(base)
    assert refreshed != etag
    assert _preview(base, refreshed)["сообщение_id"] == "4"


def test_preview_does_not_translate_unmatched_question(monkeypatch):
    with demo_server(monkeypatch) as base:
        _, etag = _snapshot(base)
        result = _preview(base, etag, язык="en")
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
            expect(page.locator("#funpay-reply-source")).to_have_value("auto")
            page.locator("#funpay-reply-source").select_option("approved")
            expect(page.locator("#funpay-reply-answer")).to_be_hidden()
            page.locator("#funpay-reply-preview").click()
            expect(page.locator("#funpay-reply-answer")).to_contain_text("ДЕМО:")
            output = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if output:
                directory = Path(output)
                directory.mkdir(parents=True, exist_ok=True)
                answer = page.locator("#funpay-reply-answer")
                answer.evaluate("node => node.scrollIntoView({block: 'end', behavior: 'instant'})")
                expect(answer).to_be_in_viewport(ratio=0.99)
                page.screenshot(path=str(directory / "funpay-reply-preview.png"), animations="disabled")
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


def test_browser_access_change_discards_delayed_playerok_and_clears_draft(monkeypatch):
    import os
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import expect, sync_playwright
    from browser_navigation import navigation_link

    with demo_server(monkeypatch) as base, sync_playwright() as driver:
        channel = os.environ.get("DASHBOARD_BROWSER_CHANNEL")
        browser = driver.chromium.launch(**({"channel": channel} if channel else {}))
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base + "/")
            navigation_link(page, "Сообщения покупателей").click()
            page.locator("#funpay-chat-id").fill(BODY["chat_id"])
            page.locator("#funpay-inbox-load").click()
            page.locator("#funpay-inbox-messages .playerok-message").filter(
                has_text="Как получить товар?"
            ).get_by_role("button", name="Перенести текст в черновик").click()
            question = page.locator("#faq-preview-question")
            answer = page.locator("#faq-preview-answer")
            expect(question).to_have_value("Как получить товар?")
            expect(page.locator("#inbox-origin")).to_contain_text("FunPay · чат 123456789 · сообщение 3")
            page.locator("#faq-preview-source").select_option("approved")
            page.locator("#faq-preview-submit").click()
            expect(answer).to_contain_text("ДЕМО:")

            page.locator("#faq-stage-load").click()
            expect(page.locator("#faq-stage-list")).to_be_enabled()
            expect(page.locator("#faq-stage-comparison")).not_to_be_empty()
            # Задержать сначала ответ со списком чатов, затем чтение тела ответа с сообщениями.
            page.evaluate("""() => {
                const fetchDemo = window.fetch.bind(window);
                const delays = new Set(['chats', 'messages']);
                window.fetch = async (...args) => {
                    const response = await fetchDemo(...args);
                    const path = new URL(response.url).pathname;
                    const name = path.split('/').pop();
                    if (!path.startsWith('/api/playerok/inbox/') || !delays.delete(name)) return response;
                    const data = await response.json();
                    const wait = () => new Promise(resolve => {
                        window.pendingInbox = {name, release: resolve};
                    });
                    if (name === 'chats') await wait();
                    response.json = async () => {
                        if (name === 'messages') await wait();
                        return data;
                    };
                    return response;
                };
            }""")
            refresh = page.locator("#обновить-чаты-playerok")
            chats = page.locator("#список-чатов-playerok")
            messages = page.locator("#сообщения-чата-playerok")
            chat = chats.get_by_role("button", name="Открыть чат ДЕМО: Покупатель")

            def change_access_and_release(name):
                page.wait_for_function("name => window.pendingInbox?.name === name", arg=name)
                page.locator("#токен").evaluate("""field => {
                    const original = field.value;
                    for (const value of ['another-demo-session', original]) {
                        field.value = value;
                        field.dispatchEvent(new Event('input', {bubbles: true}));
                    }
                }""")
                expect(refresh).to_be_enabled()
                page.evaluate("() => { window.pendingInbox.release(); delete window.pendingInbox; }")
                expect(chats).to_be_empty()
                expect(messages).to_have_text("Выберите чат после обновления списка.")
                expect(page.locator("#статус-чатов-playerok")).to_have_text("Список чатов ещё не загружался.")

            refresh.click()
            change_access_and_release("chats")
            expect(question).to_have_value("")
            expect(page.locator("#inbox-origin")).to_be_empty()
            expect(page.locator("#faq-stage-list")).to_be_disabled()
            expect(page.locator("#faq-stage-comparison")).to_be_empty()
            expect(answer).to_be_empty()
            expect(page.locator("#faq-preview-product")).to_have_value("")
            expect(page.locator("#faq-preview-submit")).to_be_disabled()
            expect(page.locator("#funpay-inbox-messages")).to_be_empty()
            refresh.click()
            chat.click()
            change_access_and_release("messages")
            refresh.click()
            chat.click()
            expect(messages).to_contain_text("Это синтетический пример")
            assert not errors
        finally:
            browser.close()


def test_browser_inbox_filters_products_and_stale_chat(tracked_demo):
    import os
    from pathlib import Path
    pytest.importorskip("playwright.sync_api")
    from playwright.sync_api import expect, sync_playwright
    from browser_navigation import navigation_link

    base, sources = tracked_demo
    with sync_playwright() as driver:
        channel = os.environ.get("DASHBOARD_BROWSER_CHANNEL")
        browser = driver.chromium.launch(**({"channel": channel} if channel else {}))
        try:
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            errors, calls = [], []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("request", lambda req: calls.append((req.method, req.url)))
            page.goto(base + "/")
            navigation_link(page, "Сообщения покупателей").click()
            page.locator("#funpay-index-load").click()
            page.locator("#funpay-index-list button").click()
            expect(page.locator("#funpay-index-list button")).to_have_attribute("aria-pressed", "true")
            sources["поставщик_чата_funpay"].assert_not_called()
            page.locator("#funpay-inbox-load").click()
            expect(page.locator("#funpay-inbox-status")).to_contain_text("Показано сообщений")
            query, product = page.locator("#inbox-product-query"), page.locator("#funpay-reply-product")
            query.fill("missing-test-product")
            query.press("Enter")
            expect(page.locator("#inbox-product-status")).to_contain_text("Совпадений нет")
            expect(product).to_be_disabled()
            query.fill("DEMO-CARD")
            query.press("Enter")
            product.select_option(BODY["товар_id"])
            expect(page.locator("#inbox-selected-code")).to_have_text(BODY["товар_id"])
            preview, answer = page.locator("#funpay-reply-preview"), page.locator("#funpay-reply-answer")
            preview.click()
            expect(answer).to_contain_text("ДЕМО:")
            page.locator("#обновить-чаты-playerok").click()
            page.locator("#список-чатов-playerok button").click()
            expect(page.locator("#сообщения-чата-playerok")).to_contain_text("Это синтетический пример")
            transfer = page.locator("#сообщения-чата-playerok").get_by_role("button", name="Перенести текст в черновик")
            expect(transfer).to_have_count(1)
            transfer.click()
            expect(page.locator("#inbox-origin")).to_contain_text("Playerok · чат DEMO-CHAT-001")
            page.locator("#faq-preview-question").fill("Вопрос оператора")
            expect(page.locator("#inbox-origin")).to_be_hidden()
            before = [url for _, url in calls if "/inbox/" in url]
            search = page.locator("#inbox-search")
            search.fill("demo1234")
            expect(page.locator("#inbox-search-summary")).to_contain_text("1 из 2")
            expect(page.locator("#список-чатов-playerok button")).to_be_hidden()
            search.fill("покупатель")
            expect(page.locator("#funpay-index-list button")).to_be_hidden()
            expect(page.locator("#список-чатов-playerok button")).to_be_visible()
            search.clear()
            page.locator("#inbox-unread").check()
            expect(page.locator("#inbox-unread-summary")).to_contain_text("— 1")
            page.locator('[data-inbox="playerok"]').click()
            expect(page.locator("#funpay-inbox")).to_be_hidden()
            expect(page.locator("#playerok-inbox")).to_be_visible()
            page.locator("#переключить-тему").click()
            output = os.environ.get("DASHBOARD_SCREENSHOT_DIR")
            if output:
                directory = Path(output)
                directory.mkdir(parents=True, exist_ok=True)
                page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
                page.screenshot(path=str(directory / "playerok-light.png"), animations="disabled")
            page.locator("#переключить-тему").click()
            page.locator('[data-inbox="both"]').click()
            expect(answer).to_be_visible()
            assert [url for _, url in calls if "/inbox/" in url] == before
            for width, height in ((1920, 1080), (2560, 1440), (1280, 800), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert page.locator(".inbox-column").evaluate_all(
                    "nodes => nodes.every(node => node.scrollWidth <= node.clientWidth + 1)")
                assert query.evaluate(
                    "node => Math.abs(node.getBoundingClientRect().bottom - "
                    "node.form.querySelector('button').getBoundingClientRect().bottom) < 2")
                if output and width in (1920, 2560, 390):
                    if width == 390:
                        answer.evaluate("node => node.scrollIntoView({block:'end',behavior:'instant'})")
                    page.screenshot(path=str(directory / f"inbox-{width}.png"), animations="disabled")
            original, _ = _snapshot(base)
            original["сообщения"][-1]["текст"] = "Новый вопрос"
            sources["поставщик_чата_funpay"].return_value = original
            preview.click()
            expect(page.locator("#funpay-inbox-status")).to_contain_text("Переписка изменилась")
            expect(answer).to_be_empty()
            expect(preview).to_be_disabled()
            expect(product).to_have_value("")
            expect(page.locator("#funpay-inbox-messages")).to_be_empty()
            page.locator("#funpay-inbox-load").click()
            expect(page.locator("#funpay-inbox-messages")).to_contain_text("Новый вопрос")
            assert not errors
            assert all(url.startswith(base + "/") for _, url in calls)
            assert all(method == "GET" or url.endswith("/api/funpay/inbox/reply-preview") for method, url in calls)
        finally:
            browser.close()

def test_auto_model_and_explicit_approved_are_scoped_to_fresh_chat(monkeypatch):
    from tests.test_store_assistants_dashboard import demo_server

    class Model:
        def __init__(self):
            self.calls = []

        def select(self, task, question, choices):
            self.calls.append((task, question))
            return choices[0][0]

    model = Model()
    with demo_server(monkeypatch, model) as base:
        _, etag = _snapshot(base)
        result = _preview(base, etag, источник="auto")
        assert result["источник"] == "local_ai" and result["не_отправлено"]
        assert result["ответ"].startswith("ДЕМО:")
        assert model.calls == [("buyer", "Как получить товар?")]
        result = _preview(base, etag, источник="approved")
        assert result["источник"] == "approved" and result["ответ"].startswith("ДЕМО:")
        _preview(base, '"'+("0" * 64)+'"', expected=412, источник="auto")
        _preview(base, etag, expected=400, источник="remote")
        assert len(model.calls) == 1
