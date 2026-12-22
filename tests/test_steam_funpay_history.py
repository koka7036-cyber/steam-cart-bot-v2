"""История прежних обменов FunPay на изолированных данных."""
import json
import os
import sqlite3
from contextlib import closing

import pytest

from services import steam_funpay_history as history
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_funpay_history import ЗаписьЖурналаFunPay, прочитать_журнал_funpay
from services.trading_core import Заказ, СостояниеЗаказа


MAIN = "76561198000000001"
OTHER = "76561198000000002"
OFFER = "9012390123"


def ledger(tmp_path, orders):
    path = tmp_path / "ledger.json"
    path.write_text(json.dumps({"orders": orders}), encoding="utf-8")
    return path


def row(owner=MAIN, assets=(8217, 8218), **extra):
    return {
        "status": "offer_sent", "steam_trade_offer_id": OFFER, "trade_offer_created_at": 200,
        "reservation": {"steamid64": owner, "asset_ids": list(assets)},
        **extra,
    }


def core(path, *, owner=MAIN, key="ABCD", assets=(8217, 8218), offer=OFFER, platform="FunPay", started=True):
    store = SQLiteТорговоеХранилище(path)
    units = tuple(сформировать_идентификатор_единицы(owner, asset) for asset in assets)
    store.добавить_единицы("cards", units)
    order = Заказ(platform, key, "cards", 1, СостояниеЗаказа.ОПЛАЧЕН, "event-" + key)
    store.зарезервировать_точные_единицы(order, "hold-" + key, units)
    if started:
        attempt, _ = store.начать_выдачу(order, "hold-" + key, "attempt-" + key)
        if offer:
            store.привязать_внешнюю_ссылку(attempt.идентификатор, "steam_trade_offer", offer)


def test_scoped_history_redacts_secrets_distinguishes_owner_from_recipient_and_orders_by_time(tmp_path):
    path = ledger(tmp_path, {
        "fp-order-ABCD": row(funpay_order_number="abcd", buyer="private", updated_at=999),
        "other": row(OTHER, steam_trade_offer_id=1234, steam_trade_partner_id=MAIN),
        "ordinary": {"status": "reserved", "reservation": {"steamid64": MAIN, "asset_ids": [1111]}},
        "refund": {"status": "refund_review", "reservation": {"steamid64": MAIN, "asset_ids": [2222]}},
        "pending": {"status": "delivery_uncertain", "delivery_attempt_started_at": 300,
                    "reservation": {"steamid64": MAIN, "asset_ids": ["4444"]}},
        "finished": {"status": "completed", "consumed_steamid64": MAIN, "consumed_asset_ids": ["5555"],
                     "reservation": None, "updated_at": 400, "notes": ["private"], "steam_trade_partner_id": OTHER},
        "unknown": row(assets=[6666], status="https://private", steam_trade_offer_id=5678, trade_offer_created_at=True),
    })
    missing = tmp_path / "no.sqlite3"
    result = прочитать_журнал_funpay(path, missing, MAIN)
    assert result.состояние == "готов" and result.ядро == "нет_файла" and not result.есть_пропуски
    assert result.изменён == int(path.stat().st_mtime)
    assert result.записи == (
        ЗаписьЖурналаFunPay(400, "Завершено", 1, "Нет данных"),
        ЗаписьЖурналаFunPay(300, "Исход неизвестен", 1, "Нет данных", ("Результат отправки неизвестен",)),
        ЗаписьЖурналаFunPay(200, "Предложение отправлено", 2, "Нет данных"),
        ЗаписьЖурналаFunPay(None, "На проверке", 1, "Нет данных", ("Статус требует уточнения",)),
    )
    assert all(value not in repr(result) for value in (MAIN, OTHER, OFFER, "ABCD", "private", "8217", "4444"))
    assert len(прочитать_журнал_funpay(path, missing, OTHER).записи) == 1
    assert not missing.exists()


@pytest.mark.parametrize("record", [
    None, row(None, steam_trade_partner_id=MAIN), row(assets=[True]), row(assets=["09"]),
    row(assets=[1, "1"]), row(assets=["２"]), row(assets=[]), row(assets=[["1"]]),
    row(consumed_asset_ids=[8217, 8218], consumed_steamid64=OTHER),
    row(consumed_asset_ids=[8217], consumed_steamid64=MAIN), row(consumed_asset_ids=[8217]),
    row(consumed_steamid64=OTHER), row(key="different"), row(funpay_order_number="EFGH"),
    {"status": "completed", "consumed_asset_ids": ["8217"], "expected_steamid64": MAIN},
])
def test_untrusted_binding_only_sets_gap_flag(tmp_path, record):
    path = ledger(tmp_path, {"fp-order-ABCD": record})
    result = прочитать_журнал_funpay(path, tmp_path / "missing", MAIN)
    assert result.состояние == "готов" and result.есть_пропуски and not result.записи


def test_duplicate_offers_across_profiles_or_with_no_owner_cannot_be_attributed(tmp_path):
    for owner in (OTHER, None):
        path = ledger(tmp_path, {"first": row(), "second": row(owner, steam_trade_offer_id=int(OFFER))})
        for selected in (MAIN, OTHER):
            result = прочитать_журнал_funpay(path, tmp_path / "missing", selected)
            assert result.есть_пропуски and not result.записи


def test_duplicate_in_one_profile_counts_once_and_requires_review(tmp_path):
    path = ledger(tmp_path, {"first": row(), "second": row(assets=[8218, 8217])})
    result = прочитать_журнал_funpay(path, tmp_path / "missing", MAIN)
    item, = result.записи
    assert result.есть_пропуски and item.проверка and item.сверка == "Нужна проверка"


@pytest.mark.parametrize(("kwargs", "expected"), [
    ({}, "Есть в ядре"), ({"offer": None}, "Есть в ядре"), ({"started": False}, "Нет совпадения"),
    ({"owner": OTHER}, "Нужна проверка"), ({"assets": (8217, 9999)}, "Нужна проверка"),
    ({"offer": "23456"}, "Нужна проверка"), ({"key": "EFGH"}, "Нужна проверка"),
    ({"platform": "Playerok"}, "Нужна проверка"),
    ({"key": "EFGH", "offer": "23456"}, "Нет совпадения"),
])
def test_matches_only_exact_funpay_attempt_and_checks_external_reference(tmp_path, kwargs, expected):
    path = ledger(tmp_path, {"fp-order-ABCD": row(funpay_order_number="abcd")})
    db = tmp_path / "core.sqlite3"
    core(db, **kwargs)
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    result = прочитать_журнал_funpay(path, db, MAIN)
    item, = result.записи
    assert result.ядро == "доступно" and item.сверка == expected
    assert item.проверка == (expected == "Нужна проверка")
    if "owner" in kwargs or "assets" in kwargs:
        assert item.причины == ("Состав резерва расходится",)
    elif expected == "Нужна проверка":
        assert item.причины == ("Привязка обмена расходится",)
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}


@pytest.mark.parametrize(("status", "started", "offer", "expected"), [
    ("reserved", 90, None, None), ("reserved", 200, None, None),
    ("offer_sent", 90, OFFER, None), ("delivery_uncertain", 210, None, 210),
    ("delivery_uncertain", 90, None, None), ("sending", 220, None, 220),
])
def test_new_reservation_does_not_inherit_previous_owners_offer(tmp_path, status, started, offer, expected):
    record = row(status=status, trade_offer_created_at=100, steam_trade_offer_id=offer,
                 delivery_attempt_started_at=started, delivery_attempts=2, updated_at=300)
    record["reservation"]["created_at"] = 200
    result = прочитать_журнал_funpay(ledger(tmp_path, {"fp-order-ABCD": record}), tmp_path / "missing", MAIN)
    if expected is None:
        assert not result.записи and result.есть_пропуски
    else:
        assert [r.время for r in result.записи] == [expected]


def test_payment_discrepancy_keeps_sent_order_in_review_without_details(tmp_path):
    path = ledger(tmp_path, {"fp-order-ABCD": row(payment_terms_mismatch=True, buyer="private")})
    item, = прочитать_журнал_funpay(path, tmp_path / "missing", MAIN).записи
    assert item.проверка and item.состояние == "Предложение отправлено" and "private" not in repr(item)


def test_uncertain_core_attempt_requires_review_even_if_file_reports_success(tmp_path):
    path = ledger(tmp_path, {"fp-order-ABCD": row(status="completed")})
    db = tmp_path / "core.sqlite3"
    core(db)
    SQLiteТорговоеХранилище(db).восстановить_прерванные_выдачи()
    item, = прочитать_журнал_funpay(path, db, MAIN).записи
    assert item.проверка and item.состояние == "Завершено" and item.сверка == "Нужна проверка"
    assert item.причины == ("Ядро ожидает сверки",)


@pytest.mark.parametrize(("status", "reason"), [
    ("delivery_uncertain", "Результат отправки неизвестен"),
    ("offer_pending_confirmation", "Нет подтверждения ASF"),
    ("refund_review", "Нужна сверка возврата"),
    ("completion_review", "Нужна сверка завершения"),
    ("retry_required", "Нужно проверить предыдущую попытку"),
    ("private-value", "Статус требует уточнения"),
])
def test_review_reasons_use_safe_text_and_keep_multiple_signals(tmp_path, status, reason):
    record = row(status=status, payment_terms_mismatch=True, manual_review_reason="private-value")
    path = ledger(tmp_path, {"fp-order-ABCD": record})
    item, = прочитать_журнал_funpay(path, tmp_path / "missing", MAIN).записи
    assert item.проверка and item.причины == (reason, "Условия оплаты расходятся")
    if status == "retry_required":
        assert item.состояние == "Ожидает решения"
    assert "private-value" not in repr(item)


@pytest.mark.parametrize(("status", "code", "label"), [
    ("delivery_uncertain", "wrong_recipient", "Получатель не совпадает"),
    ("delivery_uncertain", "asset_count_mismatch", "Количество карт расходится"),
    ("delivery_uncertain", "recipient_unverified", "Получатель не подтверждён"),
    ("completion_review", "cache_reconcile_failed", "Не удалось сверить остатки"),
    ("review", "wrong_recipient", "Получатель не совпадает"),
    ("delivery_uncertain", "offer_result_persistence_failed", "Не удалось сохранить результат обмена"),
])
def test_manual_review_uses_only_known_current_reason(tmp_path, status, code, label):
    record = row(status=status, manual_review_reason=code, steam_offer_checked_at=300,
                 steam_offer_status="accepted", notes=["private"], payment_terms_mismatch=True)
    path = ledger(tmp_path, {"fp-order-ABCD": record})
    item, = прочитать_журнал_funpay(path, tmp_path / "missing", MAIN).записи
    assert item.причины == (label, "Условия оплаты расходятся")
    assert all(value not in repr(item) for value in (code, "private", OFFER))


@pytest.mark.parametrize(("status", "code", "checked", "expected"), [
    ("completed", "wrong_recipient", 300, ()),
    ("offer_sent", "wrong_recipient", 300, ()),
    ("delivery_uncertain", "wrong_recipient", 100, ("Результат отправки неизвестен",)),
    ("delivery_uncertain", ["private"], 300, ("Результат отправки неизвестен",)),
    ("completion_review", "asset_count_mismatch", 300, ("Нужна сверка завершения",)),
])
def test_resolved_irrelevant_or_malformed_reason_is_not_replayed(tmp_path, status, code, checked, expected):
    record = row(status=status, manual_review_reason=code, steam_offer_checked_at=checked)
    path = ledger(tmp_path, {"fp-order-ABCD": record})
    item, = прочитать_журнал_funpay(path, tmp_path / "missing", MAIN).записи
    assert item.причины == expected


def test_awaiting_confirmation_is_reviewed_even_when_offer_has_a_number(tmp_path):
    path = ledger(tmp_path, {"fp-order-ABCD": row(status="offer_pending_confirmation")})
    db = tmp_path / "core.sqlite3"
    core(db)
    item, = прочитать_журнал_funpay(path, db, MAIN).записи
    assert item.сверка == "Есть в ядре" and item.проверка
    assert item.причины == ("Нет подтверждения ASF",)


def test_merged_duplicate_retains_reasons_and_omits_raw_text(tmp_path):
    path = ledger(tmp_path, {"fp-order-ABCD": row(payment_terms_mismatch=True),
                             "dup": row(status="delivery_uncertain", trade_offer_created_at=300)})
    item, = прочитать_журнал_funpay(path, tmp_path / "missing", MAIN).записи
    assert set(item.причины) == {"Повтор номера обмена", "Результат отправки неизвестен", "Условия оплаты расходятся"}
    assert len(item.причины) == 3


def test_missing_empty_and_damaged_sources(tmp_path):
    path, db = tmp_path / "ledger.json", tmp_path / "core.sqlite3"
    missing = прочитать_журнал_funpay(path, db, MAIN)
    assert missing.состояние == "нет_файла" and missing.изменён is None and not path.exists()
    assert missing.ядро == "не_проверялось" and not db.exists()
    empty = прочитать_журнал_funpay(ledger(tmp_path, {}), db, MAIN)
    assert empty.состояние == "готов" and not empty.есть_пропуски and not empty.записи
    for raw in ('', '{}', '{"orders":[]}', '{"orders":{},"orders":{}}', '{"orders":{},"bad":NaN}'):
        path.write_text(raw, encoding="utf-8")
        broken = прочитать_журнал_funpay(path, db, MAIN)
        assert broken.состояние == "ошибка" and not broken.записи and broken.ядро == "не_проверялось"
    path = ledger(tmp_path, {"fp-order-ABCD": row()})
    db.write_bytes(b"broken")
    result = прочитать_журнал_funpay(path, db, MAIN)
    assert result.ядро == "ошибка" and result.записи[0].сверка == "Нет данных"


def test_rejects_bad_owner_and_linked_or_oversized_sources(tmp_path):
    path = ledger(tmp_path, {"fp-order-ABCD": row()})
    db = tmp_path / "core.sqlite3"
    core(db)
    with pytest.raises(ValueError):
        прочитать_журнал_funpay(path, db, "")
    (tmp_path / "alias").hardlink_to(db)
    assert прочитать_журнал_funpay(path, db, MAIN).ядро == "ошибка"
    (tmp_path / "alias2").hardlink_to(path)
    assert прочитать_журнал_funpay(path, db, MAIN).состояние == "ошибка"
    big = tmp_path / "big.json"
    with big.open("wb") as stream:
        stream.write(b'{"orders":{}}')
        stream.seek(8 * 1024 * 1024)
        stream.write(b" ")
    assert прочитать_журнал_funpay(big, db, MAIN).состояние == "ошибка"


def test_changed_file_during_read_is_not_published(tmp_path, monkeypatch):
    path = ledger(tmp_path, {"fp-order-ABCD": row()})
    original = history.прочитать_json_источник

    def changed(*args):
        data = original(*args)
        ledger(tmp_path, {})
        return data

    monkeypatch.setattr(history, "прочитать_json_источник", changed)
    result = прочитать_журнал_funpay(path, tmp_path / "missing", MAIN)
    assert result.состояние == "ошибка" and not result.записи


@pytest.mark.parametrize("damage", [
    "UPDATE reservations SET unit_count = 1",
    "DELETE FROM audit_log WHERE action = 'delivery_started'",
    "DELETE FROM audit_log WHERE action = 'delivery_external_reference_attached'",
])
def test_inconsistent_core_cannot_claim_a_match(tmp_path, damage):
    path = ledger(tmp_path, {"fp-order-ABCD": row()})
    db = tmp_path / "core.sqlite3"
    core(db)
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute(damage)
    result = прочитать_журнал_funpay(path, db, MAIN)
    assert result.ядро == "ошибка" and result.записи[0].сверка == "Нет данных"


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal", ""])
def test_no_sidecar_creation_or_recovery_on_read(tmp_path, suffix):
    path = ledger(tmp_path, {"fp-order-ABCD": row()})
    db = tmp_path / "core.sqlite3"
    core(db)
    if suffix:
        db.with_name(db.name + suffix).write_bytes(b"unfinished")
    else:
        with closing(sqlite3.connect(db)) as connection:
            assert connection.execute("PRAGMA journal_mode = WAL").fetchone()[0] == "wal"
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    result = прочитать_журнал_funpay(path, db, MAIN)
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}
    assert result.ядро == "ошибка" and result.записи[0].сверка == "Нет данных"


def test_attempt_without_offer_keeps_unknown_date_and_still_checks_exact_units(tmp_path):
    path = ledger(tmp_path, {"fp-order-ABCD": {
        "status": "sending", "reservation": {"steamid64": MAIN, "asset_ids": [8218, "8217"]},
    }})
    db = tmp_path / "core.sqlite3"
    core(db, offer=None)
    item, = прочитать_журнал_funpay(path, db, MAIN).записи
    assert item.время is None and item.сверка == "Есть в ядре"


def test_changed_database_rejects_all_matches(tmp_path, monkeypatch):
    path = ledger(tmp_path, {"fp-order-ABCD": row()})
    db = tmp_path / "core.sqlite3"
    core(db)
    original = history._сверить

    def changed(connection, attempt):
        assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
        match = original(connection, attempt)
        os.utime(db, (100, 100))
        return match

    monkeypatch.setattr(history, "_сверить", changed)
    result = прочитать_журнал_funpay(path, db, MAIN)
    assert result.ядро == "ошибка" and result.записи[0].сверка == "Нет данных"
