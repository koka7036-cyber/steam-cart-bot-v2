"""Проверки выбора чатов FunPay из локального журнала без запросов к площадке."""
from browser_navigation import navigation_link
import json
import threading
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import pytest

from system_status import КомпонентСостояния, Состояние, собрать_снимок
from web_dashboard import создать_сервер


TOKEN = "funpay-index-test-token-000000000000000000000000"
CHAT = "123456789"


def _index():
    return {"источник": "локальный_журнал", "чаты": [
        {"чат_id": CHAT, "заказы": ["AB1234", "CD5678"], "число_заказов": 2, "изменено": 1700000000},
    ]}


def _start(index, messages=None):
    snapshot = собрать_снимок([КомпонентСостояния("магазин", Состояние.ОК)])
    server = создать_сервер(lambda: snapshot, TOKEN, порт=0, поставщик_индекса_чатов_funpay=index,
                           поставщик_чата_funpay=messages or (lambda chat: {"чат_id": chat, "сообщения": []}))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _stop(server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def _get(server, path, token=TOKEN, method="GET"):
    request = urllib.request.Request(
        f"http://127.0.0.1:{server.server_port}" + path,
        headers={"Authorization": f"Bearer {token}"} if token else {}, method=method,
    )
    try:
        response = urllib.request.urlopen(request, timeout=3)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.read(), response.headers


def test_index_requires_authorization_and_rejects_parameters_and_writes():
    calls = []
    server, thread = _start(lambda: calls.append(True) or _index())
    try:
        path = "/api/funpay/inbox/chats"
        assert _get(server, path, token="")[0] == 401
        assert _get(server, path + "?limit=1")[0] == 400
        assert _get(server, path, method="POST")[0] == 405
        assert calls == []
        status, body, headers = _get(server, path)
        assert status == 200 and json.loads(body) == _index()
        assert headers["Cache-Control"] == "no-store"
        assert calls == [True]
    finally:
        _stop(server, thread)


@pytest.mark.parametrize("bad", [
    {"источник": "нет_файла", "чаты": _index()["чаты"]},
    {"источник": "локальный_журнал", "чаты": _index()["чаты"] * 2},
    {"источник": "локальный_журнал", "чаты": [{"чат_id": "01", "заказы": ["AB1234"], "число_заказов": 1, "изменено": None}]},
    {"источник": "локальный_журнал", "чаты": [{"чат_id": CHAT, "заказы": ["AB1234"], "число_заказов": True, "изменено": None}]},
    {"источник": "локальный_журнал", "чаты": [{"чат_id": CHAT, "заказы": ["AB1234", "AB1234"], "число_заказов": 2, "изменено": None}]},
    {"источник": "локальный_журнал", "чаты": [{"чат_id": CHAT, "заказы": ["AB1234"], "число_заказов": 1, "изменено": None, "token": "private"}]},
    {"источник": "локальный_журнал", "чаты": [{"чат_id": CHAT, "заказы": ["AB1234"], "число_заказов": 1, "изменено": True}]},
], ids=["missing-file", "duplicate-chat", "invalid-id", "boolean-count", "duplicate-order", "extra-field", "boolean-time"])
def test_invalid_index_is_not_exposed(bad):
    server, thread = _start(lambda: bad)
    try:
        status, body, _ = _get(server, "/api/funpay/inbox/chats")
        assert status == 503 and b"private" not in body
    finally:
        _stop(server, thread)


def test_missing_or_failed_index_is_unavailable():
    def failed():
        raise ValueError("private credential")
    for provider in (None, failed):
        server, thread = _start(provider)
        try:
            status, body, _ = _get(server, "/api/funpay/inbox/chats")
            assert status == 503 and b"private" not in body
        finally:
            _stop(server, thread)


def test_browser_selects_local_chat_without_loading_messages():
    playwright = pytest.importorskip("playwright.sync_api")
    calls = []
    server, thread = _start(lambda: calls.append("index") or _index(),
                            lambda chat: calls.append(chat) or {"чат_id": chat, "сообщения": []})
    try:
        with playwright.sync_playwright() as driver:
            try:
                browser = driver.chromium.launch()
            except playwright.Error as error:
                if "Executable doesn't exist" in str(error):
                    pytest.skip("Chromium Playwright не установлен")
                raise
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(TOKEN)
            page.get_by_role("button", name="Обновить состояние").click()
            playwright.expect(page.locator("#сводка")).to_be_visible()
            navigation_link(page, "Сообщения покупателей").click()
            assert calls == []
            page.get_by_role("button", name="Загрузить список чатов").click()
            choice = page.get_by_role("button", name="Выбрать чат " + CHAT)
            playwright.expect(choice).to_contain_text("AB1234")
            date = choice.locator("time")
            playwright.expect(date).to_have_attribute("datetime", "2023-11-14T22:13:20.000Z")
            playwright.expect(date).to_contain_text("Последняя дата заказа")
            page.set_viewport_size({"width": 390, "height": 844})
            playwright.expect(choice).to_be_visible()
            assert page.locator("#funpay-index-list").evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
            assert choice.evaluate("(el) => el.scrollWidth <= el.clientWidth + 1")
            assert calls == ["index"]
            choice.click()
            playwright.expect(page.locator("#funpay-chat-id")).to_have_value(CHAT)
            assert calls == ["index"]
            page.get_by_role("button", name="Загрузить переписку").click()
            playwright.expect(page.locator("#funpay-inbox-status")).to_contain_text("Показано сообщений")
            assert calls == ["index", CHAT]
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill("changed-token")
            playwright.expect(choice).to_have_count(0)
            page.locator("#токен").fill(TOKEN)
            page.evaluate("""payload => {
              const original = window.fetch;
              window.fetch = (...args) => {
                if (args[0] === '/api/funpay/inbox/chats') {
                  return new Promise(resolve => {
                    window.finishIndex = () => resolve(new Response(JSON.stringify(payload), {status: 200}));
                  });
                }
                return original(...args);
              };
            }""", _index())
            page.get_by_role("button", name="Загрузить список чатов").click()
            page.wait_for_function("typeof window.finishIndex === 'function'")
            page.locator("#токен").fill("changed-again")
            page.evaluate("window.finishIndex()")
            playwright.expect(page.locator("#funpay-index-status")).to_have_text("Список ещё не загружен.")
            playwright.expect(choice).to_have_count(0)
            assert errors == []
            browser.close()
    finally:
        _stop(server, thread)
