from contextlib import closing
import sqlite3

import pytest

import runtime_backup
from services import listing_backup
from services.listing_rules import ListingRuleStore
from services.supplier_listing_drafts import SupplierListingDraftJournal, draft_revision


PHRASE = "test-only-passphrase-32-characters-long"


def project_with_data(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "listing_snapshots.py").touch()
    rule = {"source_category": "Подписки", "platform": "FunPay", "category": "Подписки",
            "templates": {"ru": {"title": "{name}", "description": "{delivery}"},
                          "en": {"title": "{name}", "description": "{delivery}"}}}
    ListingRuleStore(project).change(rule, None)
    snapshot = {"product_id": "p", "product_revision": "a" * 64, "options": {}, "dry_run": True,
                "notice": "Тест", "rows": [{"product_id": "p", "ready": False, "binding": None}]}
    SupplierListingDraftJournal(project).save(snapshot, draft_revision(snapshot))
    return project


def test_listing_backup_restore_roundtrip_and_no_overwrite(tmp_path):
    project = project_with_data(tmp_path)
    archive = tmp_path / "backup.scb"
    result = listing_backup.create(project, archive, PHRASE)
    assert result["files"] == listing_backup.verify(archive, PHRASE)["files"] == 2
    destination = tmp_path / "restored"
    assert listing_backup.restore(archive, destination, PHRASE)["files"] == 2
    (destination / "listing_snapshots.py").touch()
    assert ListingRuleStore(destination).list() == ListingRuleStore(project).list()
    assert SupplierListingDraftJournal(destination).list("p") == SupplierListingDraftJournal(project).list("p")
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.restore(archive, destination, PHRASE)
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.create(project, archive, PHRASE)
    with pytest.raises(runtime_backup.RuntimeBackupError):
        listing_backup.verify(archive, "different-passphrase-32-characters-long")


def test_listing_backup_rejects_changed_or_corrupt_database(tmp_path, monkeypatch):
    project = project_with_data(tmp_path)
    original = runtime_backup._copy_sqlite_bytes
    changed = False

    def copy_and_change(path, deadline):
        nonlocal changed
        data = original(path, deadline)
        if not changed:
            changed = True
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE rules SET revision='changed'")
        return data

    monkeypatch.setattr(runtime_backup, "_copy_sqlite_bytes", copy_and_change)
    with pytest.raises(runtime_backup.RuntimeBackupError, match="изменились"):
        listing_backup.create(project, tmp_path / "backup.scb", PHRASE)
    assert not (tmp_path / "backup.scb").exists()


def test_listing_backup_rejects_foreign_members(tmp_path):
    archive = tmp_path / "foreign.scb"
    runtime_backup._publish_archive(archive, PHRASE, runtime_backup._archive_contents([("other.txt", b"test")]))
    with pytest.raises(runtime_backup.RuntimeBackupError, match="посторонние"):
        listing_backup.restore(archive, tmp_path / "restored", PHRASE)
    assert not (tmp_path / "restored").exists()


def test_listing_backup_includes_committed_wal_and_rejects_invalid_rule(tmp_path):
    project = project_with_data(tmp_path)
    path = project / "var" / "listing-rules.sqlite3"
    with closing(sqlite3.connect(path)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        writer.execute("UPDATE rules SET revision=revision")
        writer.commit()
        archive = tmp_path / "wal.scb"
        assert listing_backup.create(project, archive, PHRASE)["files"] == 2
        assert listing_backup.verify(archive, PHRASE)["files"] == 2
        writer.execute("UPDATE rules SET revision='invalid'")
        writer.commit()
        with pytest.raises(runtime_backup.RuntimeBackupError, match="содержимое"):
            listing_backup.create(project, tmp_path / "bad.scb", PHRASE)
        assert not (tmp_path / "bad.scb").exists()
