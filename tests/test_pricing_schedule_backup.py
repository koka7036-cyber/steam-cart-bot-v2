"""Резервирование расписаний цен и защита от старых аренд."""
from contextlib import closing
from decimal import Decimal
import sqlite3

import pytest

import runtime_backup
from platform_pricing_preview import build_platform_pricing_preview
from product_model import Product
from services import listing_backup
from services.pricing_schedule import PricingScheduleConflict, PricingScheduleStore

PHRASE = "synthetic-pricing-schedule-backup-passphrase"
QUERY = "mode=safe&margin=0.2&supplier_fee=0&max_change=100&funpay_fee=0.1&playerok_fee=0.2&limit=1"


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


def setup_schedule(project):
    store = PricingScheduleStore(project)
    entry = store.save(None, QUERY, 60, 1000, True, None)
    claim = store.claim(now=1000)
    store.complete(claim, preview(), now=1001)
    return store, entry, claim


def test_backup_restore_preserves_results_and_fences_old_worker(project, tmp_path_factory):
    store, entry, finished = setup_schedule(project)
    archive = project / "pricing.scbkp"
    listing_backup.create(project, archive, PHRASE)
    assert listing_backup.verify(archive, PHRASE)["files"] == 1
    destination = tmp_path_factory.mktemp("restore") / "project"
    listing_backup.restore(archive, destination, PHRASE)
    (destination / "listing_snapshots.py").touch()
    restored = PricingScheduleStore(destination)
    assert restored.list() == store.list()
    assert restored.get_run(entry["id"], 1000) == store.get_run(entry["id"], 1000)
    # Повтор завершённой операции только читает сохранённый результат.
    assert not restored.complete(finished, preview(), now=1002)["created"]
    new_claim = restored.claim(now=1060)
    assert not restored.complete(finished, preview(), now=1061)["created"]
    assert restored.complete(new_claim, preview(), now=1061)["created"]


def test_backup_rejects_live_and_expired_lease_without_modifying_source(project):
    store = PricingScheduleStore(project)
    store.save(None, QUERY, 60, 1000, True, None)
    claim = store.claim(now=1000, lease_seconds=5)
    archive = project / "pricing.scbkp"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="аренда"):
        listing_backup.create(project, archive, PHRASE)
    assert not archive.exists()
    # Сохранённая аренда остаётся опасной и после истечения её срока.
    with pytest.raises(runtime_backup.RuntimeBackupError, match="аренда"):
        listing_backup.create(project, archive, PHRASE)
    assert store.retry(claim, now=1001, delay_seconds=10)
    listing_backup.create(project, archive, PHRASE)
    assert listing_backup.verify(archive, PHRASE)["files"] == 1
    destination = project / "restored"
    listing_backup.restore(archive, destination, PHRASE)
    (destination / "listing_snapshots.py").touch()
    restored = PricingScheduleStore(destination)
    with pytest.raises(PricingScheduleConflict):
        restored.complete(claim, preview(), now=1002)
    assert restored.complete(restored.claim(now=1011), preview(), now=1012)["created"]


@pytest.mark.parametrize("sql", [
    "UPDATE schedules SET config='mode=live'",
    "UPDATE schedules SET revision='invalid'",
    "UPDATE schedules SET interval_seconds=1",
    "UPDATE schedules SET enabled=2",
    "UPDATE schedules SET lease_token='00000000000000000000000000000000',lease_until=999",
    "UPDATE runs SET payload='{}'",
    "UPDATE runs SET result_revision='invalid'",
    "UPDATE runs SET schedule_id=999",
    "UPDATE runs SET completed_at=1",
    "CREATE TRIGGER foreign_trigger AFTER UPDATE ON schedules BEGIN SELECT 1; END",
])
def test_corrupt_database_rejected_for_export_and_restore(project, tmp_path_factory, sql):
    setup_schedule(project)
    path = project / "var" / "pricing-schedule.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql)
    data = path.read_bytes()
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup._validate("pricing-schedule.sqlite3", data)
    archive = project / "invalid.scbkp"
    runtime_backup._publish_archive(archive, PHRASE, runtime_backup._archive_contents([
        ("var/pricing-schedule.sqlite3", data),
    ]))
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.verify(archive, PHRASE)
    destination = tmp_path_factory.mktemp("bad-restore") / "project"
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.restore(archive, destination, PHRASE)
    assert not destination.exists()