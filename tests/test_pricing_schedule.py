"""Расписание DRY RUN: транзакции, аренда и восстановление."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
import sqlite3
from urllib.parse import urlencode

import pytest

from platform_pricing_preview import build_platform_pricing_preview
from product_model import Product
from services.pricing_schedule import PricingScheduleConflict, PricingScheduleStore

QUERY = urlencode({"mode": "safe", "margin": "0.2", "supplier_fee": "0", "max_change": "100",
                   "funpay_fee": "0.1", "playerok_fee": "0.2", "limit": "1"})


@pytest.fixture
def project(tmp_path):
    (tmp_path / "listing_snapshots.py").touch()
    return tmp_path


def preview():
    item = Product("p1", "keys", "Ключ", "local", "src", Decimal("50"), Decimal("100"),
                   "RUB", 1, "key", "low")
    return build_platform_pricing_preview([item], "unused", mode="safe", margin="0.2",
        sale_fees={"FunPay": "0.1", "Playerok": "0.2"}, supplier_fee="0",
        max_change_percent="100", limit=1, history_records=[])


def add(store, due=1000):
    return store.save(None, QUERY, 60, due, True, None)


@pytest.mark.parametrize("memory", [False, True])
def test_read_does_not_create_and_roundtrip(project, memory):
    store = PricingScheduleStore(None if memory else project)
    assert store.list() == store.history() == []
    assert store.summary(now=1000)["total"] == 0
    assert not (project / "var").exists()
    entry = add(store)
    assert entry["id"] == 1 and entry["enabled"] and len(entry["revision"]) == 32
    assert store.claim(now=999) is None
    claim = store.claim(now=1000, lease_seconds=5)
    assert store.summary(now=1001)["leased"] == 1
    assert store.claim(now=1001) is None
    result = store.complete(claim, preview(), now=1001)
    assert result["created"] and result["next_due"] == 1060
    assert not store.complete(claim, preview(), now=1002)["created"]
    assert store.history()[0]["slot"] == 1000
    assert store.get_run(1, 1000)["preview"] == preview()
    assert store.get_run(1, 999) is None
    assert store.summary(now=1060) == {"total": 1, "enabled": 1, "due": 1, "leased": 0,
        "deferred": 0, "completed": 1, "failures": 0}
    if memory:
        assert not (project / "var").exists()
    else:
        reopened = PricingScheduleStore(project)
        assert reopened.list() == store.list()
        assert reopened.get_run(1, 1000) == store.get_run(1, 1000)


def test_expiration_fencing_retry_and_skip(project):
    store = PricingScheduleStore(project)
    add(store)
    old = store.claim(now=1000, lease_seconds=5)
    new = PricingScheduleStore(project).claim(now=1005, lease_seconds=5)
    assert new["token"] != old["token"] and new["attempt"] == 2
    with pytest.raises(PricingScheduleConflict):
        store.complete(old, preview(), now=1006)
    assert not store.retry(old, now=1006)
    assert store.retry(new, now=1006, delay_seconds=10)
    assert store.summary(now=1007)["deferred"] == 1
    assert store.claim(now=1015) is None
    late = store.claim(now=1300)
    assert late["slot"] == 1000 and late["attempt"] == 3
    assert store.complete(late, preview(), now=1301)["next_due"] == 1360
    assert store.summary(now=1301)["failures"] == 1


def test_edit_invalidates_claim_and_uses_compare_and_swap(project):
    store = PricingScheduleStore(project)
    entry = add(store)
    claim = store.claim(now=1000)
    changed = store.save(entry["id"], QUERY, 120, 1100, False, entry["revision"])
    assert changed["revision"] != entry["revision"]
    with pytest.raises(PricingScheduleConflict):
        store.save(entry["id"], QUERY, 60, 1000, True, entry["revision"])
    with pytest.raises(PricingScheduleConflict):
        store.complete(claim, preview(), now=1001)
    assert not store.retry(claim, now=1001)
    assert store.claim(now=1200) is None


def test_concurrent_claim_and_completion(project):
    stores = [PricingScheduleStore(project) for _ in range(8)]
    add(stores[0])
    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda s: s.claim(now=1000), stores))
    claimed = [c for c in claims if c is not None]
    assert len(claimed) == 1
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda s: s.complete(claimed[0], preview(), now=1001), stores))
    assert sum(r["created"] for r in results) == 1
    assert len(stores[0].history()) == 1


def test_transaction_rolls_back_result_and_due_on_failure(project):
    store = PricingScheduleStore(project)
    add(store)
    claim = store.claim(now=1000)
    path = project / "var" / "pricing-schedule.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER fail_update BEFORE UPDATE OF next_due ON schedules "
                   "BEGIN SELECT RAISE(ABORT,'test failure'); END")
    with pytest.raises(sqlite3.IntegrityError):
        store.complete(claim, preview(), now=1001)
    assert store.history() == [] and store.list()[0]["next_due"] == 1000
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER fail_update")
    assert store.complete(claim, preview(), now=1002)["created"]


@pytest.mark.parametrize("query", [QUERY + "&mode=safe", QUERY + "&price=5",
    QUERY.replace("margin=0.2", "margin=1"), QUERY + "&product_id=token%3Dsecret",
    QUERY.replace("safe", "live"), ""])
def test_invalid_config_never_writes(project, query):
    store = PricingScheduleStore(project)
    with pytest.raises(ValueError):
        store.save(None, query, 60, 1000, True, None)
    assert not (project / "var").exists()


def test_invalid_result_and_corruption_are_rejected(project):
    store = PricingScheduleStore(project)
    entry = add(store)
    claim = store.claim(now=1000)
    malformed = deepcopy(preview())
    malformed["строки"][0]["комиссия_продажи"] = "0.9"
    with pytest.raises(ValueError):
        store.complete(claim, malformed, now=1001)
    assert store.history() == []
    store.complete(claim, preview(), now=1001)
    with pytest.raises(PricingScheduleConflict):
        store.save(entry["id"], QUERY, 60, 1000, True, store.list()[0]["revision"])
    path = project / "var" / "pricing-schedule.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE runs SET payload='{}'")
    with pytest.raises(ValueError):
        store.get_run(1, 1000)


@pytest.mark.parametrize("args", [(True, 1000, True), (59, 1000, True), (604801, 1000, True),
    (60, None, True), (60, -1, True), (60, 1000, 1)])
def test_invalid_schedule_never_writes(project, args):
    with pytest.raises(ValueError):
        PricingScheduleStore(project).save(None, QUERY, *args, None)
    assert not (project / "var").exists()


def test_unknown_schema_preserved(project):
    folder = project / "var"
    folder.mkdir()
    path = folder / "pricing-schedule.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE unrelated (id INTEGER)")
    with pytest.raises(ValueError):
        add(PricingScheduleStore(project))
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("unrelated",)]

def test_cannot_rewind_before_a_completed_slot(project):
    store = PricingScheduleStore(project)
    entry = add(store)
    claim = store.claim(now=1000)
    store.complete(claim, preview(), now=1001)
    current = store.list()[0]
    with pytest.raises(PricingScheduleConflict):
        store.save(entry["id"], QUERY, 60, 999, True, current["revision"])
    assert store.list()[0]["next_due"] == current["next_due"]
