"""Агрегаты резервов профиля без подключения к Steam или ASF."""
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from dataclasses import replace

import pytest

from dashboard_local import создать_локальный_сервер
from services.sqlite_trading_read_model import (
    ЗаписьИсторииПрофиляSteam,
    ОшибкаЧтенияСводкиСклада,
    прочитать_историю_профиля_steam,
    прочитать_резервы_профилей_steam,
    сверить_резервы_инвентаря_steam,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.trading_core import Заказ, СостояниеВыдачи, СостояниеЗаказа
from web_dashboard import _добавить_резервы_профилей


MAIN = "76561198000000001"
OTHER = "76561198000000002"
EMPTY = "76561198000000003"


def inventory(owner, *assets):
    return SteamAccountInventorySnapshot(owner, tuple(
        SteamInventoryCard(сформировать_идентификатор_единицы(owner, asset), str(asset), "Игра", "Карта", "1", "0")
        for asset in assets
    ))


def reserve(store, owner, key, assets):
    units = tuple(сформировать_идентификатор_единицы(owner, asset) for asset in assets)
    store.добавить_единицы("cards", units)
    order = Заказ("Тест", key, "cards", 1, СостояниеЗаказа.ОПЛАЧЕН, "event-" + key)
    reservation = store.зарезервировать_точные_единицы(order, "hold-" + key, units)
    return order, reservation.идентификатор


def fixture_database(path):
    store = SQLiteТорговоеХранилище(path)
    reserve(store, MAIN, "private-multi", [10001, 10002, 10003, 10004, 10005])
    sending, active = reserve(store, MAIN, "private-single", [10006])
    reserve(store, OTHER, "private-other", [10001])
    _, released = reserve(store, OTHER, "cancel", [10002])
    store.освободить_резерв(released, подтверждённое_состояние=СостояниеЗаказа.ОТМЕНЁН)
    order, hold = reserve(store, OTHER, "uncertain", [10003, 10004])
    store.начать_выдачу(order, hold, "private-delivery")
    assert store.восстановить_прерванные_выдачи() == 1
    store.начать_выдачу(sending, active, "in-progress")
    store.добавить_единицы("keys", ["unrelated"])
    store.зарезервировать(Заказ("Тест", "non-steam", "keys", 1, СостояниеЗаказа.ОПЛАЧЕН, "other-event"),
                          "other-hold", 1)


def test_history_limits_events_after_selecting_owner_and_redacts_audit(tmp_path):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE audit_log SET details_json = ?", ('{"secret":"never-print"}',))
    before = path.read_bytes()
    main = прочитать_историю_профиля_steam(path, MAIN)
    assert [(row.действие, row.количество, row.состояние) for row in main] == [
        ("Началась выдача", 1, "Выдача начата"),
        ("Товар зарезервирован", 1, "Выдача начата"),
        ("Товар зарезервирован", 5, "В резерве"),
    ]
    assert прочитать_историю_профиля_steam(path, MAIN, лимит=2) == main[:2]
    other = прочитать_историю_профиля_steam(path, OTHER, лимит=100)
    assert [(row.действие, row.количество, row.состояние) for row in other] == [
        ("Неопределённая выдача обнаружена при восстановлении", 2, "Нет подтверждения"),
        ("Началась выдача", 2, "Нет подтверждения"),
        ("Товар зарезервирован", 2, "Нет подтверждения"),
        ("Резерв освобождён", 1, "Резерв снят"),
        ("Товар зарезервирован", 1, "Резерв снят"),
        ("Товар зарезервирован", 1, "В резерве"),
    ]
    assert all(value not in repr(main + other) for value in (MAIN, OTHER, "private-", "hold-", "never-print"))
    assert прочитать_историю_профиля_steam(path, EMPTY) == ()
    assert path.read_bytes() == before


def test_history_filters_before_limit_and_pages_by_owner_despite_new_events(tmp_path):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    store = SQLiteТорговоеХранилище(path)
    for i in range(50):
        reserve(store, OTHER, f"after-{i}", [20001 + i])
    with sqlite3.connect(path) as db:
        db.execute("UPDATE audit_log SET created_at='2026-03-01T10:00:00Z'")

    before = path.read_bytes()
    all_events = прочитать_историю_профиля_steam(path, OTHER, лимит=100)
    assert len(all_events) == 56
    expected = [e.позиция for e in all_events]
    assert expected == sorted(set(expected), reverse=True)
    first = прочитать_историю_профиля_steam(path, OTHER)
    assert [e.позиция for e in first] == expected[:50]
    assert all(e.состояние == "В резерве" for e in first)
    extra = прочитать_историю_профиля_steam(path, OTHER, лимит=51)
    assert len(extra) == 51 and extra[-1].состояние == "Нет подтверждения"
    assert прочитать_историю_профиля_steam(path, MAIN, только_проверка=True) == ()
    review = прочитать_историю_профиля_steam(path, OTHER, только_проверка=True, лимит=2)
    assert [e.позиция for e in review] == expected[50:52]
    assert path.read_bytes() == before

    reserve(store, OTHER, "newer", [20100])
    assert прочитать_историю_профиля_steam(path, OTHER, лимит=1)[0].позиция > expected[0]
    tail = прочитать_историю_профиля_steam(path, OTHER, до=first[-1].позиция)
    assert [e.позиция for e in tail] == expected[50:]
    last, = прочитать_историю_профиля_steam(path, OTHER, только_проверка=True, до=review[-1].позиция)
    assert last.позиция == expected[52]
    assert прочитать_историю_профиля_steam(path, OTHER, до=tail[-1].позиция) == ()


def test_review_history_rejects_conflicting_reservation_even_if_not_marked_for_review(tmp_path):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE reservations SET state='reserved' WHERE order_id='uncertain'")
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_историю_профиля_steam(path, OTHER, только_проверка=True)


@pytest.mark.parametrize("outcome,label", [
    (СостояниеВыдачи.ВЫПОЛНЕНА, "Выдано"), (СостояниеВыдачи.ОШИБКА, "На проверке"),
])
def test_history_preserves_unknown_event_after_reconciliation_and_reuse(tmp_path, outcome, label):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    _, released = reserve(store, MAIN, "old", [111])
    store.освободить_резерв(released, подтверждённое_состояние=СостояниеЗаказа.ВОЗВРАТ)
    order = Заказ("Тест", "new", "cards", 1, СостояниеЗаказа.ОПЛАЧЕН, "event-new")
    store.зарезервировать_точные_единицы(order, "hold-new", (сформировать_идентификатор_единицы(MAIN, 111),))
    delivery, _ = store.начать_выдачу(order, "hold-new", "attempt")
    store.привязать_внешнюю_ссылку(delivery.идентификатор, "steam_trade_offer", "1234567890")
    store.восстановить_прерванные_выдачи()
    pending = прочитать_историю_профиля_steam(path, MAIN, только_проверка=True)
    assert [row.состояние for row in pending] == ["Нет подтверждения"] * 3
    attempt, = прочитать_историю_профиля_steam(path, MAIN, только_проверка=True, попытки=True)
    assert attempt.действие == "Началась выдача" and attempt.обмен == "Есть привязка"
    assert attempt.состояние == "Нет подтверждения" and "1234567890" not in repr(attempt)
    store.сверить_внешнюю_выдачу(
        delivery.идентификатор, "steam_trade_offer", "1234567890", outcome,
        operator_id=42, evidence_source="steam_history",
    )
    events = прочитать_историю_профиля_steam(path, MAIN)
    assert [row.состояние for row in events] == [label] * 4 + ["Резерв снят"] * 2
    remaining = events[:4] if label == "На проверке" else ()
    assert прочитать_историю_профиля_steam(path, MAIN, только_проверка=True) == remaining
    assert прочитать_историю_профиля_steam(
        path, MAIN, только_проверка=True, до=pending[0].позиция,
    ) == remaining[2:]
    assert events[1].действие == "Неопределённая выдача обнаружена при восстановлении"
    current, = прочитать_историю_профиля_steam(path, MAIN, попытки=True)
    assert current.состояние == label and current.обмен == "Есть привязка"
    assert current.позиция == attempt.позиция
    assert прочитать_историю_профиля_steam(path, MAIN, попытки=True, только_проверка=True) == (
        () if label == "Выдано" else (current,)
    )
    assert all(value not in repr(events) for value in ("1234567890", "внешней выдачи", "steam_trade_offer"))


def test_steam_attempts_group_by_delivery_without_assuming_exchange_or_recipient(tmp_path):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    store = SQLiteТорговоеХранилище(path)
    order, hold = reserve(store, OTHER, "separate", [10008])
    delivery, _ = store.начать_выдачу(order, hold, "new")
    store.привязать_внешнюю_ссылку(delivery.идентификатор, "other_provider", "hidden-reference")
    before = path.read_bytes()
    attempts = прочитать_историю_профиля_steam(path, OTHER, попытки=True)
    assert [(row.количество, row.состояние, row.обмен) for row in attempts] == [
        (1, "Выдача начата", "Другой источник"), (2, "Нет подтверждения", "Нет привязки"),
    ]
    assert "hidden-reference" not in repr(attempts) and "other_provider" not in repr(attempts)
    assert прочитать_историю_профиля_steam(path, OTHER, попытки=True, лимит=1) == attempts[:1]
    assert прочитать_историю_профиля_steam(path, OTHER, попытки=True, до=attempts[0].позиция) == attempts[1:]
    assert прочитать_историю_профиля_steam(path, OTHER, попытки=True, только_проверка=True) == attempts[1:]
    assert прочитать_историю_профиля_steam(path, MAIN, попытки=True, только_проверка=True) == ()
    assert прочитать_историю_профиля_steam(path, EMPTY, попытки=True) == ()
    assert path.read_bytes() == before


@pytest.mark.parametrize("statement", [
    "DELETE FROM audit_log WHERE action='delivery_started'",
    "INSERT INTO audit_log(order_platform, order_id, action, details_json) "
    "SELECT order_platform, order_id, action, details_json FROM audit_log WHERE action='delivery_started'",
    "UPDATE delivery_attempts SET external_provider='steam_trade_offer', external_reference='invalid' WHERE state='unknown'",
    "UPDATE delivery_attempts SET external_provider='steam_trade_offer', external_reference='123456' WHERE state='unknown'",
    "UPDATE delivery_attempts SET external_reference='123456' WHERE state='unknown'",
    "UPDATE delivery_attempts SET reservation_id='hold-private-single' WHERE state='unknown'",
])
def test_steam_attempts_reject_unverifiable_links(tmp_path, statement):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    with sqlite3.connect(path) as db:
        db.execute(statement)
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_историю_профиля_steam(path, OTHER, попытки=True)


def test_profile_history_checks_arguments_and_missing_database(tmp_path):
    path = tmp_path / "absent.sqlite3"
    assert прочитать_историю_профиля_steam(path, MAIN) is None
    for limit in (True, 1.0, 0, 101):
        with pytest.raises(ValueError):
            прочитать_историю_профиля_steam(path, MAIN, лимит=limit)
    with pytest.raises(ValueError):
        прочитать_историю_профиля_steam(path, "*")
    assert not path.exists()
    row = ЗаписьИсторииПрофиляSteam("2026-01-02T03:04:05Z", "Товар зарезервирован", 2, "В резерве")
    positioned = replace(row, позиция=2**63 - 1)
    assert row == positioned and repr(row) == repr(positioned)
    assert прочитать_историю_профиля_steam(path, MAIN, до=positioned.позиция) is None
    for invalid in (False, True, 1.0, "1", 0, -1, 2**63):
        with pytest.raises(ValueError):
            прочитать_историю_профиля_steam(path, MAIN, до=invalid)
        with pytest.raises(ValueError):
            replace(row, позиция=invalid)
    for invalid in (1, 0, "true", None):
        with pytest.raises(ValueError):
            прочитать_историю_профиля_steam(path, MAIN, попытки=invalid)
        with pytest.raises(ValueError):
            прочитать_историю_профиля_steam(path, MAIN, только_проверка=invalid)
    for fields in ({"количество": True}, {"количество": 0}, {"дата_время": "2026-01-01"},
                   {"действие": "Ссылка внешней выдачи сохранена"}, {"состояние": "неизвестно"}):
        with pytest.raises(ValueError):
            replace(row, **fields)


@pytest.mark.parametrize("statement", [
    "PRAGMA user_version=1",
    "UPDATE audit_log SET audit_id=0 WHERE order_id='private-multi' AND action='reservation_created'",
    "UPDATE audit_log SET created_at='not-a-date' WHERE order_id='private-multi'",
    "UPDATE audit_log SET action='delivery_confirmed' WHERE action='delivery_started' AND order_id='private-single'",
    "UPDATE delivery_attempts SET reservation_id='hold-private-multi' WHERE order_id='uncertain'",
    "UPDATE orders SET product_id='other' WHERE order_id='private-multi'",
    "UPDATE orders SET state='delivered' WHERE order_id='private-single'",
    "UPDATE delivery_attempts SET order_id='non-steam' WHERE reservation_id='hold-private-single'",
    "UPDATE reservations SET unit_count=1 WHERE reservation_id='hold-private-multi'",
    "UPDATE inventory_units SET state='available', reservation_id=NULL, order_platform=NULL, order_id=NULL "
    "WHERE reservation_id='hold-private-multi'",
    "UPDATE reservation_units SET unit_id=replace(unit_id, ':10002', ':10001') WHERE reservation_id='hold-private-multi'",
    f"UPDATE reservation_units SET unit_id='steam-card:v1:{OTHER}:10001' "
    "WHERE reservation_id='hold-private-multi' AND ordinal=0",
    "UPDATE reservation_units SET unit_id='unrelated' WHERE reservation_id='hold-private-multi' AND ordinal=1",
])
def test_profile_history_rejects_inconsistent_records(tmp_path, statement):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    with sqlite3.connect(path) as db:
        db.execute(statement)
    before = path.read_bytes()
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_историю_профиля_steam(path, MAIN)
    assert path.read_bytes() == before


def test_history_checks_full_owner_of_released_reservation(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    _, released = reserve(store, MAIN, "old", [11, 12])
    store.освободить_резерв(released, подтверждённое_состояние=СостояниеЗаказа.ОТМЕНЁН)
    other_unit = сформировать_идентификатор_единицы(OTHER, 12)
    store.добавить_единицы("cards", (other_unit,))
    with sqlite3.connect(path) as db:
        db.execute("UPDATE reservation_units SET unit_id=? WHERE ordinal=1", (other_unit,))
    for owner in (MAIN, OTHER):
        with pytest.raises(ОшибкаЧтенияСводкиСклада):
            прочитать_историю_профиля_steam(path, owner, лимит=1)


def test_same_asset_distinct_owners_set_release_and_unknown_result(tmp_path):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    before = path.read_bytes()
    result = прочитать_резервы_профилей_steam(path, [MAIN, OTHER, EMPTY])
    assert result == {
        MAIN: {"резервов": 2, "карточек": 6, "на_проверке": 0, "неизвестных_выдач": 0},
        OTHER: {"резервов": 1, "карточек": 1, "на_проверке": 2, "неизвестных_выдач": 1},
        EMPTY: {"резервов": 0, "карточек": 0, "на_проверке": 0, "неизвестных_выдач": 0},
    }
    assert прочитать_резервы_профилей_steam(path, [OTHER]) == {OTHER: result[OTHER]}
    assert path.read_bytes() == before


def test_reconcile_requires_exact_owner_and_card_for_sets_and_uncertain_delivery(tmp_path):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    before = path.read_bytes()
    # Счётчики снимка и резервов равны, но одна карта из набора заменена посторонней.
    main = inventory(MAIN, 10001, 10002, 10003, 10005, 10006, 99999)
    assert сверить_резервы_инвентаря_steam(path, main) == {
        "карт_в_снимке": 6, "в_резерве": 6, "на_проверке": 0,
        "не_найдено_в_резерве": 1, "не_найдено_на_проверке": 0,
    }
    # Та же пара asset ID у второго владельца. Освобождённая карта не входит в резерв.
    other = inventory(OTHER, 10001, 10003)
    assert сверить_резервы_инвентаря_steam(path, other) == {
        "карт_в_снимке": 2, "в_резерве": 1, "на_проверке": 2,
        "не_найдено_в_резерве": 0, "не_найдено_на_проверке": 1,
    }
    assert сверить_резервы_инвентаря_steam(path, inventory(OTHER)) == {
        "карт_в_снимке": 0, "в_резерве": 1, "на_проверке": 2,
        "не_найдено_в_резерве": 1, "не_найдено_на_проверке": 2,
    }
    assert сверить_резервы_инвентаря_steam(path, inventory(EMPTY, 10001)) == {
        "карт_в_снимке": 1, "в_резерве": 0, "на_проверке": 0,
        "не_найдено_в_резерве": 0, "не_найдено_на_проверке": 0,
    }
    assert path.read_bytes() == before


def test_reconcile_rejects_malformed_or_ambiguous_snapshot_before_reading(tmp_path):
    path = tmp_path / "core.sqlite3"
    valid = inventory(MAIN, 10001)
    card = valid.cards[0]
    for broken in (
        None, inventory("unknown"), inventory(MAIN, 10001, 10001),
        replace(valid, steamid64=OTHER), replace(valid, cards=[card]), replace(valid, cards=(None,)),
        replace(valid, cards=(replace(card, asset_id="010001"),)),
        replace(valid, cards=(replace(card, unit_id=card.unit_id.replace(":10001", ":010001")),)),
    ):
        with pytest.raises(ValueError):
            сверить_резервы_инвентаря_steam(path, broken)
    assert not path.exists()


def test_missing_database_does_not_create_zero_stock_or_files(tmp_path):
    path = tmp_path / "core.sqlite3"
    assert прочитать_резервы_профилей_steam(path, [MAIN]) is None
    assert сверить_резервы_инвентаря_steam(path, inventory(MAIN)) is None
    assert not path.exists()
    SQLiteТорговоеХранилище(path)
    assert прочитать_резервы_профилей_steam(path, [MAIN])[MAIN]["резервов"] == 0
    with pytest.raises(ValueError):
        прочитать_резервы_профилей_steam(path, ["<unknown>"])


@pytest.mark.parametrize("outcome, review", [
    (СостояниеВыдачи.ОШИБКА, 1),
    (СостояниеВыдачи.РУЧНАЯ_ПРОВЕРКА, 1),
    (СостояниеВыдачи.ВЫПОЛНЕНА, 0),
])
def test_reused_asset_only_counts_current_hold_and_pending_delivery(tmp_path, outcome, review):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    _, first = reserve(store, MAIN, "cancel", [111])
    store.освободить_резерв(first, подтверждённое_состояние=СостояниеЗаказа.ОТМЕНЁН)
    order = Заказ("Тест", "next", "cards", 1, СостояниеЗаказа.ОПЛАЧЕН, "next-event")
    store.зарезервировать(order, "next-hold", 1)
    attempt, _ = store.начать_выдачу(order, "next-hold", "next-attempt")
    assert прочитать_резервы_профилей_steam(path, [MAIN])[MAIN]["резервов"] == 1
    pending = сверить_резервы_инвентаря_steam(path, inventory(MAIN))
    assert pending["в_резерве"] == pending["не_найдено_в_резерве"] == 1
    store.зафиксировать_результат_выдачи(replace(attempt, состояние=outcome))
    finished = сверить_резервы_инвентаря_steam(path, inventory(MAIN))
    assert finished["в_резерве"] == finished["не_найдено_в_резерве"] == 0
    assert finished["на_проверке"] == finished["не_найдено_на_проверке"] == review
    assert прочитать_резервы_профилей_steam(path, [MAIN])[MAIN] == {
        "резервов": 0, "карточек": 0, "на_проверке": review, "неизвестных_выдач": 0,
    }


def test_profile_aggregates_exclude_private_and_invalid_values():
    valid = {"резервов": 1, "карточек": 2, "на_проверке": 1, "неизвестных_выдач": 1}
    for bad in (True, -1, 0, 3, 2**53, "1"):
        profiles = [{"steam_id": MAIN}, {"steam_id": OTHER}]
        _добавить_резервы_профилей(profiles, lambda owners: {
            MAIN: dict(valid, order_id="private"), OTHER: dict(valid, резервов=bad),
        })
        assert profiles[0]["резервы_ядра"] == valid
        assert "резервы_ядра" not in profiles[1]


@pytest.mark.parametrize("statement", [
    "PRAGMA user_version=1",
    "UPDATE inventory_units SET state='available', reservation_id=NULL, order_platform=NULL, order_id=NULL "
    "WHERE reservation_id='hold-private-multi'",
    "UPDATE orders SET state='delivered' WHERE order_id='uncertain'",
    "DELETE FROM reservation_units WHERE reservation_id='hold-private-multi' AND ordinal=1",
    "UPDATE inventory_units SET unit_id=replace(unit_id, ':10001', ':010001') WHERE reservation_id='hold-private-other'",
    "UPDATE reservation_units SET unit_id=replace(unit_id, ':10002', ':10001') WHERE reservation_id='hold-private-multi'",
    "INSERT INTO reservation_units VALUES ('hold-private-multi','unrelated',99)",
    "DELETE FROM reservation_units WHERE reservation_id='hold-private-single'; "
    "UPDATE inventory_units SET state='available', reservation_id=NULL, order_platform=NULL, order_id=NULL "
    "WHERE reservation_id='hold-private-single'",
    "UPDATE delivery_attempts SET order_id='non-steam' WHERE reservation_id='hold-private-single'",
])
def test_unconfirmed_ledger_never_becomes_a_free_balance(tmp_path, statement):
    path = tmp_path / "core.sqlite3"
    fixture_database(path)
    with sqlite3.connect(path) as db:
        db.executescript(statement)
    before = path.read_bytes()
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_резервы_профилей_steam(path, [OTHER, MAIN])
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        сверить_резервы_инвентаря_steam(path, inventory(OTHER, 10001))
    assert path.read_bytes() == before


def test_local_dashboard_limits_aggregates_to_known_profiles(tmp_path, monkeypatch):
    import steam_asf

    calls = []
    monkeypatch.setattr(steam_asf, "check_steam_id_binding_for_dashboard", lambda bot, steam_id: (
        calls.append((bot, steam_id)) or {"состояние": "подтверждено", "подключено": True, "совпадает": True}
    ))
    for action in ("get_inventory_for_dashboard", "get_farming_status_for_dashboard"):
        monkeypatch.setattr(steam_asf, action, lambda bot: calls.append(bot))
    path = tmp_path / "trading_core.sqlite3"
    fixture_database(path)
    (tmp_path / "steam_accounts.json").write_text(json.dumps({
        "active": "second", "accounts": {"second": {
            "display_name": "Второй", "steam_id": OTHER, "asf_bot": "Second",
        }},
    }), encoding="utf-8")
    before = path.read_bytes()
    server, token = создать_локальный_сервер(tmp_path, порт=0, токен="local-profile-aggregate-test-001")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/api/steam/accounts"
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url, timeout=3)
        assert error.value.code == 401
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = json.load(response)
        assert len(payload["аккаунты"]) == 1
        assert payload["аккаунты"][0]["резервы_ядра"] == {
            "резервов": 1, "карточек": 1, "на_проверке": 2, "неизвестных_выдач": 1,
        }
        assert all(value not in repr(payload) for value in (MAIN, "steam-card:", "private-", "hold-", "10004"))
        assert path.read_bytes() == before
        version = payload["аккаунты"][0]["версия_привязки"]

        def check(action):
            return urllib.request.urlopen(urllib.request.Request(
                url.removesuffix("accounts") + action,
                data=json.dumps({"профиль": "second"}).encode(),
                headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                         "If-Match": f'"{version}"'},
            ), timeout=3)

        with check("asf-identity-check") as response:
            assert json.load(response)["совпадает"] is True
        config = tmp_path / "steam_accounts.json"
        original = config.read_text(encoding="utf-8")
        for changed in (original.replace(OTHER, MAIN), original.replace("Second", "Another")):
            config.write_text(changed, encoding="utf-8")
            for action in ("asf-identity-check", "asf-farming-status", "inventory"):
                with pytest.raises(urllib.error.HTTPError) as stale:
                    check(action)
                assert stale.value.code == 412
        assert calls == [("Second", OTHER)]
        config.write_text(original, encoding="utf-8")
        with sqlite3.connect(path) as db:
            db.execute("PRAGMA user_version=1")
        with urllib.request.urlopen(request, timeout=3) as response:
            profiles = json.load(response)["аккаунты"]
        assert profiles[0]["имя"] == "second" and "резервы_ядра" not in profiles[0]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
