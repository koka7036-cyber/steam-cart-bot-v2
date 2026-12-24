"""Проверки точного чтения остатков без изменения склада."""
import os
import sqlite3

import pytest

from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада, ОстаткиТовараЯдра, прочитать_остаток_товара,
)
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def test_exact_stock_is_not_limited_to_first_hundred_and_never_exposes_units(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    for i in range(110):
        store.добавить_единицы(f"product-{i:03}", (f"private-{i}",))
    store.добавить_единицы("product-109", ("private-reserved", "private-used", "private-review"))
    with sqlite3.connect(path) as db:
        for unit, state in (("private-reserved", "reserved"), ("private-used", "consumed"),
                            ("private-review", "manual_review")):
            db.execute("UPDATE inventory_units SET state=? WHERE unit_id=?", (state, unit))
    before = path.read_bytes()
    result = прочитать_остаток_товара(path, "product-109")
    assert result == ОстаткиТовараЯдра("product-109", 1, 1, 1, 1)
    assert "private" not in repr(result)
    assert прочитать_остаток_товара(path, "missing") == ОстаткиТовараЯдра("missing", 0, 0, 0, 0)
    assert прочитать_остаток_товара(path, "product-109' OR 1=1 --") == ОстаткиТовараЯдра(
        "product-109' OR 1=1 --", 0, 0, 0, 0
    )
    assert path.read_bytes() == before


def test_missing_and_empty_database_are_different(tmp_path):
    path = tmp_path / "core.sqlite3"
    assert прочитать_остаток_товара(path, "item") is None
    assert not path.exists()
    store = SQLiteТорговоеХранилище(path)
    assert прочитать_остаток_товара(path, "item") == ОстаткиТовараЯдра("item", 0, 0, 0, 0)


@pytest.mark.parametrize("identity", [None, 42, "", "  ", "x\n", "x\x7f", "x\ud800", "x" * 257])
def test_invalid_identity_is_rejected_before_opening_database(tmp_path, identity):
    path = tmp_path / "missing.sqlite3"
    with pytest.raises(ValueError):
        прочитать_остаток_товара(path, identity)
    assert not path.exists()


@pytest.mark.parametrize("damage", ["version", "state", "foreign_key", "garbage"])
def test_damaged_database_fails_closed_without_changes(tmp_path, damage):
    path = tmp_path / "core.sqlite3"
    if damage == "garbage":
        path.write_bytes(b"not a database")
    else:
        store = SQLiteТорговоеХранилище(path)
        store.добавить_единицы("item", ("private",))
        with sqlite3.connect(path) as db:
            if damage == "version":
                db.execute("PRAGMA user_version=1")
            elif damage == "state":
                db.execute("PRAGMA ignore_check_constraints=ON")
                db.execute("UPDATE inventory_units SET state='unknown'")
            else:
                db.execute("UPDATE inventory_units SET reservation_id='missing'")
    before = path.read_bytes()
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_остаток_товара(path, "item")
    assert path.read_bytes() == before


def test_links_are_rejected(tmp_path):
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    link = tmp_path / "linked.sqlite3"
    try:
        os.link(path, link)
    except OSError:
        pytest.skip("Жёсткие ссылки недоступны")
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        прочитать_остаток_товара(link, "item")
