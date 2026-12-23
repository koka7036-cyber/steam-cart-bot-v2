"""Импорт профилей в локальной панели. Конфигурация и активный профиль остаются на диске без изменений."""
import json
import threading
import urllib.error
import urllib.request
from unittest.mock import Mock

import pytest

from dashboard_local import создать_локальный_сервер


FIRST = {"steam_id": "76561198000000001", "asf_bot": "SafeFirst", "display_name": "Вымышленный профиль"}
SECOND = {"steam_id": "76561198000000002", "asf_bot": "SafeSecond"}
PATH = "/api/steam/account-import-preview"


@pytest.fixture
def import_panel(tmp_path, monkeypatch):
    import steam_asf

    client = Mock(side_effect=AssertionError("Не должно быть обращения к ASF"))
    monkeypatch.setattr(steam_asf, "_создать_read_only_клиент_asf_для_бота", client)
    config = tmp_path / "steam_accounts.json"
    config.write_text(json.dumps({"active": "private-first", "accounts": {"private-first": FIRST}}), encoding="utf-8")
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-profile-import-preview-only")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"

    def post(data, status=200, *, auth=True, mime="application/json", path=PATH, origin=None):
        before = {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
        headers = {"Content-Type": mime}
        if origin is not None:
            headers["Origin"] = origin
        if auth:
            headers["Authorization"] = "Bearer " + token
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        request = urllib.request.Request(base + path, headers=headers, data=body)
        try:
            response = urllib.request.urlopen(request, timeout=4)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            assert response.code == status
            assert response.headers["Cache-Control"] == "no-store"
            text = response.read().decode()
        assert {p: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()} == before
        assert all(secret not in text for secret in ("private-", "76561198", "SafeFirst", "SafeSecond", "Вымышленный"))
        return json.loads(text) if status == 200 else None

    try:
        yield config, post
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        client.assert_not_called()


def test_import_preview_distinguishes_new_same_and_conflict_without_mutation(import_panel):
    config, post = import_panel
    same = post({"accounts": {"private-first": FIRST, "private-next": SECOND}, "active": "private-next"})
    assert same["режим"] == "local_read_only" and same["источник"] == "загружен"
    assert same["строки"] == [["Уже есть"], []]
    conflict = post({"accounts": {"private-extra": {**SECOND, "asf_bot": "safefirst"}}})
    assert "ASF" in " ".join(conflict["строки"][0])
    config.rename(config.with_suffix(".offline"))
    empty = post({"accounts": {"private-first": FIRST}})
    assert empty["источник"] == "нет_файла" and empty["строки"] == [[]]
    assert not config.exists()


def test_import_preview_rejects_bad_access_secrets_duplicates_and_oversize(import_panel):
    _, post = import_panel
    valid = {"accounts": {"private-first": FIRST}}
    post(valid, 401, auth=False)
    post(valid, 400, origin="https://outside.invalid")
    post(valid, 400, path=PATH + "?mode=apply")
    post(valid, 400, mime="text/plain")
    for raw in (b'{"accounts":{},"accounts":{}}', b'{"active":null}', b'{"accounts":', b' ' * 65537,
                {**valid, "apply": True}, {"accounts": {"private-one": {**FIRST, "password": "private-secret"}}}):
        post(raw, 400)


def test_import_preview_never_assumes_invalid_current_configuration_empty(import_panel):
    config, post = import_panel
    for raw in ('{"accounts":', json.dumps({"accounts": {"a": FIRST, "b": {"asf_bot": "private-unknown"}}})):
        config.write_text(raw, encoding="utf-8")
        post({"accounts": {"private-next": SECOND}}, 503)
