"""Сверка финансов и подтверждённых выдач на синтетических данных."""
from dataclasses import replace
import json
import os
import sqlite3

import pytest

from services.delivery_execution import ИсполнительВыдачи
from services.financial_delivery_reconciliation import (
    read_financial_delivery_reconciliation, reconcile_financial_deliveries,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.trading_core import Заказ, СостояниеЗаказа, СостояниеВыдачи


def record(order_id="one", **changes):
    row = {"confirmed": True, "platform": "FunPay", "order_id": order_id,
           "revenue": "100", "cost": "60", "commission": "5", "currency": "RUB"}
    return dict(row, **changes)


def test_exact_identity_duplicates_orphans_and_currencies():
    deliveries = [("FunPay", "one"), ("Playerok", "two"), ("FunPay", "three")]
    records = [record(), record(), record("two", platform="Playerok", currency="USD"),
               record("orphan"), record("unconfirmed", confirmed=False), record(None)]
    result = reconcile_financial_deliveries(deliveries, records)
    assert result == {"выдач_подтверждено": 3, "сверено": 1, "без_записи": 1,
                      "дубли": 1, "без_подтвержденной_выдачи": 1, "неполные_записи": 0,
                      "без_идентификатора": 1, "неподтвержденные_записи": 1,
                      "валюты_различаются": True}
    assert "FunPay" not in json.dumps(result) and "one" not in json.dumps(result)


@pytest.mark.parametrize("changes", [{"revenue": "NaN"}, {"cost": "-1"}, {"commission": None},
    {"currency": "rub"}, {"refunds": "0"}, {"expenses": "0"}])
def test_incomplete_amounts_are_not_matched(changes):
    result = reconcile_financial_deliveries([("FunPay", "one")], [record(**changes)])
    assert result["сверено"] == 0 and result["неполные_записи"] == 1
    assert result["без_записи"] == 0


@pytest.mark.parametrize("refund, matched", [(None, 0), ("0", 0), ("101", 0), ("20", 1)])
def test_refund_requires_explicit_adjustment(refund, matched):
    row = record() if refund is None else record(refunds=refund, expenses="0")
    result = reconcile_financial_deliveries([("FunPay", "one", "refunded")], [row])
    assert result["выдач_подтверждено"] == 1
    assert result["сверено"] == matched
    assert result["неполные_записи"] == 1 - matched


def test_invalid_or_duplicate_delivery_and_limit_are_rejected():
    for deliveries in ([("FunPay", "one"), ("FunPay", "one")], [("FunPay", "one", "unknown")],
                       [("FunPay", "one")] * 10001):
        with pytest.raises(ValueError):
            reconcile_financial_deliveries(deliveries, [])
    with pytest.raises(ValueError):
        reconcile_financial_deliveries([], [None])


def delivered_database(path):
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("product", ["private-unit"])
    order = Заказ("FunPay", "one", "product", 1, СостояниеЗаказа.ОПЛАЧЕН, "private-key")
    reserve = store.создать(order, 1)
    def deliver(attempt):
        return replace(attempt, состояние=СостояниеВыдачи.ВЫПОЛНЕНА)
    ИсполнительВыдачи(store).выполнить(order, reserve, "private-delivery-key", deliver)
    store.закрыть()


def test_reads_real_core_without_mutating_or_returning_private_data(tmp_path):
    path = tmp_path / "core.sqlite3"
    delivered_database(path)
    before = path.read_bytes()
    result = read_financial_delivery_reconciliation(path, [record()])
    assert result["выдач_подтверждено"] == result["сверено"] == 1
    assert path.read_bytes() == before
    assert all(value not in repr(result) for value in ("private", "product", "FunPay"))


def test_refund_snapshot_requires_adjustment_even_after_delivered(tmp_path):
    path = tmp_path / "core.sqlite3"
    delivered_database(path)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO marketplace_order_snapshots(platform,order_id,product_id,quantity,state,idempotency_key,revision) "
                   "VALUES ('FunPay','one','product',1,'refunded','snapshot-key',1)")
    result = read_financial_delivery_reconciliation(path, [record()])
    assert result["выдач_подтверждено"] == 1 and result["сверено"] == 0
    assert read_financial_delivery_reconciliation(path, [record(refunds="20", expenses="0")])["сверено"] == 1


@pytest.mark.parametrize("damage", ["version", "audit", "reservation", "snapshot"])
def test_corrupt_or_unconfirmed_core_is_rejected(tmp_path, damage):
    path = tmp_path / "core.sqlite3"
    delivered_database(path)
    with sqlite3.connect(path) as db:
        if damage == "version":
            db.execute("PRAGMA user_version=1")
        elif damage == "audit":
            db.execute("DELETE FROM audit_log WHERE action='delivery_confirmed'")
        elif damage == "reservation":
            db.execute("UPDATE reservations SET state='reserved'")
        else:
            db.execute("INSERT INTO marketplace_order_snapshots(platform,order_id,product_id,quantity,state,idempotency_key,revision) "
                       "VALUES ('FunPay','one','product',1,'cancelled','snapshot-key',1)")
    with pytest.raises(ValueError):
        read_financial_delivery_reconciliation(path, [record()])


def test_missing_or_linked_database_is_never_created_or_followed(tmp_path):
    path = tmp_path / "absent.sqlite3"
    assert read_financial_delivery_reconciliation(path, []) is None
    assert not path.exists()
    source = tmp_path / "core.sqlite3"
    delivered_database(source)
    link = tmp_path / "linked.sqlite3"
    try:
        os.link(source, link)
    except OSError:
        pytest.skip("Жёсткие ссылки недоступны")
    with pytest.raises(ValueError):
        read_financial_delivery_reconciliation(link, [record()])

def test_local_panel_reconciliation_requires_auth_and_does_not_change_sources(tmp_path):
    import threading
    import urllib.error
    import urllib.request
    from dashboard_local import создать_локальный_сервер

    core = tmp_path / "trading_core.sqlite3"
    delivered_database(core)
    finance = tmp_path / "financial_records.json"
    finance.write_text(json.dumps([record()]), encoding="utf-8")
    before = (core.read_bytes(), finance.read_bytes())
    server, token = создать_локальный_сервер(tmp_path, порт=0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    base = f"http://127.0.0.1:{server.server_port}/api/finance/delivery-reconciliation"
    def request(url, authorized=True):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if authorized else {})
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)
    try:
        for url, authorized, code in ((base, False, 401), (base + "?period=7d", True, 400)):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(url, authorized)
            assert error.value.code == code
        result = request(base)
        assert result["выдач_подтверждено"] == result["сверено"] == 1
        assert (core.read_bytes(), finance.read_bytes()) == before
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)


@pytest.mark.parametrize("damage", ["delivery_id", "reservation_id", "duplicate_audit", "duplicate_json",
                                   "oversized_audit", "unit_state", "unit_owner", "missing_mapping",
                                   "extra_unit", "duplicate_mapping"])
def test_audit_and_physical_units_must_match_exactly(tmp_path, damage):
    path = tmp_path / "core.sqlite3"
    delivered_database(path)
    with sqlite3.connect(path) as db:
        raw = db.execute("SELECT details_json FROM audit_log WHERE action='delivery_confirmed'").fetchone()[0]
        details = json.loads(raw)
        if damage in ("delivery_id", "reservation_id"):
            details[damage] = "foreign"
            db.execute("UPDATE audit_log SET details_json=? WHERE action='delivery_confirmed'", (json.dumps(details),))
        elif damage == "duplicate_audit":
            db.execute("INSERT INTO audit_log(order_platform,order_id,action,details_json) "
                       "SELECT order_platform,order_id,action,details_json FROM audit_log WHERE action='delivery_confirmed'")
        elif damage == "duplicate_json":
            raw = raw[:-1] + ', "delivery_id": "foreign"}'
            db.execute("UPDATE audit_log SET details_json=? WHERE action='delivery_confirmed'", (raw,))
        elif damage == "oversized_audit":
            details["extra"] = "x" * 5000
            db.execute("UPDATE audit_log SET details_json=? WHERE action='delivery_confirmed'", (json.dumps(details),))
        elif damage == "unit_state":
            db.execute("UPDATE inventory_units SET state='available'")
        elif damage == "unit_owner":
            db.execute("UPDATE inventory_units SET order_id='foreign'")
        elif damage == "missing_mapping":
            db.execute("DELETE FROM reservation_units")
        elif damage == "extra_unit":
            db.execute("INSERT INTO inventory_units(unit_id,product_id,state,reservation_id,order_platform,order_id) "
                       "SELECT 'extra',product_id,state,reservation_id,order_platform,order_id FROM inventory_units")
        else:
            db.execute("INSERT INTO reservation_units(reservation_id,unit_id,ordinal) "
                       "SELECT reservation_id,unit_id,ordinal+1 FROM reservation_units")
    with pytest.raises(ValueError):
        read_financial_delivery_reconciliation(path, [record()])


def test_remote_database_is_rejected_before_filesystem_access(tmp_path, monkeypatch):
    from services import financial_delivery_reconciliation as module
    monkeypatch.setattr(module, "_remote_database", lambda _: True)
    def forbidden(*args, **kwargs):
        raise AssertionError("Удалённую базу нельзя проверять на диске")
    monkeypatch.setattr(module.Path, "exists", forbidden)
    with pytest.raises(ValueError, match="Сетевая"):
        read_financial_delivery_reconciliation(tmp_path / "remote.sqlite3", [])


def test_unc_path_is_rejected_without_access():
    from services.financial_delivery_reconciliation import _remote_database
    assert _remote_database(chr(92) * 2 + "server" + chr(92) + "share")
    assert _remote_database("//server/share")
