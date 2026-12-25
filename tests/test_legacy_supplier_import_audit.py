"""Read-only агрегированный аудит legacy поставок без раскрытия данных."""
import json
import sqlite3
import sys

from services.legacy_migration_audit import аудировать_legacy_поставки
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_delivery_vault import ЗашифрованноеХранилищеВыдачи
from services.supplier_littlefox_decoder import ДекодерПоставкиLittleFox
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки
from scripts.audit_legacy_supplier_imports import main


def test_audit_counts_legacy_and_encrypted_receipts_without_exposing_material(tmp_path):
    raw_legacy = "LEGACY-PLAINTEXT-CODE-DO-NOT-PRINT"
    raw_encrypted = "ENCRYPTED-CODE-DO-NOT-PRINT"
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    vault = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"audit-v1": b"A" * 32}, текущий_ключ_id="audit-v1",
        проверить_доступ=lambda *_args: True,
    )
    purchase = ОтветЗакупки(
        "LF-AUDIT-0001", СостояниеЗакупки.ВЫДАН, 42, 1, 200, raw_encrypted,
    )
    vault.импортировать_поставку(
        "LittleFox", purchase, товар_поставщика_id=42,
        локальный_товар_id="encrypted-product",
        декодер=ДекодерПоставкиLittleFox(товар_поставщика_id=42),
    )
    # Снимок исторической базы содержит обе разновидности поставок.
    store._импортировать_legacy_поставку(
        "LittleFox", "legacy-order", "legacy-product", (raw_legacy,),
    )
    original_bytes = path.read_bytes()

    report = аудировать_legacy_поставки(path)

    assert report.проверено is True
    assert report.всего_поставок == 2
    assert report.защищённых_поставок == 1
    assert report.незащищённых_поставок == 1
    assert report.единиц_в_незащищённых_поставках == 1
    assert "есть_незащищённые_поставки" in report.препятствия
    assert raw_legacy not in repr(report)
    assert raw_encrypted not in repr(report)
    assert path.read_bytes() == original_bytes


def test_audit_rejects_bad_snapshot_without_echoing_path(tmp_path):
    path = tmp_path / "private-database-path.sqlite3"
    path.write_text("not a database", encoding="utf-8")

    report = аудировать_legacy_поставки(path)

    assert report.проверено is False
    assert report.препятствия == ("sqlite_snapshot_недоступен_или_неподдерживаем",)
    assert str(path) not in json.dumps(report.__dict__, ensure_ascii=False)


def test_cli_outputs_aggregate_only_and_does_not_change_snapshot(tmp_path, monkeypatch, capsys):
    raw = "PLAINTEXT-LEGACY-CODE-DO-NOT-PRINT"
    path = tmp_path / "trading.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store._импортировать_legacy_поставку("LittleFox", "private-order-id", "product", (raw,))
    before = path.read_bytes()
    monkeypatch.setattr(sys, "argv", ["audit_legacy_supplier_imports", "--sqlite-snapshot", str(path)])

    assert main() == 0
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["проверено"] is True
    assert result["незащищённых_поставок"] == 1
    assert raw not in output
    assert "private-order-id" not in output
    assert str(path) not in output
    assert path.read_bytes() == before


def test_audit_marks_v7_receipts_unprotected_without_reading_identifiers(tmp_path):
    path = tmp_path / "v7.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store._импортировать_legacy_поставку(
        "LittleFox", "legacy-order", "legacy-product", ("legacy-code",),
    )
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")
        connection.execute("ALTER TABLE supplier_inventory_imports DROP COLUMN delivery_key_id")
        connection.execute("ALTER TABLE supplier_inventory_imports DROP COLUMN delivery_hmac")
        connection.execute("PRAGMA user_version = 7")

    report = аудировать_legacy_поставки(path)

    assert report.проверено is True
    assert report.всего_поставок == 1
    assert report.защищённых_поставок == 0
    assert report.незащищённых_поставок == 1
    assert report.единиц_в_незащищённых_поставках == 1
    assert "legacy-code" not in repr(report)


def test_audit_marks_missing_material_table_as_inconsistent(tmp_path):
    path = tmp_path / "inconsistent.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    vault = ЗашифрованноеХранилищеВыдачи(
        store, keyring={"audit-v1": b"A" * 32}, текущий_ключ_id="audit-v1",
        проверить_доступ=lambda *_args: True,
    )
    purchase = ОтветЗакупки(
        "LF-AUDIT-0002", СостояниеЗакупки.ВЫДАН, 42, 1, 200, "SECRET",
    )
    vault.импортировать_поставку(
        "LittleFox", purchase, товар_поставщика_id=42,
        локальный_товар_id="encrypted-product",
        декодер=ДекодерПоставкиLittleFox(товар_поставщика_id=42),
    )
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE supplier_delivery_materials")

    report = аудировать_legacy_поставки(path)

    assert report.проверено is True
    assert report.защищённых_поставок == 0
    assert report.незащищённых_поставок == 0
    assert report.неконсистентных_поставок == 1
