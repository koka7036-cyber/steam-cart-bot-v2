"""Защищённые черновики Steam в локальной панели."""
from browser_navigation import navigation_link
import json
import threading
import urllib.error
import urllib.request

import pytest

from dashboard_local import создать_локальный_сервер


FIRST = {"steam_id": "76561198000000001", "asf_bot": "SafeFirst"}
SECOND = {"steam_id": "76561198000000002", "asf_bot": "SafeSecond"}
PATH = "/api/steam/profile-drafts"


@pytest.fixture
def panel(tmp_path, monkeypatch):
    import steam_asf

    def forbidden(*args, **kwargs):
        raise AssertionError("Обращение к ASF запрещено")

    monkeypatch.setattr(steam_asf, "_создать_read_only_клиент_asf_для_бота", forbidden)
    data = tmp_path / "data"
    project = tmp_path / "project"
    data.mkdir()
    project.mkdir()
    config = data / "steam_accounts.json"
    initial = json.dumps({"accounts": {"first": FIRST}, "active": "first"}).encode()
    config.write_bytes(initial)
    server, token = создать_локальный_сервер(data, порт=0, токен="local-profile-drafts-test-token-123",
                                             каталог_проекта=project)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    def post(body, status=200, *, auth=True, origin=None, mime="application/json", path=PATH):
        headers = {"Content-Type": mime}
        if auth:
            headers["Authorization"] = "Bearer " + token
        if origin is not None:
            headers["Origin"] = origin
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}" + path, data=raw, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            assert response.code == status
            assert response.headers["Cache-Control"] == "no-store"
            payload = response.read().decode()
        if config.is_file():
            assert config.read_bytes() == initial
        else:
            assert status == 503
        return json.loads(payload) if status == 200 else payload

    try:
        yield data, project, config, post
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


def test_draft_lifecycle_and_current_profile_conflicts(panel):
    _, project, _, post = panel
    initial = post({"действие": "snapshot"})
    assert initial["профили"] == []
    raw = json.dumps({"accounts": {"first": FIRST, "second": SECOND}, "active": "second"})
    preview = post(raw.encode(), path="/api/steam/account-import-preview")
    assert preview["профили"] == ["first", "second"]
    assert preview["строки"] == [["Уже есть"], []]
    request = {"действие": "import", "файл": raw, "выбраны": [1], "версия": initial["версия"]}
    added = post(request)
    assert [row["имя"] for row in added["профили"]] == ["second"]
    assert (project / "var" / "steam-profile-drafts.json").is_file()
    post(request, 409)
    changed = post({"действие": "labels", "имя": "second", "группа": "Склад", "роль": "Фарм",
                    "версия": added["версия"]})
    assert changed["профили"][0]["группа"] == "Склад"
    post({"действие": "remove", "имена": ["second"], "версия": added["версия"]}, 409)
    removed = post({"действие": "remove", "имена": ["second"], "версия": changed["версия"]})
    assert removed["профили"] == []
    request["версия"] = removed["версия"]
    request["выбраны"] = [0]
    post(request, 409)


def test_authentication_validation_and_source_failure(panel):
    _, _, config, post = panel
    initial = post({"действие": "snapshot"})
    post({"действие": "snapshot"}, 401, auth=False)
    post({"действие": "snapshot"}, 400, origin="https://outside.invalid")
    post({"действие": "snapshot"}, 400, mime="text/plain")
    post({"действие": "snapshot"}, 400, path=PATH + "?x=1")
    post('{"действие":"snapshot","действие":"snapshot"}'.encode(), 400)
    post({"действие": "snapshot", "extra": True}, 400)
    post(b" " * 140001, 400)
    unsafe = json.dumps({"accounts": {"second": {**SECOND, "password": "private-secret"}}})
    request = {"действие": "import", "файл": unsafe, "выбраны": [0], "версия": initial["версия"]}
    assert "private-secret" not in post(request, 400)
    config.unlink()
    config.mkdir()
    try:
        request["файл"] = json.dumps({"accounts": {"second": SECOND}})
        post(request, 503)
    finally:
        config.rmdir()


def test_storage_failure_is_not_reported_as_bad_input(panel):
    _, project, _, post = panel
    var = project / "var"
    var.mkdir(exist_ok=True)
    (var / "steam-profile-drafts.json").write_text("broken", encoding="utf-8")
    assert "недоступно" in post({"действие": "snapshot"}, 503)

def test_browser_stages_labels_and_removes_only_project_drafts(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    project = tmp_path / "project"
    data = tmp_path / "data"
    project.mkdir()
    data.mkdir()
    config = data / "steam_accounts.json"
    original = json.dumps({"accounts": {"first": FIRST}, "active": "first"}).encode()
    config.write_bytes(original)
    server, token = создать_локальный_сервер(data, порт=0, токен="local-profile-drafts-browser-token-123",
                                             каталог_проекта=project)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with playwright.sync_playwright() as driver:
            browser = driver.chromium.launch()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(f"http://127.0.0.1:{server.server_port}/#раздел-steam-аккаунты")
            page.locator("#форма-доступа summary").click()
            page.locator("#токен").fill(token)
            page.get_by_role("button", name="Обновить состояние").click()
            playwright.expect(page.locator("#сводка")).to_be_visible()
            assert not errors, errors
            navigation_link(page, "Профили Steam").click()
            area = page.locator("#импорт-профилей-steam")
            area.locator("summary").click()
            area.locator('input[type="file"]').set_input_files({
                "name": "profiles.json", "mimeType": "application/json",
                "buffer": json.dumps({"accounts": {"first": FIRST, "second": SECOND}}).encode(),
            })
            playwright.expect(area.locator("tbody tr")).to_have_count(2)
            checks = area.locator('tbody input[type="checkbox"]')
            playwright.expect(checks).to_have_count(1)
            box = checks.bounding_box()
            assert box and box["width"] <= 22 and box["height"] <= 22
            area.get_by_role("button", name="Загрузить черновики").click()
            playwright.expect(area.locator("[data-draft-status]")).to_contain_text("Черновиков загружено")
            checks.check()
            area.get_by_role("button", name="Сохранить выбранные в черновики").click()
            playwright.expect(area.locator("[data-draft-list] form")).to_have_count(1)
            form = area.locator("[data-draft-list] form")
            form.locator('input[name="группа"]').fill("Склад")
            form.locator('input[name="роль"]').fill("Фарм")
            form.get_by_role("button", name="Сохранить метки").click()
            playwright.expect(area.locator("[data-draft-status]")).to_contain_text("Изменения сохранены")
            form.get_by_role("button", name="Удалить черновик").click()
            playwright.expect(area.locator("[data-draft-list] form")).to_have_count(0)
            assert not errors
            assert config.read_bytes() == original
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)
