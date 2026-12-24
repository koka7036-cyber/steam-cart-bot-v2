"""Проверки чтения события оплаты без изменения очереди."""
from pathlib import Path
import sqlite3

import pytest

from services.digital_order_event_reader import (
    ОшибкаЧтенияСобытияОплаты, прочитать_событие_оплаты_playerok,
)
from services.playerok_event_adapter import нормализовать_playerok_событие
from services.sqlite_trading_store import SQLiteТорговоеХранилище


def event(kind="ITEM_PAID", status="paid", item="item-1", deal="deal-1"):
    return нормализовать_playerok_событие({
        "deal_id": deal, "event_type": kind, "status": status, "item_id": item,
    })


def test_read_only_payment_without_claim(tmp_path):
    path = tmp_path / "core.sqlite3"
    payment = event()
    with SQLiteТорговоеХранилище(path) as store:
        store.принять_событие(event("NEW_DEAL", "pending"))
        store.принять_событие(payment)
    before = path.read_bytes()
    result = прочитать_событие_оплаты_playerok(path, "deal-1")
    assert result == payment and result.claim_token == "" and result.попытка == 0
    assert path.read_bytes() == before
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT state FROM marketplace_events WHERE event_id=?",
                          (payment.идентификатор,)).fetchone() == ("pending",)


def test_missing_does_not_create_database(tmp_path):
    path = tmp_path / "missing.sqlite3"
    assert прочитать_событие_оплаты_playerok(path, "deal-1") is None
    assert not path.exists()


@pytest.mark.parametrize("later", [
    ("DEAL_ROLLED_BACK", "rolled_back"), ("ITEM_SENT", "sent"),
    ("DEAL_HAS_PROBLEM", "problem"), ("NEW_MESSAGE", "unknown"),
])
def test_later_unconfirmed_state_blocks_payment(tmp_path, later):
    path = tmp_path / "core.sqlite3"
    with SQLiteТорговоеХранилище(path) as store:
        store.принять_событие(event())
        store.принять_событие(event(*later))
    assert прочитать_событие_оплаты_playerok(path, "deal-1") is None


def test_conflicting_payments_and_invalid_identity(tmp_path):
    path = tmp_path / "core.sqlite3"
    with SQLiteТорговоеХранилище(path) as store:
        store.принять_событие(event(item="item-1"))
        store.принять_событие(event(item="item-2"))
    assert прочитать_событие_оплаты_playerok(path, "deal-1") is None
    with pytest.raises(ValueError):
        прочитать_событие_оплаты_playerok(path, "deal-1' OR 1=1 --")


def test_corrupt_database_and_unsupported_schema(tmp_path):
    path = tmp_path / "broken.sqlite3"
    path.write_bytes(b"not sqlite")
    with pytest.raises(ОшибкаЧтенияСобытияОплаты):
        прочитать_событие_оплаты_playerok(path, "deal-1")
    other = tmp_path / "other.sqlite3"
    with sqlite3.connect(other) as db:
        db.execute("CREATE TABLE arbitrary(value)")
    with pytest.raises(ОшибкаЧтенияСобытияОплаты):
        прочитать_событие_оплаты_playerok(other, "deal-1")


def test_tampered_idempotency_key_is_rejected(tmp_path):
    path = tmp_path / "core.sqlite3"
    with SQLiteТорговоеХранилище(path) as store:
        store.принять_событие(event())
    with sqlite3.connect(path) as db:
        db.execute("UPDATE marketplace_events SET idempotency_key='wrong'")
    assert прочитать_событие_оплаты_playerok(path, "deal-1") is None


def test_other_orders_and_sources_do_not_match(tmp_path):
    path = tmp_path / "core.sqlite3"
    with SQLiteТорговоеХранилище(path) as store:
        store.принять_событие(event(deal="other"))
    assert прочитать_событие_оплаты_playerok(path, "deal-1") is None


def test_symlink_is_rejected(tmp_path):
    path = tmp_path / "core.sqlite3"
    with SQLiteТорговоеХранилище(path):
        pass
    link = tmp_path / "link.sqlite3"
    try:
        link.symlink_to(path)
    except OSError:
        pytest.skip("Создание символических ссылок недоступно")
    with pytest.raises(ОшибкаЧтенияСобытияОплаты):
        прочитать_событие_оплаты_playerok(link, "deal-1")

def test_late_payment_after_refund_does_not_restore_evidence(tmp_path):
    path = tmp_path / "core.sqlite3"
    with SQLiteТорговоеХранилище(path) as store:
        store.принять_событие(event("DEAL_ROLLED_BACK", "rolled_back"))
        store.принять_событие(event())
    assert прочитать_событие_оплаты_playerok(path, "deal-1") is None
