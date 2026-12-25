"""Проверки безопасной проекции последних действий ядра."""
import sqlite3

import pytest

from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада, прочитать_последние_действия_ядра,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def test_recent_activity_is_bounded_allowlisted_and_read_only(tmp_path, monkeypatch):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    with sqlite3.connect(path) as db:
        db.executemany(
            "INSERT INTO audit_log(order_platform, order_id, action, details_json, created_at) VALUES (?,?,?,?,?)",
            [
                ("FunPay", "private-order", "marketplace_snapshot_created", '{"secret":"private-a"}', "2026-01-01T00:00:00Z"),
                ("inventory", "private-product", "inventory_units_added", '{"unit_ids":["private-unit"]}', "2026-01-02T00:00:00Z"),
                ("Playerok", "private-order-2", "reservation_created", '{"secret":"private-b"}', "2026-01-03T00:00:00Z"),
                ("FunPay", "private-order", "unknown_sensitive_action", '{"secret":"private-c"}', "2026-01-04T00:00:00Z"),
                ("inventory", "private-product", "marketplace_snapshot_created", '{}', "2026-01-05T00:00:00Z"),
                ("supplier", "private-receipt", "supplier_stock_received", '{"secret":"private-d"}', "2026-01-06T00:00:00Z"),
            ],
        )
    before = path.read_bytes()
    connect = sqlite3.connect

    def guarded_connect(*args, **kwargs):
        db = connect(*args, **kwargs)
        def authorizer(action, table, column, _database, _trigger):
            if action == sqlite3.SQLITE_READ and table == "audit_log" and column in {"order_id", "details_json"}:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(authorizer)
        return db

    monkeypatch.setattr(sqlite3, "connect", guarded_connect)
    rows = прочитать_последние_действия_ядра(path, лимит=3)
    assert [(r.действие, r.область) for r in rows] == [
        ("Поступление на склад", "Склад"),
        ("Товар зарезервирован", "Заказы"),
        ("Товар добавлен на склад", "Склад"),
    ]
    assert "private" not in repr(rows)
    assert path.read_bytes() == before


def test_missing_empty_and_corrupt_are_distinct(tmp_path):
    missing = tmp_path / "missing.sqlite3"
    assert прочитать_последние_действия_ядра(missing) is None
    assert not missing.exists()
    empty = tmp_path / "empty.sqlite3"
    SQLiteТорговоеХранилище(empty)
    assert прочитать_последние_действия_ядра(empty) == ()
    broken = tmp_path / "broken.sqlite3"
    broken.write_bytes(b"not a database")
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_последние_действия_ядра(broken)
    assert broken.read_bytes() == b"not a database"


@pytest.mark.parametrize("limit", [0, -1, 51, True, "5", None])
def test_invalid_limit_does_not_open_database(tmp_path, limit):
    missing = tmp_path / "missing.sqlite3"
    with pytest.raises(ValueError):
        прочитать_последние_действия_ядра(missing, лимит=limit)
    assert not missing.exists()


def test_invalid_timestamp_or_schema_is_not_reported_as_empty(tmp_path):
    path = tmp_path / "core.sqlite3"
    SQLiteТорговоеХранилище(path)
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO audit_log(order_platform, order_id, action, details_json, created_at) VALUES (?,?,?,?,?)",
            ("FunPay", "private", "marketplace_snapshot_created", "{}", "not-a-date"),
        )
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_последние_действия_ядра(path)
    with sqlite3.connect(path) as db:
        db.execute("DROP TABLE audit_log")
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_последние_действия_ядра(path)
