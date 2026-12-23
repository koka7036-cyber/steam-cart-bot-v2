"""Пробный импорт Steam живёт в памяти одной демонстрации."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import threading
import urllib.error
import urllib.request

from dashboard_demo import _ДЕМО_ТОКЕН, создать_демо_сервер
from dashboard_local import создать_локальный_сервер


TRIAL = "/api/steam/account-import-demo"
ACCOUNTS = "/api/steam/accounts"
PREVIEW = {"действие": "сравнить"}


@contextmanager
def panel(root=None):
    if root is None:
        server = создать_демо_сервер(порт=0)
        token = _ДЕМО_ТОКЕН
    else:
        server, token = создать_локальный_сервер(root, порт=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(data=None, *, path=TRIAL, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = "Bearer " + token
        body = data if isinstance(data, bytes) or data is None else json.dumps(data).encode()
        query = urllib.request.Request(f"http://127.0.0.1:{server.server_port}" + path, headers=headers, data=body)
        try:
            response = urllib.request.urlopen(query, timeout=4)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            assert response.headers["Cache-Control"] == "no-store"
            text = response.read().decode()
            return response.status, json.loads(text) if response.status == 200 else text

    try:
        yield request
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_preview_apply_and_undo_are_scoped_to_one_server_and_one_revision():
    with panel() as api, panel() as other:
        initial = api(path=ACCOUNTS)[1]
        status, preview = api(PREVIEW)
        assert status == 200 and preview["состояние"] == "готово"
        assert preview["профили"] == ["ДЕМО: Хранилище", "ДЕМО: Витрина"]
        assert initial == api(path=ACCOUNTS)[1] == other(path=ACCOUNTS)[1]
        apply = {"действие": "добавить", "версия": preview["версия"]}
        assert other(apply)[0] == 409
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(api, [apply, apply]))
        assert sorted(code for code, _ in outcomes) == [200, 409]
        saved = api(PREVIEW)[1]
        assert saved["состояние"] == "добавлено" and saved["версия"] != preview["версия"]
        assert other(path=ACCOUNTS)[1] == initial
        accounts = api(path=ACCOUNTS)[1]["аккаунты"]
        assert accounts[:2] == initial["аккаунты"]
        assert [p["имя"] for p in accounts[2:]] == ["demo-storage", "demo-showcase"]
        assert all("резервы_ядра" not in p for p in accounts[2:])
        assert api({"действие": "добавить", "версия": saved["версия"]})[0] == 409
        preview_path = "/api/steam/account-import-preview"
        packet = {"accounts": {"alt": {"steam_id": "DEMO-STEAM-003", "asf_bot": "DemoStorage"}}}
        assert len(api(packet, path=preview_path)[1]["строки"][0]) == 2
        undo = {"действие": "отменить", "версия": saved["версия"]}
        assert api(undo)[1]["состояние"] == "готово"
        assert api(undo)[0] == api(apply)[0] == 409
        assert api(path=ACCOUNTS)[1] == initial
        assert api(packet, path=preview_path)[1]["строки"] == [[]]


def test_demo_import_never_accepts_arbitrary_data_or_local_operations(tmp_path):
    with panel(tmp_path) as local, panel() as api:
        before = list(tmp_path.iterdir())
        assert local(PREVIEW)[0] == 404
        assert local({"действие": "добавить", "версия": "0"*32})[0] == 404
        assert list(tmp_path.iterdir()) == before
        assert api(PREVIEW, auth=False)[0] == 401
        assert api(PREVIEW, path=TRIAL + "?apply=1")[0] == 400
        for data in ({**PREVIEW, "accounts": {}}, {"действие": "добавить"},
                     {"действие": "отменить", "версия": 1}, {"действие": "неизвестно"},
                     '{"действие":"сравнить","действие":"сравнить"}'.encode()):
            assert api(data)[0] == 400
        assert len(api(path=ACCOUNTS)[1]["аккаунты"]) == 2


def test_new_demo_profile_cannot_use_another_accounts_responses():
    with panel() as api:
        version = api(PREVIEW)[1]["версия"]
        assert api({"действие": "добавить", "версия": version})[0] == 200
        for profile in ("demo-storage", "demo-showcase", "unknown-demo"):
            for action in ("inventory", "asf-status", "asf-farming-status", "asf-identity-check"):
                code, result = api({"профиль": profile}, path="/api/steam/" + action)
                assert code in {400, 404, 503}
                assert "DemoSecondary" not in str(result) and "DemoPrimary" not in str(result)


def test_demo_import_rechecks_both_rows_before_applying(monkeypatch):
    with panel() as api:
        before = api(path=ACCOUNTS)
        version = api(PREVIEW)[1]["версия"]
        monkeypatch.setattr("dashboard_demo.предпросмотр_импорта_steam", lambda *args, **kwargs: ((), ("Имя профиля занято",)))
        assert api({"действие": "добавить", "версия": version})[0] == 409
        assert api(path=ACCOUNTS) == before
