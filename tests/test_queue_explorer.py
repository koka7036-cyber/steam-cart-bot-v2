"""Просмотр очереди без изменения базы и раскрытия служебных ключей."""
import hashlib
import sqlite3
import time

import pytest

from services.sqlite_trading_read_model import (
    прочитать_события_очереди, прочитать_события_на_проверке, прочитать_сводку_очереди,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def test_queue_states_pagination_and_source_are_read_only(tmp_path):
    path = tmp_path / "core.sqlite3"
    assert прочитать_события_очереди(path, "FunPay") is None
    assert not path.exists()
    SQLiteТорговоеХранилище(path)
    now = time.time()
    with sqlite3.connect(path) as db:
        for i in range(55):
            db.execute("INSERT INTO marketplace_events(source,event_id,event_type,idempotency_key,order_id,state,available_at) "
                       "VALUES('FunPay',?,'order_paid',?,?, 'pending',?)",
                       (f"private-event-{i}", f"private-key-{i}", f"order-{i}", now - 60))
        for source, ident, state, available in (
            ("FunPay", "delayed", "pending", now + 3600),
            ("FunPay", "processing", "processing", now),
            ("FunPay", "review", "manual_review", now),
            ("FunPay", "done", "processed", now),
            ("Playerok", "other", "pending", now),
        ):
            db.execute("INSERT INTO marketplace_events(source,event_id,event_type,idempotency_key,order_id,state,available_at) "
                       "VALUES(?,?,'paid',?,?,?,?)", (source, ident, "key-" + ident, ident, state, available))
    digest = hashlib.sha256(path.read_bytes()).digest()
    first = прочитать_события_очереди(path, "FunPay", состояние="ready")
    second = прочитать_события_очереди(path, "FunPay", first["до"], "ready")
    assert len(first["события"]) == 50 and len(second["события"]) == 5 and second["до"] is None
    assert all(row["состояние"] == "ready" and row["тип"] == "order_paid" for row in first["события"])
    for state in ("delayed", "processing", "manual_review", "processed"):
        rows = прочитать_события_очереди(path, "FunPay", состояние=state)["события"]
        assert len(rows) == 1 and rows[0]["состояние"] == state
    assert len(прочитать_события_очереди(path, "Playerok")["события"]) == 1
    assert "состояние" not in прочитать_события_на_проверке(path, "FunPay")["события"][0]
    assert "private-" not in repr(first)
    assert hashlib.sha256(path.read_bytes()).digest() == digest


def test_lease_counts_match_core_and_readonly_for_each_marketplace(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    with sqlite3.connect(path) as db:
        for index, (source, lease) in enumerate((
            ("FunPay", 0), ("FunPay", None), ("FunPay", time.time() + 3600),
            ("Playerok", 0), ("Playerok", "invalid"),
        )):
            db.execute(
                "INSERT INTO marketplace_events(source,event_id,event_type,idempotency_key,order_id,state,lease_until) "
                "VALUES(?,?,'paid',?,?,'processing',?)",
                (source, str(index), f"key-{index}", f"order-{index}", lease),
            )
    digest = hashlib.sha256(path.read_bytes()).digest()
    for source in ("FunPay", "Playerok"):
        expected = {"аренда_истекла": 1, "аренда_неизвестна": 1}
        readonly = прочитать_сводку_очереди(path, source, включить_аренды=True)
        assert {key: readonly[key] for key in expected} == expected
        assert store.сводка_очереди(source, включить_аренды=True) == readonly
        assert "аренда_истекла" not in прочитать_сводку_очереди(path, source)
    assert hashlib.sha256(path.read_bytes()).digest() == digest


@pytest.mark.parametrize("state", ["", "pending", "bad", None, []])
def test_queue_rejects_unknown_filter(tmp_path, state):
    with pytest.raises(ValueError):
        прочитать_события_очереди(tmp_path / "missing", "FunPay", состояние=state)


def test_processing_lease_filters_do_not_recover_or_expose_tokens(tmp_path, monkeypatch):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    monkeypatch.setattr("services.sqlite_trading_read_model.time.time", lambda: 1000)
    with sqlite3.connect(path) as db:
        for index, lease in enumerate((999, 1000, 1001, None, "invalid", float("inf"))):
            db.execute(
                "INSERT INTO marketplace_events(source,event_id,event_type,idempotency_key,order_id,state,lease_until,claim_token) "
                "VALUES('FunPay',?,'paid',?,?,'processing',?,?)",
                (str(index), f"key-{index}", f"order-{index}", lease, f"secret-claim-{index}"),
            )
    digest = hashlib.sha256(path.read_bytes()).digest()
    def rows(state):
        return прочитать_события_очереди(path, "FunPay", состояние=state)["события"]
    assert len(rows("processing")) == 6
    assert {row["заказ"] for row in rows("expired")} == {"order-0", "order-1"}
    assert {row["заказ"] for row in rows("unknown_lease")} == {"order-3", "order-4", "order-5"}
    assert {row["аренда"] for row in rows("all")} == {"active", "expired", "unknown_lease"}
    assert "secret-claim" not in repr(rows("all"))
    assert hashlib.sha256(path.read_bytes()).digest() == digest
