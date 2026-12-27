"""Просмотр очереди без изменения базы и раскрытия служебных ключей."""
import hashlib
import sqlite3
import time

import pytest

from services.sqlite_trading_read_model import прочитать_события_очереди, прочитать_события_на_проверке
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


@pytest.mark.parametrize("state", ["", "pending", "bad", None, []])
def test_queue_rejects_unknown_filter(tmp_path, state):
    with pytest.raises(ValueError):
        прочитать_события_очереди(tmp_path / "missing", "FunPay", состояние=state)
