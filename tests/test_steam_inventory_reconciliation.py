"""Сквозная сверка локальной панели с тестовым клиентом ASF и отдельной SQLite."""
import json
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from dashboard_local import создать_локальный_сервер
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_asf_inventory_adapter import parse_asf_inventory_response
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.trading_core import Заказ, СостояниеЗаказа
from web_dashboard import _итог_сверки_steam


OWNER = "76561198000000001"
BACKUP = "76561198000000002"
CONFIRMED = {"состояние": "подтверждено", "подключено": True, "совпадает": True}
DENIED = {"состояние": "не_совпадает", "подключено": True, "совпадает": False}
ROUTE = "/api/steam/inventory-reconciliation"


def _inventory():
    path = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"
    return parse_asf_inventory_response(json.loads(path.read_text(encoding="utf-8")), "demo_asf_bot")


@pytest.fixture
def local_shop(tmp_path, monkeypatch):
    import steam_asf

    client = Mock(spec=["check_steam_id_binding", "get_inventory"])
    client.check_steam_id_binding.return_value = CONFIRMED
    client.get_inventory.return_value = _inventory()
    factory = Mock(return_value=client)
    monkeypatch.setattr(steam_asf, "_создать_read_only_клиент_asf_для_бота", factory)
    config = tmp_path / "steam_accounts.json"
    config.write_text(json.dumps({"active": "second", "accounts": {
        "first": {"display_name": "Первый", "steam_id": OWNER, "asf_bot": "FirstBot"},
        "second": {"display_name": "Второй", "steam_id": BACKUP, "asf_bot": "SecondBot"},
    }}), encoding="utf-8")
    db = tmp_path / "trading_core.sqlite3"
    store = SQLiteТорговоеХранилище(db)
    for owner, key in [(OWNER, "private-order"), (BACKUP, "another-order")]:
        units = tuple(сформировать_идентификатор_единицы(owner, n) for n in (10000000001, 10000000002))
        store.добавить_единицы("cards", units)
        order = Заказ("Тест", key, "cards", 1, СостояниеЗаказа.ОПЛАЧЕН, "event-" + key)
        store.зарезервировать_точные_единицы(order, "hold-" + key, units)
        if owner == OWNER:
            store.начать_выдачу(order, "hold-" + key, "private-attempt")
            store.восстановить_прерванные_выдачи()
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-reconciliation-test-token-only")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        accounts = urllib.request.Request(origin + "/api/steam/accounts", headers=headers)
        with urllib.request.urlopen(accounts, timeout=3) as response:
            versions = {p["имя"]: p["версия_привязки"] for p in json.load(response)["аккаунты"]}

        def post(name="first", *, status=200, auth=True, version=True, body=None, route=ROUTE):
            request_headers = headers.copy()
            if not auth:
                del request_headers["Authorization"]
            if version:
                request_headers["If-Match"] = '"' + versions[name] + '"'
            req = urllib.request.Request(origin + route, headers=request_headers,
                                         data=(body or json.dumps({"профиль": name})).encode())
            try:
                with urllib.request.urlopen(req, timeout=3) as response:
                    assert response.status == status
                    assert response.headers["Cache-Control"] == "no-store"
                    payload = json.load(response)
            except urllib.error.HTTPError as error:
                assert error.code == status
                message = error.read().decode()
                assert all(secret not in message for secret in (OWNER, "private", "10000000001"))
                return
            assert payload["профиль"] == name
            assert payload["режим"] == "local_read_only"
            assert payload["версия_привязки"] == versions[name]
            assert all(secret not in repr(payload) for secret in (OWNER, BACKUP, "private", "10000000001", "hold-"))
            return payload["итог"]

        yield post, client, factory, config, db
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_steam_funpay_history_separates_sources_and_never_requests_asf(local_shop):
    post, _, factory, config, db = local_shop
    path = "/api/steam/profile-history"
    ledger = config.with_name("funpay_orders.json")
    data = {"профиль": "first", "журнал_funpay": True}
    body = json.dumps(data)
    post(route=path, status=401, auth=False, body=body)
    post(route=path, status=412, version=False, body=body)
    for bad in ({"попытки": True}, {"журнал_funpay": 1}, {"журнал_funpay": "false"}):
        post(route=path, status=400, body=json.dumps({**data, **bad}))
    post(status=400, body=body)
    assert post(route=path, body=body)["журнал"]["состояние"] == "нет_файла"
    assert not ledger.exists()
    ledger.write_text('{"orders":{}}', encoding="utf-8")
    empty = post(route=path, body=body)
    assert empty["журнал"]["состояние"] == "готов" and not empty["операции"]
    ledger.write_text('{"orders":', encoding="utf-8")
    assert post(route=path, body=body)["журнал"]["состояние"] == "ошибка"
    assert len(post(route=path)["операции"]) == 3
    ledger.write_text(json.dumps({"orders": {
        "private": {"status": "offer_sent", "trade_offer_created_at": 1780000000,
                    "steam_trade_offer_id": "10000000001",
                    "reservation": {"steamid64": OWNER, "asset_ids": ["10000000001"]}},
        "other": {"status": "delivery_uncertain",
                  "reservation": {"steamid64": BACKUP, "asset_ids": ["10000000001"]}},
    }}), encoding="utf-8")
    old = ledger.read_bytes()
    db.rename(db.with_suffix(".offline"))
    page = post(route=path, body=body)
    assert page["журнал"]["ядро"] == "нет_файла"
    assert page["журнал"]["изменён"] == int(ledger.stat().st_mtime)
    row, = page["операции"]
    assert set(row) == {"время", "состояние", "карт", "сверка", "проверка", "причины", "отметка", "проверено"}
    assert row["отметка"] == "Нет отметки" and row["проверено"] is None
    assert row["причины"] == [] and not row["проверка"]
    assert row["состояние"] == "Предложение отправлено" and row["сверка"] == "Нет данных"
    assert ledger.read_bytes() == old and not db.exists()
    factory.assert_not_called()


def test_steam_funpay_history_cursors_bind_to_snapshot_filter_and_profile(local_shop):
    post, _, factory, config, db = local_shop
    path = "/api/steam/profile-history"
    ledger = config.with_name("funpay_orders.json")
    orders = {f"K{i:05}": {"status": "offer_sent" if i else "delivery_uncertain",
                          "steam_trade_offer_id": str(30000000000 + i), "trade_offer_created_at": 1780000000 + i,
                          "reservation": {"steamid64": OWNER, "asset_ids": [str(10000000001 + i)]}}
              for i in range(52)}
    ledger.write_text(json.dumps({"orders": orders}), encoding="utf-8")
    old = db.read_bytes()

    def load(name="first", status=200, **options):
        body = json.dumps({"профиль": name, "журнал_funpay": True, **options})
        return post(name, route=path, body=body, status=status)

    first = load()
    assert len(first["операции"]) == 50 and first["сокращено"]
    cursor = first["курсор"]
    assert len(load(курсор=cursor)["операции"]) == 2
    assert load(курсор=first["начало"])["операции"] == first["операции"]
    assert [r["время"] for r in load(только_проверка=True)["операции"]] == [1780000000]
    load("second", 409, курсор=cursor)
    load(status=409, курсор=cursor, только_проверка=True)
    load(status=409, курсор=cursor, журнал_funpay=False)
    ledger.write_text('{"orders":{}}', encoding="utf-8")
    load(status=409, курсор=cursor)
    assert db.read_bytes() == old
    factory.assert_not_called()


def test_steam_funpay_history_explains_equal_rows_and_rejects_untrusted_labels(local_shop, monkeypatch):
    import dashboard_local
    from dataclasses import replace

    post, _, factory, config, db = local_shop
    ledger = config.with_name("funpay_orders.json")
    path = "/api/steam/profile-history"
    data = {"профиль": "first", "журнал_funpay": True}
    record = {"status": "offer_sent", "trade_offer_created_at": 1780000000,
              "reservation": {"steamid64": OWNER, "asset_ids": ["10000000001"]}}
    ledger.write_text(json.dumps({"orders": {
        "first": {**record, "steam_trade_offer_id": "10000"},
        "second": {**record, "steam_trade_offer_id": "20000", "payment_terms_mismatch": True},
    }}), encoding="utf-8")
    ok, problem = post(route=path, body=json.dumps(data))["операции"]
    assert not ok["проверка"] and ok["причины"] == []
    assert problem["проверка"] and problem["причины"] == ["Условия оплаты расходятся"]
    page = post(route=path, body=json.dumps({**data, "только_проверка": True}))
    assert page["операции"] == [problem]
    snapshot = dashboard_local.прочитать_журнал_funpay(ledger, db, OWNER)
    for reasons in (("private",), ("Повтор номера обмена",) * 2, "private"):
        broken = replace(snapshot.записи[0], причины=reasons)
        monkeypatch.setattr(dashboard_local, "прочитать_журнал_funpay",
                            lambda *_: replace(snapshot, записи=(broken,)))
        post(route=path, body=json.dumps(data), status=503)
    factory.assert_not_called()


def test_steam_funpay_saved_observation_redacts_data_and_rejects_bad_provider(local_shop, monkeypatch):
    from dataclasses import replace
    import dashboard_local

    post, _, factory, config, db = local_shop
    ledger = config.with_name("funpay_orders.json")
    path = "/api/steam/profile-history"
    body = json.dumps({"профиль": "first", "журнал_funpay": True, "только_проверка": True})
    record = {"status": "delivery_uncertain", "manual_review_reason": "wrong_recipient",
              "steam_offer_status": "accepted", "steam_offer_checked_at": 1780000400,
              "trade_offer_created_at": 1780000000, "steam_trade_offer_id": "10000000001",
              "expected_steam_partner_id": "private", "notes": ["private"],
              "reservation": {"steamid64": OWNER, "asset_ids": ["10000000001"]}}
    ledger.write_text(json.dumps({"orders": {"private": record}}), encoding="utf-8")
    before = ledger.read_bytes(), db.read_bytes()
    item, = post(route=path, body=body)["операции"]
    assert item["отметка"] == "Отмечено принятие" and item["проверено"] == 1780000400
    assert item["время"] == 1780000000 and item["состояние"] == "Исход неизвестен"
    assert item["причины"] == ["Получатель не совпадает"]
    snapshot = dashboard_local.прочитать_журнал_funpay(ledger, db, OWNER)
    for label, stamp in (("private", 1780000400), ("Нет отметки", 1780000400),
                         ("Отмечено принятие", None), ("Отмечено принятие", 1779999999),
                         ("Отмечено принятие", 9000000000), ("Ручная сверка", 1780000400)):
        broken = replace(snapshot.записи[0], отметка=label, проверено=stamp)
        monkeypatch.setattr(dashboard_local, "прочитать_журнал_funpay",
                            lambda *_: replace(snapshot, записи=(broken,)))
        post(route=path, body=body, status=503)
    assert before == (ledger.read_bytes(), db.read_bytes())
    factory.assert_not_called()


def test_steam_funpay_history_rechecks_binding_on_success_and_failure(local_shop, monkeypatch):
    import dashboard_local

    post, _, factory, config, _ = local_shop
    old = config.read_text(encoding="utf-8")
    reader = dashboard_local.прочитать_журнал_funpay
    for fail in (True, False):
        config.write_text(old, encoding="utf-8")

        def changed(ledger, db, owner):
            assert owner == OWNER
            config.write_text(old.replace("FirstBot", "ChangedBot"), encoding="utf-8")
            if fail:
                raise ValueError("private-error")
            return reader(ledger, db, owner)

        monkeypatch.setattr(dashboard_local, "прочитать_журнал_funpay", changed)
        post(route="/api/steam/profile-history", body='{"профиль":"first","журнал_funpay":true}', status=412)
    factory.assert_not_called()


def test_steam_history_is_owner_scoped_read_only_and_never_uses_asf(local_shop):
    post, _, factory, config, db = local_shop
    before = db.read_bytes()
    path = "/api/steam/profile-history"
    post(route=path, status=401, auth=False)
    post(route=path, status=412, version=False)
    post(route=path, status=400, body='{"профиль":"first","steam_id":"override"}')
    post(route=path, status=400, body='{"профиль":"first","профиль":"second"}')
    response = post(route=path)
    assert response["сокращено"] is False
    events = response["операции"]
    assert [row["действие"] for row in events] == [
        "Неопределённая выдача обнаружена при восстановлении", "Началась выдача", "Товар зарезервирован",
    ]
    assert all(set(row) == {"дата_время", "действие", "количество", "состояние"} and row["количество"] == 2
               and row["состояние"] == "Нет подтверждения" for row in events)
    other, = post("second", route=path)["операции"]
    assert other["состояние"] == "В резерве"
    assert db.read_bytes() == before
    config.write_text(config.read_text(encoding="utf-8").replace("FirstBot", "ChangedBot"), encoding="utf-8")
    post(route=path, status=412)
    db.rename(db.with_suffix(".offline"))
    post("second", route=path, status=503)
    assert not db.exists()
    factory.assert_not_called()


def test_steam_attempts_history_is_scoped_and_excludes_order_and_offer_ids(local_shop):
    post, _, factory, _, db = local_shop
    path = "/api/steam/profile-history"
    body = json.dumps({"профиль": "first", "попытки": True, "только_проверка": True})
    row, = post(route=path, body=body)["операции"]
    assert row["обмен"] == "Нет привязки" and row["состояние"] == "Нет подтверждения"
    store = SQLiteТорговоеХранилище(db)
    attempt = store.получить_выдачу_заказа("Тест", "private-order")
    store.привязать_внешнюю_ссылку(attempt.идентификатор, "steam_trade_offer", "90909090")
    before = db.read_bytes()
    result = post(route=path, body=body)
    assert "90909090" not in repr(result) and "steam_trade_offer" not in repr(result)
    assert result["операции"] == [dict(row, обмен="Есть привязка")]
    assert set(row) == {"дата_время", "количество", "обмен", "состояние"}
    assert not post("second", route=path, body=json.dumps({"профиль": "second", "попытки": True}))["операции"]
    assert len(post(route=path)["операции"]) == 3
    post(route=path, status=400, body=json.dumps({"профиль": "first", "попытки": "да"}))
    post(status=400, body=body)
    assert db.read_bytes() == before
    factory.assert_not_called()


def test_steam_attempts_paginate_attempts_instead_of_events(local_shop):
    post, _, factory, _, db = local_shop
    path = "/api/steam/profile-history"
    store = SQLiteТорговоеХранилище(db)
    for i in range(50):
        key = f"retry-check-{i}"
        units = (сформировать_идентификатор_единицы(OWNER, 50001 + i),)
        store.добавить_единицы("cards", units)
        order = Заказ("Тест", key, "cards", 1, СостояниеЗаказа.ОПЛАЧЕН, "event-" + key)
        store.зарезервировать_точные_единицы(order, "hold-" + key, units)
        store.начать_выдачу(order, "hold-" + key, "attempt-" + key)
    assert store.восстановить_прерванные_выдачи() == 50
    before = db.read_bytes()
    request = {"профиль": "first", "попытки": True, "только_проверка": True}
    page = post(route=path, body=json.dumps(request))
    assert [row["количество"] for row in page["операции"]] == [1] * 50
    request["курсор"] = page["курсор"]
    tail = post(route=path, body=json.dumps(request))
    assert tail["сокращено"] is False
    assert [row["количество"] for row in tail["операции"]] == [2]
    request["попытки"] = False
    post(route=path, body=json.dumps(request), status=409)
    assert db.read_bytes() == before
    factory.assert_not_called()


def test_steam_history_pages_find_older_uncertain_delivery_across_owner_history(local_shop):
    post, _, factory, config, db = local_shop
    path = "/api/steam/profile-history"
    initial = post(route=path)
    store = SQLiteТорговоеХранилище(db)
    for i in range(50):
        key = f"private-new-{i}"
        units = tuple(сформировать_идентификатор_единицы(OWNER, 20001 + 5 * i + n) for n in range(1 + i % 5))
        store.добавить_единицы("cards", units)
        order = Заказ("Тест", key, "cards", 1, СостояниеЗаказа.ОПЛАЧЕН, "event-" + key)
        store.зарезервировать_точные_единицы(order, "hold-" + key, units)
    before = db.read_bytes()
    latest = post(route=path)
    assert latest["сокращено"] is True
    rows = latest["операции"]
    assert [row["количество"] for row in rows] == [5, 4, 3, 2, 1] * 10
    assert all(set(row) == {"дата_время", "действие", "количество", "состояние"}
               and row["состояние"] == "В резерве" for row in rows)
    cursor = latest["курсор"]
    assert re.fullmatch("[0-9a-f]{32}", cursor)
    review = post(route=path, body=json.dumps({"профиль": "first", "только_проверка": True}))
    assert review == initial
    assert "курсор" not in review
    assert [row["действие"] for row in review["операции"]] == [
        "Неопределённая выдача обнаружена при восстановлении", "Началась выдача", "Товар зарезервирован",
    ]
    assert all(row["состояние"] == "Нет подтверждения" for row in review["операции"])
    assert post("second", route=path, body=json.dumps({"профиль": "second", "только_проверка": True})) == {
        "операции": [], "сокращено": False,
    }
    post("second", route=path, status=409, body=json.dumps({"профиль": "second", "курсор": cursor}))
    post(route=path, status=409, body=json.dumps({"профиль": "first", "курсор": cursor, "только_проверка": True}))
    post(route=path, status=409, body=json.dumps({"профиль": "first", "курсор": cursor, "попытки": True}))
    older = json.dumps({"профиль": "first", "курсор": cursor, "только_проверка": False})
    assert post(route=path, body=older) == initial
    assert db.read_bytes() == before
    start = latest["начало"]
    assert re.fullmatch("[0-9a-f]{32}", start) and start != cursor
    # Обновление показывает новое событие, возврат на просмотренную страницу сохраняет её границы.
    units = (сформировать_идентификатор_единицы(OWNER, 30001),)
    store.добавить_единицы("cards", units)
    order = Заказ("Тест", "after", "cards", 1, СостояниеЗаказа.ОПЛАЧЕН, "event-after")
    store.зарезервировать_точные_единицы(order, "hold-after", units)
    before = db.read_bytes()
    previous = post(route=path, body=json.dumps({"профиль": "first", "курсор": start}))
    assert previous["операции"] == rows
    assert post(route=path, body=older) == initial
    assert post(route=path)["операции"][1:] == rows[:-1]
    config.write_text(config.read_text(encoding="utf-8").replace("FirstBot", "ChangedBot"), encoding="utf-8")
    post(route=path, body=older, status=412)
    assert db.read_bytes() == before
    factory.assert_not_called()


def test_steam_history_pages_validate_cursor_and_filter_only_for_history(local_shop):
    post, _, factory, _, db = local_shop
    before = db.read_bytes()
    path = "/api/steam/profile-history"
    for invalid in ({"только_проверка": 1}, {"только_проверка": "false"}, {"только_проверка": None},
                    {"курсор": None}, {"курсор": 1}, {"курсор": "f" * 31}, {"курсор": "A" * 32},
                    {"курсор": "0" * 33}, {"только_проверка": True, "до": 10}):
        post(route=path, status=400, body=json.dumps({"профиль": "first", **invalid}))
    unknown = json.dumps({"профиль": "first", "курсор": "0" * 32})
    post(route=path, status=409, body=unknown)
    post(status=400, body=unknown)
    post(status=400, body=json.dumps({"профиль": "first", "только_проверка": False}))
    assert db.read_bytes() == before
    factory.assert_not_called()


def test_steam_history_rechecks_binding_on_success_and_failure(local_shop, monkeypatch):
    import dashboard_local

    post, _, factory, config, _ = local_shop
    old = config.read_text(encoding="utf-8")
    for fail in (True, False):
        config.write_text(old, encoding="utf-8")

        def changed(_db, owner, *, лимит, до=None, только_проверка=False, попытки=False):
            assert лимит == 51 and owner == OWNER
            config.write_text(old.replace("FirstBot", "ChangedBot"), encoding="utf-8")
            if fail:
                raise ValueError("private-error")
            return ()

        monkeypatch.setattr(dashboard_local, "прочитать_историю_профиля_steam", changed)
        post(route="/api/steam/profile-history", status=412)
    factory.assert_not_called()


def test_steam_history_flags_truncation_and_rejects_untyped_audit_objects():
    from services.sqlite_trading_read_model import ЗаписьИсторииПрофиляSteam
    from web_dashboard import _итог_истории_профиля_steam

    row = ЗаписьИсторииПрофиляSteam("2026-03-01T10:00:00Z", "Товар зарезервирован", 1, "В резерве")
    for count in (0, 49, 50, 51):
        page = _итог_истории_профиля_steam((row,) * count)
        assert page["сокращено"] is (count == 51)
        assert len(page["операции"]) == min(count, 50)
    for bad in (None, ({"details_json": "hidden"},), (row,) * 52):
        with pytest.raises(ValueError):
            _итог_истории_профиля_steam(bad)


def test_one_client_per_explicit_reconciliation_and_exact_owner(local_shop):
    post, client, factory, config, db = local_shop
    before = db.read_bytes(), config.read_bytes()
    assert not factory.called
    post(auth=False, status=401)
    post(version=False, status=412)
    post(body='{"профиль":"first","профиль":"second"}', status=400)
    post(body='{"профиль":"first","steam_id":"override"}', status=400)
    assert not factory.called
    assert post() == {"карт_в_снимке": 1, "в_резерве": 0, "на_проверке": 2,
                      "не_найдено_в_резерве": 0, "не_найдено_на_проверке": 1}
    factory.assert_called_once_with("FirstBot")
    assert client.mock_calls == [
        call.check_steam_id_binding("FirstBot", OWNER), call.get_inventory("FirstBot"),
        call.check_steam_id_binding("FirstBot", OWNER),
    ]
    assert post("second") == {"карт_в_снимке": 1, "в_резерве": 2, "на_проверке": 0,
                              "не_найдено_в_резерве": 1, "не_найдено_на_проверке": 0}
    assert factory.call_args_list[-1] == call("SecondBot")
    assert before == (db.read_bytes(), config.read_bytes())


def test_reconciliation_rejects_unconfirmed_identity_partial_and_duplicate_pages(local_shop):
    post, client, _, _, _ = local_shop
    client.check_steam_id_binding.side_effect = [DENIED, CONFIRMED, DENIED]
    post(status=409)
    client.get_inventory.assert_not_called()
    post(status=409)
    client.check_steam_id_binding.side_effect = None
    page = _inventory()
    client.get_inventory.side_effect = [
        TimeoutError("private"), dict(page, more_items=True), dict(page, assets=page["assets"] * 2), page,
    ]
    for _ in range(3):
        post(status=503)
    assert post()["карт_в_снимке"] == 1


@pytest.mark.parametrize("timeout", [False, True])
def test_reconciliation_discards_configuration_changed_during_inventory(local_shop, timeout):
    post, client, _, config, db = local_shop
    before = db.read_bytes()

    def switch_bot(_bot):
        config.write_text(config.read_text(encoding="utf-8").replace("FirstBot", "ChangedBot"), encoding="utf-8")
        if timeout:
            raise TimeoutError("private")
        return _inventory()

    client.get_inventory.side_effect = switch_bot
    post(status=412)
    post(status=412)
    assert client.get_inventory.call_count == 1
    assert db.read_bytes() == before


def test_reconciliation_without_ledger_never_creates_one(local_shop):
    post, _, factory, _, db = local_shop
    db.rename(db.with_suffix(".offline"))
    post(status=503)
    factory.assert_not_called()
    assert not db.exists()


def test_reconciliation_public_result_is_limited_to_consistent_counts():
    valid = {"карт_в_снимке": 4, "в_резерве": 2, "на_проверке": 3,
             "не_найдено_в_резерве": 1, "не_найдено_на_проверке": 0}
    assert _итог_сверки_steam(dict(valid, steam_id=OWNER, assetid="123", order="private")) == valid
    for bad in (dict(valid, карт_в_снимке=3), dict(valid, на_проверке=True),
                dict(valid, не_найдено_в_резерве=3), dict(valid, в_резерве=-1), {}, None):
        with pytest.raises(ValueError):
            _итог_сверки_steam(bad)
