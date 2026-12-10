import sqlite3
from pathlib import Path

from runtime.asf_maintenance import asf_maintenance
from runtime.process_guards import acquire_store_data_lock


def _create_database(root: Path, delivery_state: str) -> None:
    with sqlite3.connect(root / "trading_core.sqlite3") as connection:
        connection.execute("CREATE TABLE orders (state TEXT NOT NULL)")
        connection.execute("CREATE TABLE delivery_attempts (state TEXT NOT NULL)")
        connection.execute("INSERT INTO delivery_attempts VALUES (?)", (delivery_state,))


def test_maintenance_holds_store_lock_until_operation_leaves(tmp_path):
    _create_database(tmp_path, "delivered")
    with asf_maintenance(tmp_path, tmp_path) as idle:
        assert idle is True
        assert acquire_store_data_lock(tmp_path) is None
    lock = acquire_store_data_lock(tmp_path)
    assert lock is not None
    lock.close()


def test_maintenance_denies_unknown_delivery_and_missing_database(tmp_path):
    with asf_maintenance(tmp_path, tmp_path) as idle:
        assert idle is False
    assert not (tmp_path / "trading_core.sqlite3").exists()
    _create_database(tmp_path, "unknown")
    with asf_maintenance(tmp_path, tmp_path) as idle:
        assert idle is False
