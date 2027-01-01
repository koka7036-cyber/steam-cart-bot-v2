"""Проверки удалённых ASF без подключения к реальным экземплярам."""
from browser_navigation import navigation_link
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import threading

import pytest

from scripts.browser_test_policy import bundled_chromium
from system_status import собрать_снимок
from web_dashboard import создать_сервер


TOKEN = "remote-asf-dashboard-test-token-00001"
INSTANCES = [
    {"id": "home", "название": "Домашний ASF", "боты": ["BotOne", "BotTwo"]},
    {"id": "office", "название": "Рабочий ASF", "боты": []},
]


@contextmanager
def dashboard(**callbacks):
    server = создать_сервер(lambda: собрать_снимок([]), TOKEN, порт=0, **callbacks)
    worker = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.02), daemon=True)
    worker.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


def request(port, path, *, token=TOKEN):
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_remote_asf_requires_auth_and_checks_only_on_explicit_request():
    calls = []

    def check(identifier):
        calls.append(identifier)
        return {"состояние": "доступен", "версия": "7.0.1.0"}

    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES, проверка_удалённого_asf=check) as port:
        for path in ("/api/system/asf-remote-instances", "/api/system/asf-remote-status?instance=home"):
            assert request(port, path, token=None)[0] == 401
            assert request(port, path, token="wrong")[0] == 401
        code, body = request(port, "/api/system/asf-remote-instances")
        assert code == 200
        assert json.loads(body) == {"экземпляры": INSTANCES}
        assert calls == []
        code, body = request(port, "/api/system/asf-remote-status?instance=home")
        assert code == 200
        assert json.loads(body) == {"состояние": "доступен", "версия": "7.0.1.0"}
        assert calls == ["home"]


@pytest.mark.parametrize("query", [
    "", "?instance=", "?instance=home&instance=office", "?instance=home&extra=1",
    "?instance=http%3A%2F%2Fexample.com", "?instance=..", "?instance=home%0A",
    "?instance=%FF", "?instance=home&bad", "?instance=" + "a" * 65,
])
def test_invalid_status_query_never_checks(query):
    calls = []
    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES,
                   проверка_удалённого_asf=lambda identifier: calls.append(identifier)) as port:
        assert request(port, "/api/system/asf-remote-status" + query)[0] == 400
        assert not calls


def test_unknown_instance_and_list_query_are_rejected():
    calls = []
    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES,
                   проверка_удалённого_asf=lambda identifier: calls.append(identifier)) as port:
        assert request(port, "/api/system/asf-remote-status?instance=unknown")[0] == 404
        assert request(port, "/api/system/asf-remote-instances?url=private")[0] == 400
        assert not calls


def test_no_configuration_is_reported_without_network():
    with dashboard() as port:
        code, body = request(port, "/api/system/asf-remote-instances")
        assert code == 200
        assert json.loads(body) == {"экземпляры": []}
        assert request(port, "/api/system/asf-remote-status?instance=home")[0] == 404


@pytest.mark.parametrize("instances", [
    [{"id": "home", "название": "Дом", "боты": [], "url": "https://private.example"}],
    [{"id": "home", "название": "https://private.example", "боты": []}],
    [{"id": "home", "название": "Дом", "боты": ["private-password"]}],
    [{"id": "home", "название": "Дом", "боты": "Bot"}],
    [INSTANCES[0], INSTANCES[0]],
])
def test_invalid_public_fields_fail_closed(instances):
    with dashboard(поставщик_удалённых_asf=lambda: instances) as port:
        code, body = request(port, "/api/system/asf-remote-instances")
        assert code == 503
        assert b"private" not in body


@pytest.mark.parametrize("status", [
    {"состояние": "доступен", "версия": "https://private.example"},
    {"состояние": "доступен", "версия": "7.0.1.0", "password": "private"},
    {"состояние": "private", "версия": None},
    None,
])
def test_invalid_status_does_not_expose_provider_data(status):
    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES,
                   проверка_удалённого_asf=lambda _: status) as port:
        code, body = request(port, "/api/system/asf-remote-status?instance=home")
        assert code == 503
        assert b"private" not in body


def test_provider_exception_does_not_expose_secrets():
    def fail(_):
        raise RuntimeError("https://private.example password=secret")

    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES, проверка_удалённого_asf=fail) as port:
        code, body = request(port, "/api/system/asf-remote-status?instance=home")
        assert code == 503
        assert b"private" not in body and b"secret" not in body


@pytest.mark.parametrize("state", ["доступен", "недоступен", "нет доступа", "неверный ответ"])
def test_supported_status_states(state):
    version = "7.0.1.0" if state == "доступен" else None
    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES,
                   проверка_удалённого_asf=lambda _: {"состояние": state, "версия": version}) as port:
        code, body = request(port, "/api/system/asf-remote-status?instance=home")
        assert code == 200
        assert json.loads(body) == {"состояние": state, "версия": version}


def test_remote_asf_browser_explicit_check():
    playwright = pytest.importorskip("playwright.sync_api")
    calls = []

    def check(identifier):
        calls.append(identifier)
        return {"состояние": "доступен", "версия": "7.0.1.0"}

    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES, проверка_удалённого_asf=check) as port:
        with playwright.sync_playwright() as driver:
            if bundled_chromium() or Path(driver.chromium.executable_path).exists():
                browser = driver.chromium.launch()
            elif Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").exists():
                browser = driver.chromium.launch(channel="msedge")
            else:
                pytest.skip("Браузер Chromium или Edge не установлен")
            try:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
                page.locator("#форма-доступа summary").click()
                page.locator("#токен").fill(TOKEN)
                page.get_by_role("button", name="Обновить состояние").click()
                page.locator("#сводка").wait_for(state="visible")
                navigation_link(page, "Система ASF").click()
                page.get_by_role("button", name="Загрузить список", exact=True).click()
                playwright.expect(page.locator("#боты-удалённого-asf")).to_contain_text("BotOne")
                assert not calls
                page.locator("#удалённый-экземпляр-asf").select_option("office")
                page.get_by_role("button", name="Проверить доступность", exact=True).click()
                playwright.expect(page.locator("#состояние-удалённого-asf")).to_contain_text("7.0.1.0")
                assert calls == ["office"]
            finally:
                browser.close()

def test_remote_profile_inspection_auth_validation_and_redaction():
    calls = []

    def inspect(identifier, bots):
        calls.append((identifier, bots))
        return {"id": identifier, "состояние": "доступен", "версия": "7.0.1.0",
                "профили": [{"профиль": bot, "состояние": "подключен, владелец не сверялся",
                            "совпадает": None} for bot in bots]}

    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES,
                   проверка_профилей_удалённого_asf=inspect) as port:
        path = "/api/system/asf-remote-profiles"
        assert request(port, path + "?instance=home&bot=BotOne", token=None)[0] == 401
        for query in ("", "?instance=home", "?instance=home&bot=BotOne&bot=botone",
                      "?instance=home&bot=../x", "?instance=home&bot=BotOne&extra=x",
                      "?instance=home&bot=%FF", "?instance=home&bot="):
            assert request(port, path + query)[0] == 400
        assert request(port, path + "?instance=home&bot=Other")[0] == 404
        assert not calls
        status, body = request(port, path + "?instance=home&bot=BotTwo&bot=BotOne")
        assert status == 200
        assert calls == [("home", ["BotTwo", "BotOne"])]
        assert json.loads(body)["профили"][0] == {
            "профиль": "BotTwo", "состояние": "подключен, владелец не сверялся",
        }


def test_remote_profile_inspection_rejects_unexpected_provider_fields():
    def invalid(identifier, bots):
        return {"id": identifier, "состояние": "доступен", "версия": None,
                "профили": [{"профиль": bots[0], "состояние": "ошибка проверки",
                             "совпадает": None, "password": "private-secret"}]}

    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES,
                   проверка_профилей_удалённого_asf=invalid) as port:
        status, body = request(port, "/api/system/asf-remote-profiles?instance=home&bot=BotOne")
        assert status == 503
        assert b"private-secret" not in body


def test_remote_profile_inspection_browser_is_explicit():
    playwright = pytest.importorskip("playwright.sync_api")
    calls = []

    def inspect(identifier, bots):
        calls.append((identifier, bots))
        return {"id": identifier, "состояние": "доступен", "версия": "7.0.1.0",
                "профили": [{"профиль": bot, "состояние": "подключен, владелец не сверялся",
                            "совпадает": None} for bot in bots]}

    with dashboard(поставщик_удалённых_asf=lambda: INSTANCES,
                   проверка_профилей_удалённого_asf=inspect) as port:
        with playwright.sync_playwright() as driver:
            if Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe").exists():
                browser = driver.chromium.launch(channel="msedge")
            elif bundled_chromium() or Path(driver.chromium.executable_path).exists():
                browser = driver.chromium.launch()
            else:
                pytest.skip("Браузер Chromium или Edge не установлен")
            try:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
                page.locator("#форма-доступа summary").click()
                page.locator("#токен").fill(TOKEN)
                page.get_by_role("button", name="Обновить состояние").click()
                page.locator("#сводка").wait_for(state="visible")
                navigation_link(page, "Система ASF").click()
                page.get_by_role("button", name="Загрузить список", exact=True).click()
                page.get_by_label("BotTwo", exact=True).check()
                assert not calls
                page.get_by_role("button", name="Проверить выбранные профили").click()
                playwright.expect(page.locator("#результат-профилей-удалённого-asf")).to_contain_text(
                    "BotTwo — подключен, владелец не сверялся"
                )
                assert calls == [("home", ["BotTwo"])]
            finally:
                browser.close()
