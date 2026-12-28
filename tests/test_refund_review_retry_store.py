"""Повтор ручной проверки возврата и открытие существующей базы без миграций."""
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from threading import Barrier

import pytest

from services.funpay_inbox_consumer import событие_возврата_funpay, событие_оплаты_funpay
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.sqlite_trading_store import SQLiteТорговоеХранилище, ОшибкаТорговогоХранилища
from services.trading_core import Заказ, СостояниеЗаказа


def event(source, *, refund=True):
    if source == "FunPay":
        return (событие_возврата_funpay if refund else событие_оплаты_funpay)("ABCD1234")
    return нормализовать_playerok_событие({
        "deal_id": "deal-1", "item_id": "item-1", "event_type": "DEAL_ROLLED_BACK" if refund else "ITEM_PAID",
        "status": "rolled_back" if refund else "paid",
    })


def queue_review(store, e, reason="refund_unconfirmed"):
    store.принять_событие(e)
    claim, = store.забрать_события(1, источник=e.источник)
    assert store.отправить_событие_на_проверку(e.источник, e.идентификатор,
                                            claim_token=claim.claim_token, причина=reason)
    with sqlite3.connect(store.путь) as db:
        return db.execute("SELECT receipt_id FROM marketplace_events WHERE source=? AND event_id=?",
                          (e.источник, e.идентификатор)).fetchone()[0]


def core_rows(path):
    with sqlite3.connect(path) as db:
        return {name: db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in ("orders", "inventory_units", "reservations", "reservation_units",
                             "marketplace_order_snapshots", "delivery_attempts")}


@pytest.mark.parametrize("source", ["FunPay", "Playerok"])
def test_refund_retry_is_atomic_and_does_not_change_stock(tmp_path, source):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("product", ("asset",))
    order = Заказ(source, "order", "product", 1, СостояниеЗаказа.ОПЛАЧЕН, f"{source}:order")
    store.зарезервировать(order, "reservation", 1)
    e = event(source)
    receipt = queue_review(store, e)
    before = core_rows(path)
    barrier = Barrier(8)

    def retry(_):
        other = SQLiteТорговоеХранилище(path, без_миграций=True)
        barrier.wait(timeout=10)
        return other.повторить_сверку_возврата(source, receipt)

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(retry, range(8))) == 1
    assert core_rows(path) == before
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT state, attempt_count, available_at, claim_token, lease_until "
                          "FROM marketplace_events WHERE receipt_id=?", (receipt,)).fetchone() == (
                              "pending", 0, 0, None, None)
        actions = db.execute("SELECT details_json FROM audit_log WHERE order_platform=? AND order_id=? "
                             "AND action='marketplace_event_requeued_after_review'",
                             (source, e.идентификатор)).fetchall()
        assert len(actions) == 1
        assert json.loads(actions[0][0])["receipt_id"] == receipt


@pytest.mark.parametrize("source", ["FunPay", "Playerok"])
def test_only_latest_refund_unconfirmed_review_can_be_retried(tmp_path, source):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    payment = event(source, refund=False)
    payment_receipt = queue_review(store, payment)
    assert not store.повторить_сверку_возврата(source, payment_receipt)
    refund = event(source)
    receipt = queue_review(store, refund, "reservation_conflict")
    assert not store.повторить_сверку_возврата(source, receipt)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO audit_log(order_platform,order_id,action,details_json) VALUES (?,?,?,?)",
                   (source, refund.идентификатор, "marketplace_event_manual_review", '{"reason":"refund_unconfirmed"}'))
        db.execute("INSERT INTO audit_log(order_platform,order_id,action,details_json) VALUES (?,?,?,?)",
                   (source, refund.идентификатор, "other_action", '{}'))
    assert not store.повторить_сверку_возврата(source, receipt)
    other_source = "Playerok" if source == "FunPay" else "FunPay"
    assert not store.повторить_сверку_возврата(other_source, receipt)
    for invalid in (True, 0, -1, "1", 2**63):
        with pytest.raises(ValueError):
            store.повторить_сверку_возврата(source, invalid)
    with pytest.raises(ValueError):
        store.повторить_сверку_возврата("Other", receipt)


def test_existing_database_without_migrations(tmp_path):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    store = SQLiteТорговоеХранилище(path, без_миграций=True)
    store.добавить_единицы("product", ("asset",))
    assert store.свободные_единицы("product") == ("asset",)
    read_only = SQLiteТорговоеХранилище(path, без_миграций=True, только_чтение=True)
    with pytest.raises(ОшибкаТорговогоХранилища):
        read_only.добавить_единицы("product", ("other",))
    missing = tmp_path / "missing" / "core.sqlite3"
    with pytest.raises(ОшибкаТорговогоХранилища):
        SQLiteТорговоеХранилище(missing, без_миграций=True)
    assert not missing.parent.exists()
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=1")
    with pytest.raises(ОшибкаТорговогоХранилища):
        SQLiteТорговоеХранилище(path, без_миграций=True)
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1


def test_missing_schema_is_rejected_after_open(tmp_path):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    store = SQLiteТорговоеХранилище(path, без_миграций=True)
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE supplier_stock_receipts")
    with pytest.raises(ОшибкаТорговогоХранилища):
        store.добавить_единицы("product", ("asset",))
    with pytest.raises(ОшибкаТорговогоХранилища):
        SQLiteТорговоеХранилище(path, без_миграций=True)


def test_added_trigger_is_rejected(tmp_path):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER unexpected AFTER INSERT ON audit_log BEGIN DELETE FROM orders; END")
    with pytest.raises(ОшибкаТорговогоХранилища):
        SQLiteТорговоеХранилище(path, без_миграций=True)


def test_symlink_is_rejected(tmp_path):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    link = tmp_path / "link.sqlite3"
    try:
        link.symlink_to(path)
    except OSError:
        pytest.skip("Нет разрешения создавать символьные ссылки")
    with pytest.raises(ОшибкаТорговогоХранилища):
        SQLiteТорговоеХранилище(link, без_миграций=True)


def test_existing_store_rejects_replaced_database(tmp_path):
    path = tmp_path / "core.sqlite3"
    replacement = tmp_path / "replacement.sqlite3"
    SQLiteТорговоеХранилище(path)
    SQLiteТорговоеХранилище(replacement)
    store = SQLiteТорговоеХранилище(path, без_миграций=True)
    path.replace(tmp_path / "original.sqlite3")
    replacement.replace(path)
    with pytest.raises(ОшибкаТорговогоХранилища):
        store.добавить_единицы("product", ("asset",))
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM inventory_units").fetchone()[0] == 0


def test_existing_store_rejects_hard_link(tmp_path):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    link = tmp_path / "linked.sqlite3"
    try:
        link.hardlink_to(path)
    except OSError:
        pytest.skip("Нет разрешения создавать жёсткие ссылки")
    with pytest.raises(ОшибкаТорговогоХранилища):
        SQLiteТорговоеХранилище(link, без_миграций=True)


def test_existing_store_closes_connection_if_path_changes_while_opening(tmp_path, monkeypatch):
    path = tmp_path / "core.sqlite3"
    replacement = tmp_path / "replacement.sqlite3"
    SQLiteТорговоеХранилище(path)
    SQLiteТорговоеХранилище(replacement)
    store = SQLiteТорговоеХранилище(path, без_миграций=True)
    connect = sqlite3.connect
    opened = []

    def replace_before_connect(*args, **kwargs):
        path.replace(tmp_path / "original.sqlite3")
        replacement.replace(path)
        connection = connect(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr(sqlite3, "connect", replace_before_connect)
    with pytest.raises(ОшибкаТорговогоХранилища, match="заменена"):
        store.добавить_единицы("product", ("asset",))
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM inventory_units").fetchone()[0] == 0
