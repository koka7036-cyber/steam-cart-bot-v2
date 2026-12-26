"""Проверка старых снимков ядра без изменения исходной базы."""
from contextlib import closing
import sqlite3

import pytest

import runtime_backup as backup
from services.sqlite_trading_store import ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ

PHRASE = "synthetic-legacy-backup-passphrase-0123456789"


def legacy_database(path, quantity=1, trigger=False):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE orders (
                platform TEXT NOT NULL, order_id TEXT NOT NULL, product_id TEXT NOT NULL,
                quantity INTEGER NOT NULL CHECK(quantity > 0), state TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE, PRIMARY KEY(platform, order_id)
            );
            CREATE TABLE inventory_units (
                unit_id TEXT PRIMARY KEY, product_id TEXT NOT NULL, state TEXT NOT NULL,
                reservation_id TEXT, order_platform TEXT, order_id TEXT,
                FOREIGN KEY(reservation_id) REFERENCES reservations(reservation_id),
                FOREIGN KEY(order_platform, order_id) REFERENCES orders(platform, order_id)
            );
            CREATE TABLE reservations (
                reservation_id TEXT PRIMARY KEY, order_platform TEXT NOT NULL, order_id TEXT NOT NULL,
                product_id TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0), state TEXT NOT NULL,
                FOREIGN KEY(order_platform, order_id) REFERENCES orders(platform, order_id),
                UNIQUE(order_platform, order_id)
            );
            CREATE TABLE reservation_units (
                reservation_id TEXT NOT NULL REFERENCES reservations(reservation_id),
                unit_id TEXT NOT NULL REFERENCES inventory_units(unit_id), ordinal INTEGER NOT NULL,
                PRIMARY KEY(reservation_id, ordinal)
            );
            CREATE TABLE audit_log (
                audit_id INTEGER PRIMARY KEY AUTOINCREMENT, order_platform TEXT NOT NULL,
                order_id TEXT NOT NULL, action TEXT NOT NULL, details_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            );
            PRAGMA user_version=1;
        """)
        db.execute("INSERT INTO orders VALUES('FunPay','o','p',?,'reserved','idem')", (quantity,))
        db.execute("INSERT INTO reservations VALUES('r','FunPay','o','p',?,'reserved')", (quantity,))
        db.execute("INSERT INTO inventory_units VALUES('u','p','reserved','r','FunPay','o')")
        db.execute("INSERT INTO reservation_units VALUES('r','u',0)")
        if trigger:
            db.execute("CREATE TRIGGER unexpected AFTER UPDATE ON reservations BEGIN SELECT 1; END")


def test_legacy_snapshot_is_checked_in_memory_and_preserved(tmp_path):
    path = tmp_path / "trading_core.sqlite3"
    legacy_database(path)
    original = path.read_bytes()
    backup._validate_backup_member(path.name, original)
    assert path.read_bytes() == original
    archive = tmp_path / "legacy.scbkp"
    backup._publish_archive(archive, PHRASE, backup._archive_contents([(path.name, original)]))
    backup.verify_backup(archive, PHRASE)
    destination = tmp_path / "restored"
    backup.restore_backup(archive, destination, PHRASE)
    assert (destination / path.name).read_bytes() == original
    with closing(sqlite3.connect(destination / path.name)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    assert ТЕКУЩАЯ_ВЕРСИЯ_СХЕМЫ > 1


@pytest.mark.parametrize(("quantity", "trigger"), [(2, False), (1, True)])
def test_legacy_snapshot_with_broken_links_or_trigger_is_rejected(tmp_path, quantity, trigger):
    path = tmp_path / "trading_core.sqlite3"
    legacy_database(path, quantity, trigger)
    original = path.read_bytes()
    with pytest.raises(backup.RuntimeBackupError, match="trading core integrity"):
        backup._validate_backup_member(path.name, original)
    assert path.read_bytes() == original


@pytest.mark.parametrize("statement", [
    "CREATE TRIGGER unexpected AFTER INSERT ON orders BEGIN SELECT 1; END",
    "CREATE VIEW unexpected AS SELECT * FROM orders",
])
def test_current_snapshot_rejects_executable_objects(tmp_path, statement):
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    path = tmp_path / "trading_core.sqlite3"
    with SQLiteТорговоеХранилище(path):
        pass
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(statement)
    with pytest.raises(backup.RuntimeBackupError, match="trading core integrity"):
        backup._validate_backup_member(path.name, path.read_bytes())


def test_previous_schema_is_migrated_only_in_memory(tmp_path):
    from services.sqlite_trading_store import SQLiteТорговоеХранилище
    path = tmp_path / "trading_core.sqlite3"
    with SQLiteТорговоеХранилище(path):
        pass
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP INDEX delivery_external_reference_unique")
        db.execute("ALTER TABLE delivery_attempts DROP COLUMN external_provider")
        db.execute("ALTER TABLE delivery_attempts DROP COLUMN external_reference")
        db.execute("PRAGMA user_version=10")
    original = path.read_bytes()
    backup._validate_backup_member(path.name, original)
    assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 10
