"""Редактор реестра ASF проверяется без внешних IPC."""
from browser_navigation import navigation_link
from contextlib import contextmanager
from copy import deepcopy
from http.client import HTTPConnection
import json
from pathlib import Path
import threading

import pytest

from scripts.browser_test_policy import bundled_chromium
from services.asf_remote_store import ConflictRemoteAsfStore
from system_status import собрать_снимок
from web_dashboard import создать_сервер


TOKEN = "remote-editor-dashboard-test-token-00001"
ENTRY = {
    "id": "east", "название": "Восток",
    "адрес": "https://asf.example.test/Api/Command",
    "переменная_пароля": "ASF_REMOTE_EAST_PASSWORD", "боты": ["BotEast"],
}


class Store:
    def __init__(self):
        self.revision = 1
        self.entries = [deepcopy(ENTRY)]
        self.saves = 0

    def snapshot(self):
        return {"версия": f"{self.revision:064x}", "экземпляры": deepcopy(self.entries)}

    def save(self, entries, revision):
        if revision != self.snapshot()["версия"]:
            raise ConflictRemoteAsfStore("private conflict detail")
        if any(not isinstance(item, dict) or set(item) != set(ENTRY) or not item["id"] for item in entries):
            raise ValueError("private validation detail")
        self.saves += 1
        self.entries = deepcopy(entries)
        self.revision += 1
        return self.snapshot()


@contextmanager
def dashboard(store=None, mode="local_read_only", **kwargs):
    server = создать_сервер(
        lambda: собрать_снимок([]), TOKEN, порт=0, режим_панели=mode,
        автозагрузка_демо=mode == "demo", хранилище_удалённых_asf=store, **kwargs,
    )
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.02), daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def request(port, method="GET", body=None, headers=None, path="/api/system/asf-remote-config"):
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        if headers is None:
            headers = {"Authorization": f"Bearer {TOKEN}"}
            if body is not None:
                headers["Content-Type"] = "application/json"
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def payload(store, entries=None):
    return json.dumps({"версия": store.snapshot()["версия"], "экземпляры": entries if entries is not None else [ENTRY]}).encode()


def test_editor_auth_revision_and_no_external_calls():
    store = Store()
    checks = []
    with dashboard(store, проверка_удалённого_asf=lambda key: checks.append(key)) as port:
        assert request(port, headers={})[0] == 401
        assert request(port, "PUT", payload(store), headers={"Content-Type": "application/json"})[0] == 401
        status, body = request(port)
        assert status == 200 and json.loads(body) == store.snapshot()
        assert request(port, path="/api/system/asf-remote-config?extra=1")[0] == 400
        old = payload(store, [{**ENTRY, "название": "Новый"}])
        status, body = request(port, "PUT", old)
        assert status == 200 and json.loads(body)["экземпляры"][0]["название"] == "Новый"
        status, body = request(port, "PUT", old)
        assert status == 409 and b"private" not in body
        assert store.saves == 1 and not checks


@pytest.mark.parametrize("mode,configured", [("demo", True), ("local_read_only", False)])
def test_editor_unavailable_without_local_store(mode, configured):
    store = Store()
    with dashboard(store if configured else None, mode) as port:
        assert request(port)[0] == 409
        assert request(port, "PUT", payload(store))[0] == 409
    assert not store.saves


@pytest.mark.parametrize("change", ["origin", "type", "encoding", "oversize", "duplicate", "version", "extra", "invalid"])
def test_editor_rejects_bad_requests_without_disclosing_details(change):
    store = Store()
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    body = payload(store)
    if change == "origin":
        headers["Origin"] = "https://evil.example"
    elif change == "type":
        headers["Content-Type"] = "text/plain"
    elif change == "encoding":
        headers["Content-Encoding"] = "gzip"
    elif change == "oversize":
        body = b"x" * 65537
    elif change == "duplicate":
        body = ('{"версия":"' + store.snapshot()["версия"] + '","версия":"x","экземпляры":[]}').encode()
    elif change == "version":
        body = json.dumps({"версия": "private", "экземпляры": []}).encode()
    elif change == "extra":
        body = json.dumps({"версия": store.snapshot()["версия"], "экземпляры": [], "password": "private"}).encode()
    else:
        body = payload(store, [{"id": ""}])
    with dashboard(store) as port:
        status, response = request(port, "PUT", body, headers)
        assert status == 400 and b"private" not in response
    assert not store.saves


def test_editor_browser_edit_conflict_reload_and_remove():
    playwright = pytest.importorskip("playwright.sync_api")
    store = Store()
    with dashboard(store) as port, playwright.sync_playwright() as driver:
        if bundled_chromium() or Path(driver.chromium.executable_path).exists():
            browser = driver.chromium.launch()
        elif Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").exists():
            browser = driver.chromium.launch(channel="msedge")
        else:
            pytest.skip("Браузер Chromium или Edge не установлен")
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(TOKEN)
            page.get_by_role("button", name="Обновить состояние").click()
            page.locator("#сводка").wait_for(state="visible")
            navigation_link(page, "Система ASF").click()
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Загрузить настройки").click()
            fields = page.locator("#поля-удалённых-asf")
            playwright.expect(fields).to_be_visible()
            row = page.locator("#редактор-удалённых-asf fieldset").first
            playwright.expect(row.locator('[data-field="название"]')).to_have_value("Восток")
            row.locator('[data-field="название"]').fill("Мой сервер")
            page.get_by_role("button", name="Добавить экземпляр").click()
            second = page.locator("#редактор-удалённых-asf fieldset").nth(1)
            for key, value in {
                "id": "west", "название": "Запад",
                "адрес": "https://west.example.test/Api/Command",
                "переменная_пароля": "ASF_REMOTE_WEST_PASSWORD", "боты": "BotWest",
            }.items():
                second.locator(f'[data-field="{key}"]').fill(value)
            assert fields.evaluate("(el) => el.getBoundingClientRect().right <= window.innerWidth")
            page.get_by_role("button", name="Сохранить настройки").click()
            playwright.expect(page.locator("#статус-настроек-удалённых-asf")).to_contain_text("сохранены")
            assert len(store.entries) == 2 and store.entries[0]["название"] == "Мой сервер"
            row = page.locator("#редактор-удалённых-asf fieldset").first
            row.locator('[data-field="название"]').fill("Черновик")
            store.revision += 1
            page.get_by_role("button", name="Сохранить настройки").click()
            playwright.expect(page.locator("#статус-настроек-удалённых-asf")).to_contain_text("Черновик сохранён")
            playwright.expect(page.get_by_role("button", name="Сохранить настройки")).to_be_disabled()
            playwright.expect(row.locator('[data-field="название"]')).to_have_value("Черновик")
            page.once("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Загрузить настройки").click()
            playwright.expect(row.locator('[data-field="название"]')).to_have_value("Мой сервер")
            row.get_by_role("button", name="Удалить экземпляр").click()
            page.get_by_role("button", name="Сохранить настройки").click()
            playwright.expect(page.locator("#статус-настроек-удалённых-asf")).to_contain_text("сохранены")
            assert len(store.entries) == 1 and store.entries[0]["id"] == "west"
            assert not errors
        finally:
            browser.close()
