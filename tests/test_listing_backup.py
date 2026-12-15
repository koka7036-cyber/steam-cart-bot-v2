from contextlib import closing
import sqlite3
from contextlib import nullcontext

import pytest

import runtime_backup
from services import listing_backup
from buyer_consultant import BuyerKnowledge
from services.buyer_faq_staging import BuyerFaqStaging
from services.listing_rules import ListingRuleStore
from services.supplier_listing_drafts import SupplierListingDraftJournal, draft_revision
from services.sqlite_trading_store import SQLiteТорговоеХранилище


PHRASE = "test-only-passphrase-32-characters-long"


def store_runtime(tmp_path):
    root = tmp_path / "runtime"
    root.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (root / name).write_text("{}", encoding="utf-8")
    SQLiteТорговоеХранилище(root / "trading_core.sqlite3")
    return root


def test_combined_store_backup_restores_project_stores(tmp_path):
    project = project_with_data(tmp_path)
    runtime = store_runtime(tmp_path)
    archive = tmp_path / "combined.scbkp"
    result = runtime_backup.create_coordinated_store_backup(
        runtime, archive, PHRASE, nullcontext, project_dir=project,
    )
    assert result["files"] == runtime_backup.verify_backup(archive, PHRASE)["files"] == 6
    restored = tmp_path / "restored"
    runtime_backup.restore_backup(archive, restored, PHRASE)
    (restored / "listing_snapshots.py").touch()
    assert ListingRuleStore(restored).list() == ListingRuleStore(project).list()
    assert SupplierListingDraftJournal(restored).list("p") == SupplierListingDraftJournal(project).list("p")
    assert (restored / "trading_core.sqlite3").is_file()
    assert b"test-only-passphrase" not in archive.read_bytes()


def test_combined_backup_rejects_project_change_during_runtime_capture(tmp_path, monkeypatch):
    project = project_with_data(tmp_path)
    runtime = store_runtime(tmp_path)
    original = runtime_backup._read_stable_file
    changed = False

    def read_and_change(path):
        nonlocal changed
        data = original(path)
        if not changed and path.parent == runtime:
            changed = True
            with closing(sqlite3.connect(project / "var" / "listing-rules.sqlite3")) as db, db:
                db.execute("UPDATE rules SET revision='changed-during-capture'")
        return data

    monkeypatch.setattr(runtime_backup, "_read_stable_file", read_and_change)
    archive = tmp_path / "combined.scbkp"
    with pytest.raises(runtime_backup.RuntimeBackupError, match="изменились"):
        runtime_backup.create_coordinated_store_backup(runtime, archive, PHRASE, nullcontext, project_dir=project)
    assert changed and not archive.exists()


def test_combined_restore_rejects_invalid_project_database(tmp_path):
    project = project_with_data(tmp_path)
    database = project / "var" / "listing-rules.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE rules SET revision='invalid'")
    archive = tmp_path / "invalid.scbkp"
    runtime_backup._publish_archive(archive, PHRASE, runtime_backup._archive_contents([
        ("var/listing-rules.sqlite3", database.read_bytes()),
    ]))
    with pytest.raises(runtime_backup.RuntimeBackupError, match="содержимое"):
        runtime_backup.restore_backup(archive, tmp_path / "restored", PHRASE)
    assert not (tmp_path / "restored").exists()


def test_scheduled_cli_reports_failed_post_creation_verification(tmp_path, monkeypatch):
    runtime = store_runtime(tmp_path)
    archive = tmp_path / "store.scbkp"
    monkeypatch.setattr(runtime_backup, "_prompt_passphrase", lambda confirm: PHRASE)

    def fail_verification(*args, **kwargs):
        assert kwargs["record_verification"] is True
        raise runtime_backup.RuntimeBackupError("проверка не прошла")

    monkeypatch.setattr(runtime_backup, "verify_backup", fail_verification)
    assert runtime_backup.main(["create-store", "--data-dir", str(runtime), "--output", str(archive),
                                "--offline-confirmed", "--verify-after-create"]) == 1
    assert archive.exists()  # Зашифрованный архив остаётся для диагностики без отметки успеха.
    from backup_verification import read_verification_time
    assert read_verification_time(archive, archive.stat()) is None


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


def test_store_backup_restores_faq_draft_and_original_revision(tmp_path):
    project = project_with_data(tmp_path)
    original = {"version": 1, "entries": [{"id": "delivery", "product_id": "p", "approved": True,
                "questions": {"ru": ["Как получить?"]}, "answers": {"ru": "Ответ"}}]}
    baseline = BuyerKnowledge(original, ["p"])
    store = BuyerFaqStaging(project)
    initial = store.operate({"action": "status"}, ["p"], baseline)
    saved = store.operate({"action": "delete", "id": "delivery", "revision": initial["revision"]}, ["p"], baseline)
    runtime = store_runtime(tmp_path)
    archive = tmp_path / "store-faq.scbkp"
    runtime_backup.create_coordinated_store_backup(runtime, archive, PHRASE, nullcontext, project_dir=project)
    restored = tmp_path / "restored-faq"
    runtime_backup.restore_backup(archive, restored, PHRASE)
    (restored / "listing_snapshots.py").touch()
    assert BuyerFaqStaging(restored).operate({"action": "status"}, ["p"], baseline) == saved
    assert saved["document"]["entries"] == []
    assert "Ответ".encode("utf-8") not in archive.read_bytes()


@pytest.mark.parametrize("table", ["draft", "base"])
def test_faq_backup_rejects_invalid_draft_content(tmp_path, table):
    project = project_with_data(tmp_path)
    store = BuyerFaqStaging(project)
    status = store.operate({"action": "status"}, ["p"])
    store.operate({"action": "upsert", "revision": status["revision"], "entry": {
        "id": "a", "product_id": "p", "approved": True,
        "questions": {"ru": ["Вопрос?"]}, "answers": {"ru": "Ответ"}}}, ["p"])
    path = project / "var" / "buyer-faq-staging.sqlite3"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"UPDATE {table} SET document='{{}}'")
    with pytest.raises(runtime_backup.RuntimeBackupError, match="содержимое"):
        listing_backup.create(project, tmp_path / "bad.scb", PHRASE)
    assert not (tmp_path / "bad.scb").exists()


def test_failed_initial_faq_edit_leaves_a_backup_compatible_store(tmp_path):
    project = project_with_data(tmp_path)
    store = BuyerFaqStaging(project)
    with pytest.raises(ValueError):
        store.operate({"action": "delete", "id": "missing", "revision": "stale"}, ["p"])
    archive = tmp_path / "empty-draft.scb"
    assert listing_backup.create(project, archive, PHRASE)["files"] == 3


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
