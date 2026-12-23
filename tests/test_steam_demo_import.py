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


def _import_pair(api):
    status, result = api({"действие": "добавить", "версия": api(PREVIEW)[1]["версия"]})
    assert status == 200 and result["состояние"] == "добавлено"
    return result


def _labels(version, profile="demo-storage", group="На складе", role="Хранитель"):
    return {"действие": "изменить_метки", "профиль": profile, "версия": version, "группа": group, "роль": role}


def test_trial_labels_clear_and_reset_only_the_selected_profile():
    with panel() as api:
        added = _import_pair(api)
        initial = api(path=ACCOUNTS)[1]
        assert initial["версия_импорта"] == added["версия"]
        originals = initial["аккаунты"]
        assert originals[3]["группа"] == "ДЕМО: Пробный импорт" and "роль" not in originals[3]
        group, role = "Г" * 64, "Р" * 48
        status, saved = api(_labels(added["версия"], "demo-showcase", group, role))
        assert status == 200 and saved == {**added, "версия": saved["версия"]}
        assert saved["версия"] != added["версия"]
        changed = api(path=ACCOUNTS)[1]
        assert changed["версия_импорта"] == saved["версия"]
        assert changed["аккаунты"] == [*originals[:3], {**originals[3], "группа": group, "роль": role}]
        status, cleared = api(_labels(saved["версия"], "demo-showcase", "", ""))
        assert status == 200 and cleared["версия"] != saved["версия"]
        row = api(path=ACCOUNTS)[1]["аккаунты"][3]
        assert "группа" not in row and "роль" not in row
        reset = {"действие": "сбросить_метки", "версия": cleared["версия"], "профиль": "demo-showcase"}
        status, restored = api(reset)
        assert status == 200 and restored["версия"] != cleared["версия"]
        assert api(path=ACCOUNTS)[1] == {**initial, "версия_импорта": restored["версия"]}
        assert api(reset)[0] == 409


def test_trial_labels_are_atomic_and_expire_on_undo_even_after_reimport():
    with panel() as api, panel() as other:
        initial = api(path=ACCOUNTS)[1]
        assert "версия_импорта" not in initial
        assert api(_labels(api(PREVIEW)[1]["версия"]))[0] == 409
        version = _import_pair(api)["версия"]
        _import_pair(other)
        untouched = other(path=ACCOUNTS)
        edits = [_labels(version), _labels(version, group="В пути", role="Курьер")]
        assert other(edits[0])[0] == 409
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(api, edits))
        assert sorted(code for code, _ in outcomes) == [200, 409]
        winner = next(i for i, (code, _) in enumerate(outcomes) if code == 200)
        current = outcomes[winner][1]["версия"]
        snapshot = api(path=ACCOUNTS)[1]
        assert snapshot["версия_импорта"] == current
        for key in ("группа", "роль"):
            assert snapshot["аккаунты"][2][key] == edits[winner][key]
        assert other(path=ACCOUNTS) == untouched
        assert api({"действие": "отменить", "версия": version})[0] == 409
        assert api({"действие": "отменить", "версия": current})[0] == 200
        assert api(path=ACCOUNTS)[1] == initial
        _import_pair(api)
        assert api(_labels(current))[0] == 409
        assert api(path=ACCOUNTS)[1]["аккаунты"] == untouched[1]["аккаунты"]


def test_trial_labels_reject_unsafe_fields_and_local_writes(tmp_path):
    with panel() as api, panel(tmp_path) as local:
        version = _import_pair(api)["версия"]
        original = api(path=ACCOUNTS)
        edit = _labels(version)
        reset = {"действие": "сбросить_метки", "версия": version, "профиль": "demo-storage"}
        files = {f.name: f.read_bytes() for f in tmp_path.iterdir() if f.is_file()}
        for action in (edit, reset):
            assert local(action)[0] == 404
            assert api(action, auth=False)[0] == 401
            for extra in ({"профиль": "demo-primary"}, {"профиль": "unknown"}, {"лишнее": True}):
                assert api({**action, **extra})[0] == 400
        assert {f.name: f.read_bytes() for f in tmp_path.iterdir() if f.is_file()} == files
        assert api({**reset, "роль": "Фарм"})[0] == 400
        for key, limit in (("группа", 64), ("роль", 48)):
            for bad in ("Я" * (limit + 1), "private-token", "https://example.test", "a\nb", "a\u200bb", {}, None):
                status, text = api({**edit, key: bad})
                assert status == 400 and "private-token" not in text and "example.test" not in text
        assert api(path=ACCOUNTS) == original
