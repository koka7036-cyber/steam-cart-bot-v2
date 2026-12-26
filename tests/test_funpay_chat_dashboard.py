"""Проверки просмотра чата FunPay без обращения к площадке."""
from browser_navigation import navigation_link
import json
import threading
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import pytest

from system_status import КомпонентСостояния, Состояние, собрать_снимок
from web_dashboard import создать_сервер

TOKEN = "funpay-inbox-test-token-000000000000000000000000"
CHAT = "123456789"


def _start(provider, **kwargs):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(lambda: snapshot, TOKEN, порт=0, поставщик_чата_funpay=provider, **kwargs)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _stop(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def _get(server, path, token=TOKEN, method="GET"):
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}{path}",
        headers={"Authorization": f"Bearer {token}"} if token else {},
        method=method,
    )
    try:
        response = urllib.request.urlopen(request, timeout=3)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.read(), response.headers


def _payload(chat=CHAT):
    return {"чат_id": chat, "сообщения": [{
        "сообщение_id": "42", "отправитель": "Покупатель",
        "текст": "Есть товар?", "дата": "",
    }]}


def test_authentication_validation_and_no_write_methods():
    calls = []
    server, thread = _start(lambda chat: calls.append(chat) or _payload(chat))
    try:
        path = "/api/funpay/inbox/messages"
        assert _get(server, path + "?chat_id=" + CHAT, token="")[0] == 401
        for query in ("", "?chat_id=", "?chat_id=0", "?chat_id=01", "?chat_id=abc",
                      "?chat_id=123&chat_id=456", "?chat_id=123&extra=x",
                      "?chat_id=1234567890123456", "?chat_id=%D0%BA"):
            assert _get(server, path + query)[0] == 400
        assert _get(server, path + "?chat_id=" + CHAT, method="POST")[0] == 405
        assert calls == []
        status, body, headers = _get(server, path + "?chat_id=" + CHAT)
        assert status == 200 and json.loads(body) == _payload()
        assert headers["Cache-Control"] == "no-store"
        assert calls == [CHAT]
    finally:
        _stop(server, thread)


@pytest.mark.parametrize("bad", [
    {"чат_id": "999", "сообщения": []},
    {"чат_id": CHAT, "сообщения": [{"сообщение_id": "1", "отправитель": "x", "текст": "x", "дата": "", "token": "private"}]},
    {"чат_id": CHAT, "сообщения": _payload()["сообщения"] * 2},
    {"чат_id": CHAT, "сообщения": _payload()["сообщения"] * 25},
    {"чат_id": CHAT, "сообщения": [{"сообщение_id": "1", "отправитель": "x", "текст": "x" * 2001, "дата": ""}]},
], ids=["other-chat", "extra-field", "duplicate-id", "too-many", "long-text"])
def test_invalid_provider_payload_is_not_exposed(bad):
    server, thread = _start(lambda _: bad)
    try:
        status, body, _ = _get(server, "/api/funpay/inbox/messages?chat_id=" + CHAT)
        assert status == 503
        assert b"private" not in body
    finally:
        _stop(server, thread)


def test_missing_or_failed_provider_is_unavailable():
    def fail(_):
        raise RuntimeError("private credential")
    for provider in (None, fail):
        server, thread = _start(provider)
        try:
            status, body, _ = _get(server, "/api/funpay/inbox/messages?chat_id=" + CHAT)
            assert status == 503 and b"private" not in body
        finally:
            _stop(server, thread)


def test_browser_loads_only_on_request_and_confirms_draft_replacement():
    playwright = pytest.importorskip("playwright.sync_api")
    calls = []
    def history(chat):
        calls.append(chat)
        result = _payload(chat)
        result["сообщения"].append({"сообщение_id": "43", "отправитель": "Продавец", "текст": "Здравствуйте", "дата": ""})
        return result
    server, thread = _start(history)
    try:
        with playwright.sync_playwright() as driver:
            try:
                browser = driver.chromium.launch()
            except playwright.Error as error:
                if "Executable doesn't exist" in str(error):
                    pytest.skip("Chromium Playwright не установлен")
                raise
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            requests = []
            errors = []
            page.on("request", lambda request: requests.append((request.method, urlsplit(request.url).path)))
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(TOKEN)
            page.get_by_role("button", name="Обновить состояние").click()
            playwright.expect(page.locator("#сводка")).to_be_visible()
            navigation_link(page, "Сообщения покупателей").click()
            assert calls == []
            page.locator("#funpay-chat-id").fill(CHAT)
            assert calls == []
            page.get_by_role("button", name="Загрузить переписку").click()
            playwright.expect(page.locator("#funpay-inbox-messages")).to_contain_text("Есть товар?")
            assert calls == [CHAT]
            assert page.locator("#funpay-inbox-messages").get_by_role("button", name="Перенести текст в черновик").count() == 1
            question = page.get_by_label("Вопрос покупателя")
            question.fill("Старый вопрос")
            page.locator("#funpay-inbox-messages").get_by_role("button", name="Перенести текст в черновик").click()
            playwright.expect(question).to_have_value("Старый вопрос")
            page.locator("#funpay-inbox-messages").get_by_role("button", name="Подтвердить замену вопроса").click()
            playwright.expect(question).to_have_value("Есть товар?")
            assert [request for request in requests if request[1].startswith("/api/funpay/")] == [
                ("GET", "/api/funpay/inbox/messages")
            ]
            assert errors == []
            browser.close()
    finally:
        _stop(server, thread)
