"""Диагностика расписания и совместимость резервных копий."""
from contextlib import closing
import sqlite3

import pytest

from services import listing_backup
from services.pricing_schedule import PricingScheduleStore, _config
from services.pricing_schedule_runner import run_due

QUERY = "mode=safe&margin=0.2&supplier_fee=0&max_change=100&funpay_fee=0.1&playerok_fee=0.2&limit=1"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return tmp_path


def test_v1_read_backup_and_write_migration(project):
    path = project / "var" / "pricing-schedule.sqlite3"
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db, db:
        PricingScheduleStore._schema(db, create=True, target_version=1)
        db.execute("INSERT INTO schedules(config,interval_seconds,next_due,enabled,revision) VALUES(?,?,?,?,?)",
                   (_config(QUERY), 60, 100, 1, "a" * 32))
    original = path.read_bytes()
    store = PricingScheduleStore(project)
    assert store.list()[0]["last_error"] is None
    listing_backup._validate("pricing-schedule.sqlite3", original)
    assert path.read_bytes() == original
    claim = store.claim(now=100)
    assert store.retry(claim, now=101, reason="source_unavailable")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    entry = PricingScheduleStore(project).list()[0]
    assert (entry["last_error"], entry["error_at"], entry["retry_at"]) == ("source_unavailable", 101, 161)
    listing_backup._validate("pricing-schedule.sqlite3", path.read_bytes())


@pytest.mark.parametrize(("failure", "reason"), [
    (FileNotFoundError("secret"), "source_unavailable"),
    (RuntimeError("secret"), "calculation_failed"),
    (None, "invalid_result"),
    ("empty", "no_products"),
])
def test_failure_codes_are_bounded_and_reset_on_edit(project, failure, reason):
    store = PricingScheduleStore(project)
    entry = store.save(None, QUERY, 60, 100, True, None)
    def preview(_):
        if isinstance(failure, Exception):
            raise failure
        if failure == "empty":
            return {"лимит": 1, "режим": "safe", "обрезано": False, "база": "цена_каталога", "строки": []}
        return failure
    assert run_due(store, preview, now=100)["status"] == "retry"
    state = store.list()[0]
    assert (state["last_error"], state["error_at"]) == (reason, 100)
    assert "secret" not in repr(state)
    changed = store.save(entry["id"], QUERY, 60, 200, True, entry["revision"])
    assert changed["last_error"] is changed["error_at"] is None


def test_invalid_diagnostic_rejected_and_old_lease_cannot_write(project):
    store = PricingScheduleStore(project)
    store.save(None, QUERY, 60, 100, True, None)
    old = store.claim(now=100, lease_seconds=5)
    new = store.claim(now=105)
    with pytest.raises(ValueError):
        store.retry(new, now=106, reason="private")
    assert not store.retry(old, now=106, reason="invalid_result")
    assert store.retry(new, now=106, reason="invalid_result")
    path = project / "var" / "pricing-schedule.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE schedules SET last_error='private'")
    with pytest.raises(Exception, match="аренда"):
        listing_backup._validate("pricing-schedule.sqlite3", path.read_bytes())
