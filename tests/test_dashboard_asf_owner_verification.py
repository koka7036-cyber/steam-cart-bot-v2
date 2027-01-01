"""Проверка владельца удалённого ASF через локальные привязки и fake IPC."""
from http.client import HTTPConnection
import json
from threading import Thread
from urllib.parse import urlsplit

import pytest

from scripts.browser_test_policy import bundled_chromium
from dashboard_local import создать_локальный_сервер
from services.asf_remote_instances import load_remote_instances

FIRST = "76561198000000001"
SECOND = "76561198000000002"
TOKEN = "synthetic-dashboard-test-token-123456"


class Response:
    status_code = 200
    headers = {}

    def __init__(self, value):
        self.value = value

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        yield json.dumps(self.value).encode()

    def close(self):
        pass


class Transport:
    def __init__(self):
        self.calls = []

    def get(self, url, **kwargs):
        path = urlsplit(url).path
        self.calls.append(path)
        assert kwargs["allow_redirects"] is False
        if path == "/Api/ASF":
            return Response({"Success": True, "Result": {"Version": "7.0.1.0"}})
        name = path.rsplit("/", 1)[-1]
        owner = FIRST if name == "One" else SECOND
        return Response({"Success": True, "Result": {
            name: {"IsConnectedAndLoggedOn": True, "s_SteamID": owner},
        }})

    def post(self, *args, **kwargs):
        pytest.fail("Команды ASF запрещены")


def test_dashboard_compares_local_owners_without_exposing_ids(tmp_path):
    config = tmp_path / "remote.json"
    config.write_text(json.dumps({"экземпляры": [{
        "id": "east", "название": "Восток", "адрес": "https://asf.example.test/Api/Command",
        "переменная_пароля": "ASF_REMOTE_EAST_PASSWORD", "боты": ["One", "Two", "Unknown", "Duplicate", "Invalid"],
    }]}), encoding="utf-8")
    (tmp_path / "steam_accounts.json").write_text(json.dumps({"accounts": {
        "one": {"asf_bot": "One", "steam_id": FIRST, "password": "private"},
        "two": {"asf_bot": "Two", "steam_id": "76561198000000003"},
        "duplicate1": {"asf_bot": "Duplicate", "steam_id": "76561198000000004"},
        "duplicate2": {"asf_bot": "duplicate", "steam_id": "76561198000000005"},
        "invalid": {"asf_bot": "Invalid", "steam_id": "invalid"},
    }}), encoding="utf-8")
    transport = Transport()
    registry = load_remote_instances(config, environment={"ASF_REMOTE_EAST_PASSWORD": "private-secret"},
                                     transport=transport)
    server, _ = создать_локальный_сервер(tmp_path, порт=0, токен=TOKEN, удалённые_экземпляры_asf=registry)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert not transport.calls
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            connection.request("GET", "/api/system/asf-remote-profiles?instance=east&bot=One&bot=Two&bot=Unknown&bot=Duplicate&bot=Invalid",
                               headers={"Authorization": "Bearer " + TOKEN})
            response = connection.getresponse()
            raw = response.read().decode()
            assert response.status == 200
        finally:
            connection.close()
        rows = json.loads(raw)["профили"]
        assert rows == [
            {"профиль": "One", "состояние": "подтверждено"},
            {"профиль": "Two", "состояние": "не_совпадает"},
            {"профиль": "Unknown", "состояние": "подключен, владелец не сверялся", "привязка": "нет привязки"},
            {"профиль": "Duplicate", "состояние": "подключен, владелец не сверялся", "привязка": "неоднозначная привязка"},
            {"профиль": "Invalid", "состояние": "подключен, владелец не сверялся", "привязка": "некорректная привязка"},
        ]
        assert transport.calls == ["/Api/ASF", "/Api/Bot/One", "/Api/Bot/Two", "/Api/Bot/Unknown",
                                   "/Api/Bot/Duplicate", "/Api/Bot/Invalid"]
        assert FIRST not in raw and SECOND not in raw and "private" not in raw
        transport.calls.clear()
        (tmp_path / "steam_accounts.json").write_text('{"accounts":{},"accounts":{}}', encoding="utf-8")
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            connection.request("GET", "/api/system/asf-remote-profiles?instance=east&bot=One",
                               headers={"Authorization": "Bearer " + TOKEN})
            response = connection.getresponse()
            assert response.status == 503
            response.read()
        finally:
            connection.close()
        assert not transport.calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

def test_demo_browser_shows_match_and_mismatch_only_after_selection():
    playwright = pytest.importorskip("playwright.sync_api")
    from dashboard_demo import создать_демо_сервер
    from browser_navigation import navigation_link
    from pathlib import Path

    server = создать_демо_сервер(порт=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as driver:
            if Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").exists():
                browser = driver.chromium.launch(channel="msedge")
            elif bundled_chromium() or Path(driver.chromium.executable_path).exists():
                browser = driver.chromium.launch()
            else:
                pytest.skip("Браузер Chromium или Edge не установлен")
            try:
                page = browser.new_page()
                requests = []
                errors = []
                page.on("request", lambda request: requests.append(request.url))
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/", wait_until="domcontentloaded")
                navigation_link(page, "Система ASF").click()
                page.get_by_role("button", name="Загрузить список", exact=True).click()
                page.get_by_label("DemoPrimary", exact=True).check()
                page.get_by_label("DemoSecondary", exact=True).check()
                assert not any("/asf-remote-profiles?" in url for url in requests)
                page.get_by_role("button", name="Проверить выбранные профили").click()
                result = page.locator("#результат-профилей-удалённого-asf")
                playwright.expect(result).to_contain_text("DemoPrimary — SteamID64 совпадает")
                playwright.expect(result).to_contain_text("DemoSecondary — SteamID64 не совпадает")
                assert not errors
                assert not any(FIRST in url or SECOND in url for url in requests)
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
