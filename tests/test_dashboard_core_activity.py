"""Проверки общего журнала ядра в HTTP API и на главной странице."""
import json
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest

from dashboard_demo import создать_демо_сервер
from services.sqlite_trading_read_model import ЗаписьДействияЯдра
from web_dashboard import создать_сервер


_TOKEN = "test-activity-token-0123456789abcdef"
_ROWS = (
    ЗаписьДействияЯдра("2026-12-24T12:00:00Z", "Товар добавлен на склад", "Склад"),
    ЗаписьДействияЯдра("2026-12-24T11:00:00Z", "Заказ принят торговым ядром", "Заказы"),
)


@contextmanager
def _serve(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def _get(base, path, token=_TOKEN):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request = urllib.request.Request(base + path, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=3)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.read().decode("utf-8")


@pytest.fixture(scope="module")
def activity_server():
    state = {"calls": [], "result": _ROWS}

    def provider(limit):
        state["calls"].append(limit)
        result = state["result"]
        if isinstance(result, Exception):
            raise result
        return result

    server = создать_сервер(lambda: None, _TOKEN, поставщик_действий_ядра=provider, порт=0)
    with _serve(server) as base:
        yield base, state


def test_activity_requires_auth_and_returns_only_public_fields(activity_server):
    base, state = activity_server
    state["calls"].clear()
    state["result"] = _ROWS
    path = "/api/core/activity?limit=3"
    assert _get(base, path, None)[0] == 401
    assert _get(base, path, "wrong-token")[0] == 401
    assert state["calls"] == []
    status, body = _get(base, path)
    assert status == 200
    assert json.loads(body) == {
        "лимит": 3,
        "действия": [
            {"дата_время": row.дата_время, "действие": row.действие, "область": row.область}
            for row in _ROWS
        ],
    }
    assert state["calls"] == [3]


@pytest.mark.parametrize("query", [
    "limit=", "limit=0", "limit=51", "limit=-1", "limit=abc",
    "limit=1&limit=2", "limit=003", "limit=1&other=2", "limit=%D9%A1",
])
def test_activity_rejects_invalid_query_without_reading_source(activity_server, query):
    base, state = activity_server
    state["calls"].clear()
    assert _get(base, "/api/core/activity?" + query)[0] == 400
    assert state["calls"] == []


def test_activity_distinguishes_empty_from_unavailable(activity_server):
    base, state = activity_server
    try:
        state["result"] = ()
        status, body = _get(base, "/api/core/activity")
        assert status == 200
        assert json.loads(body) == {"лимит": 5, "действия": []}
        for result in (None, RuntimeError("private-secret"), ({"details_json": "private-secret"},), _ROWS):
            state["result"] = result
            status, body = _get(base, "/api/core/activity?limit=1")
            assert status == 503
            assert "private-secret" not in body
    finally:
        state["result"] = _ROWS


def test_activity_without_provider_is_unavailable():
    server = создать_сервер(lambda: None, _TOKEN, порт=0)
    with _serve(server) as base:
        assert _get(base, "/api/core/activity?limit=3")[0] == 503


def test_home_activity_demo_and_error_states():
    playwright = pytest.importorskip("playwright.sync_api")
    server = создать_демо_сервер(порт=0)
    with _serve(server) as base, playwright.sync_playwright() as driver:
        # Используем системный Edge, если Chromium Playwright не установлен.
        options = {} if Path(driver.chromium.executable_path).exists() else {"channel": "msedge"}
        browser = driver.chromium.launch(**options)
        try:
            page = browser.new_page()
            activity_requests = []
            page.on("request", lambda req: activity_requests.append((req.method, req.url))
                    if "/api/core/activity" in req.url else None)
            page.goto(base + "/")
            rows = page.locator("#обзор-действия li")
            playwright.expect(rows.first).to_contain_text("Склад")
            assert 1 <= rows.count() <= 3
            playwright.expect(page.locator("#обзор-действия time").first).to_have_attribute("datetime", "2026-12-06T00:00:00Z")
            assert all(method == "GET" and url.endswith("/api/core/activity?limit=3")
                       for method, url in activity_requests)
            page.route("**/api/core/activity?*", lambda route: route.fulfill(
                status=200, json={"лимит": 3, "действия": []}))
            page.reload()
            playwright.expect(rows).to_have_text(["В журнале пока нет действий."])
            page.unroute("**/api/core/activity?*")
            page.route("**/api/core/activity?*", lambda route: route.fulfill(status=503, body=""))
            page.reload()
            playwright.expect(rows).to_have_text(["Журнал ядра временно недоступен."])
        finally:
            browser.close()
