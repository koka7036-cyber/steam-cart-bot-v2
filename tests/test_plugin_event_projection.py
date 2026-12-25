"""Проверки разрешённой проекции события без чтения деталей аудита."""
import json
import sqlite3

import pytest

from services.plugin_event_projection import project_plugin_event
from services.sqlite_trading_store import ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ


@pytest.fixture
def history(tmp_path):
    path = tmp_path / "core.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(f"PRAGMA user_version={ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ}")
        db.executescript("""
            CREATE TABLE audit_log(audit_id INTEGER PRIMARY KEY, order_platform TEXT,
                order_id TEXT, action TEXT, created_at TEXT, details_json TEXT);
            CREATE TABLE orders(platform TEXT, order_id TEXT, product_id TEXT, quantity INTEGER, state TEXT);
            CREATE TABLE marketplace_order_snapshots(platform TEXT, order_id TEXT, product_id TEXT,
                quantity INTEGER, state TEXT);
            CREATE TABLE inventory_units(product_id TEXT, state TEXT);
        """)
        db.execute("INSERT INTO audit_log VALUES (1, 'FunPay', 'private-order', "
                   "'marketplace_snapshot_created', '2026-01-01', 'private-secret')")
        db.execute("INSERT INTO marketplace_order_snapshots VALUES "
                   "('FunPay', 'private-order', 'key-1', 3, 'paid')")
        db.executemany("INSERT INTO inventory_units VALUES (?, ?)", [
            ("key-1", "available"), ("key-1", "available"), ("key-1", "reserved"), ("other", "available"),
        ])
    return path, (1, "marketplace_snapshot_created", "2026-01-01")


@pytest.mark.parametrize(("permissions", "expected"), [
    ((), {}),
    (("events.subscribe",), {}),
    (("orders.read",), {"snapshot": "current", "order": {"platform": "FunPay", "state": "paid", "quantity": 3}}),
    (("inventory.read",), {"snapshot": "current", "inventory": {"available": 2}}),
    (("catalog.read",), {"snapshot": "current", "catalog": {"product_id": "key-1"}}),
    (("orders.read", "inventory.read", "catalog.read"), {
        "snapshot": "current", "order": {"platform": "FunPay", "state": "paid", "quantity": 3},
        "inventory": {"available": 2}, "catalog": {"product_id": "key-1"},
    }),
])
def test_projection_is_limited_by_permissions(history, permissions, expected):
    path, row = history
    original = path.read_bytes()
    result = project_plugin_event(path, row, permissions)
    assert result == expected
    assert "private" not in json.dumps(result)
    assert path.read_bytes() == original


@pytest.mark.parametrize("row", [(2, "marketplace_snapshot_created", "2026-01-01"),
                                  (1, "marketplace_snapshot_updated", "2026-01-01"),
                                  (1, "marketplace_snapshot_created", "different"),
                                  (True, "marketplace_snapshot_created", "2026-01-01"),
                                  (1, [], "2026-01-01")])
def test_mismatched_event_rejected(history, row):
    with pytest.raises(ValueError):
        project_plugin_event(history[0], row, ("orders.read",))


@pytest.mark.parametrize("change", [
    "PRAGMA user_version=1",
    "DELETE FROM marketplace_order_snapshots",
    "UPDATE marketplace_order_snapshots SET state='unknown'",
    "UPDATE marketplace_order_snapshots SET quantity=0",
    "UPDATE audit_log SET order_platform='unknown'",
    "DROP TABLE inventory_units",
])
def test_invalid_schema_or_link_rejected(history, change):
    path, row = history
    with sqlite3.connect(path) as db:
        db.execute(change)
    with pytest.raises(ValueError):
        project_plugin_event(path, row, ("orders.read",))


def test_no_permissions_does_not_open_database(tmp_path):
    assert project_plugin_event(tmp_path / "absent", None, ()) == {}
    assert not (tmp_path / "absent").exists()


def test_current_snapshot_is_not_historical(history):
    path, row = history
    with sqlite3.connect(path) as db:
        db.execute("UPDATE marketplace_order_snapshots SET state='completed', quantity=5")
    result = project_plugin_event(path, row, ("orders.read",))
    assert result["snapshot"] == "current"
    assert result["order"]["state"] == "completed" and result["order"]["quantity"] == 5


def test_audit_details_never_selected(history, monkeypatch):
    from services import plugin_event_projection as module
    connect = sqlite3.connect
    def guarded(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_authorizer(lambda action, table, column, *_:
            sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ and table == "audit_log"
            and column == "details_json" else sqlite3.SQLITE_OK)
        return db
    monkeypatch.setattr(module.sqlite3, "connect", guarded)
    assert project_plugin_event(*history, ("orders.read",))["order"]["quantity"] == 3

def test_other_platform_and_core_identifier_limits(history):
    path, row = history
    product = "p" * 256
    with sqlite3.connect(path) as db:
        db.execute("UPDATE audit_log SET order_platform='OtherMarket'")
        db.execute("UPDATE marketplace_order_snapshots SET platform='OtherMarket', product_id=?, quantity=?",
                   (product, 1_000_001))
    result = project_plugin_event(path, row, ("orders.read", "catalog.read"))
    assert result["order"] == {"platform": "OtherMarket", "state": "paid", "quantity": 1_000_001}
    assert result["catalog"]["product_id"] == product
