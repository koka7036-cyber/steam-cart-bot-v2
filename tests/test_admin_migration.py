import hashlib
import json
import shutil
from pathlib import Path

import pytest

import admin_migration
from admin_migration import AdminMigrationError, migrate_admin
from asset_release_transactions import AssetReleaseTransactionError


def _write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _runtime(data_dir: Path, *, admin_id=42):
    data_dir.mkdir(parents=True, exist_ok=True)
    _write_json(data_dir / "funpay_orders.json", {"orders": {}, "refunds": {}})
    (data_dir / ".funpay_orders.json.initialized").write_bytes(
        b"funpay-order-ledger-v1\n"
    )
    _write_json(
        data_dir / "vouchers.json",
        {"admin_id": admin_id, "vouchers": {"unused": {"status": "active"}}},
    )
    (data_dir / ".vouchers.json.initialized").write_bytes(
        b"voucher-reservations-v1\n"
    )
    _write_json(
        data_dir / "inventory_cache.json",
        {"games": {}, "total_cards": 0},
    )


def test_migrates_matching_legacy_database_after_backup(tmp_path):
    runtime = tmp_path / "runtime"
    backup_root = tmp_path / "backups"
    _runtime(runtime)

    result = migrate_admin(
        runtime, backup_root, "42", timestamp=1_700_000_000
    )

    assert result["status"] == "migrated"
    assert result["changed"] is True
    backup_dir = Path(result["backup_directory"])
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["purpose"] == "telegram-admin-migration"
    original = json.loads((backup_dir / "vouchers.json").read_text(encoding="utf-8"))
    assert "admin_id_migration_version" not in original
    updated = json.loads((runtime / "vouchers.json").read_text(encoding="utf-8"))
    assert updated["admin_id"] == 42
    assert updated["admin_id_migration_version"] == 1
    assert updated["admin_id_migrated_at"] == 1_700_000_000
    assert json.loads(
        (runtime / "asset_release_transactions.json").read_text(encoding="utf-8")
    )["last_completed"]["transaction_id"]


@pytest.mark.parametrize("configured", [None, "", "0", "-1", "owner", " 42 "])
def test_rejects_missing_or_invalid_configured_admin_id(tmp_path, configured):
    runtime = tmp_path / "runtime"
    _runtime(runtime)

    with pytest.raises(AdminMigrationError, match="TG_ADMIN_ID"):
        migrate_admin(runtime, tmp_path / "backups", configured)

    assert "admin_id_migration_version" not in json.loads(
        (runtime / "vouchers.json").read_text(encoding="utf-8")
    )


def test_rejects_missing_or_invalid_saved_admin_id(tmp_path):
    for saved_id in (None, "42", 0, True):
        runtime = tmp_path / f"runtime-{saved_id}"
        _runtime(runtime, admin_id=saved_id)
        with pytest.raises(AdminMigrationError, match="admin_id"):
            migrate_admin(runtime, tmp_path / f"backups-{saved_id}", "42")


def test_mismatch_requires_manual_intervention_without_changing_database(tmp_path):
    runtime = tmp_path / "runtime"
    _runtime(runtime)
    before = (runtime / "vouchers.json").read_bytes()

    with pytest.raises(AdminMigrationError, match="не совпадает"):
        migrate_admin(runtime, tmp_path / "backups", "43")

    assert (runtime / "vouchers.json").read_bytes() == before
    assert not (tmp_path / "backups").exists()


def test_repeat_migration_is_idempotent_and_does_not_rewrite_data(tmp_path):
    runtime = tmp_path / "runtime"
    backup_root = tmp_path / "backups"
    _runtime(runtime)
    first = migrate_admin(runtime, backup_root, "42", timestamp=1_700_000_000)
    before = {
        path.name: path.read_bytes()
        for path in runtime.iterdir()
        if path.is_file() and path.name != ".steam-cart-bot.lock"
    }

    second = migrate_admin(runtime, backup_root, "42", timestamp=1_700_000_001)

    assert first["changed"] is True
    assert second == {
        "status": "already_migrated",
        "backup_directory": None,
        "changed": False,
    }
    assert {
        path.name: path.read_bytes()
        for path in runtime.iterdir()
        if path.is_file() and path.name != ".steam-cart-bot.lock"
    } == before
    assert len(list(backup_root.iterdir())) == 1


def test_corrupt_database_is_preserved_and_rejected(tmp_path):
    runtime = tmp_path / "runtime"
    _runtime(runtime)
    source = runtime / "vouchers.json"
    source.write_text("{broken", encoding="utf-8")

    with pytest.raises(AdminMigrationError, match="повреждена"):
        migrate_admin(runtime, tmp_path / "backups", "42")

    assert source.read_text(encoding="utf-8") == "{broken"
    assert not (tmp_path / "backups").exists()


def test_migration_requires_backup_destination_and_successful_backup(tmp_path):
    runtime = tmp_path / "runtime"
    _runtime(runtime)

    with pytest.raises(AdminMigrationError, match="резервная копия"):
        migrate_admin(runtime, None, "42")

    invalid_backup = tmp_path / "not-a-directory"
    invalid_backup.write_text("occupied", encoding="utf-8")
    with pytest.raises(OSError):
        migrate_admin(runtime, invalid_backup, "42")
    assert "admin_id_migration_version" not in json.loads(
        (runtime / "vouchers.json").read_text(encoding="utf-8")
    )

    with pytest.raises(AdminMigrationError, match="отдельно"):
        migrate_admin(runtime, runtime / "backups", "42")


def test_ambiguous_runtime_state_is_not_migrated(tmp_path):
    runtime = tmp_path / "runtime"
    _runtime(runtime)
    _write_json(
        runtime / "funpay_orders.json",
        {"orders": {"private-order-id": {"status": "future-state"}}, "refunds": {}},
    )
    before = (runtime / "vouchers.json").read_bytes()

    with pytest.raises(AdminMigrationError, match="неоднозначное"):
        migrate_admin(runtime, tmp_path / "backups", "42")

    assert (runtime / "vouchers.json").read_bytes() == before
    assert not (tmp_path / "backups").exists()


def test_wal_commit_error_keeps_original_and_completed_backup(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    backup_root = tmp_path / "backups"
    _runtime(runtime)
    before = (runtime / "vouchers.json").read_bytes()

    def fail_commit(*_args, **_kwargs):
        raise AssetReleaseTransactionError("injected WAL failure")

    monkeypatch.setattr(
        admin_migration.AssetReleaseTransactionJournal, "commit", fail_commit
    )
    with pytest.raises(AdminMigrationError, match="Backup сохранён"):
        migrate_admin(runtime, backup_root, "42", timestamp=1_700_000_000)

    assert (runtime / "vouchers.json").read_bytes() == before
    backup_dir = next(backup_root.iterdir())
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    assert any(item["name"] == "vouchers.json" and item["present"] for item in manifest["files"])


def test_missing_wal_is_diagnosed_as_legacy_and_migrated_on_copy(tmp_path):
    runtime = tmp_path / "runtime"
    _runtime(runtime)
    assert not (runtime / "asset_release_transactions.json").exists()

    result = migrate_admin(
        runtime, tmp_path / "backups", "42", timestamp=1_700_000_000
    )

    assert result["status"] == "migrated"
    wal = json.loads(
        (runtime / "asset_release_transactions.json").read_text(encoding="utf-8")
    )
    assert wal["pending"] is None
    assert wal["last_completed"]["transaction_id"]


def test_migration_backup_restores_an_isolated_copy_after_manifest_validation(
    tmp_path,
):
    runtime = tmp_path / "runtime"
    backup_root = tmp_path / "backups"
    restored = tmp_path / "restored-copy"
    _runtime(runtime)
    original_vouchers = (runtime / "vouchers.json").read_bytes()

    result = migrate_admin(
        runtime, backup_root, "42", timestamp=1_700_000_000
    )
    backup_dir = Path(result["backup_directory"])
    manifest = json.loads(
        (backup_dir / "manifest.json").read_text(encoding="utf-8")
    )
    restored.mkdir()
    for entry in manifest["files"]:
        if not entry["present"]:
            continue
        payload = (backup_dir / entry["name"]).read_bytes()
        assert len(payload) == entry["size_bytes"]
        assert hashlib.sha256(payload).hexdigest() == entry["sha256"]
        destination = restored / entry["name"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(backup_dir / entry["name"], destination)

    assert (restored / "vouchers.json").read_bytes() == original_vouchers
    assert "admin_id_migration_version" not in json.loads(
        (restored / "vouchers.json").read_text(encoding="utf-8")
    )
    assert json.loads(
        (restored / "funpay_orders.json").read_text(encoding="utf-8")
    ) == {"orders": {}, "refunds": {}}
    assert (runtime / "vouchers.json").read_bytes() != original_vouchers


def test_absent_tg_admin_id_fails_without_creating_backup_or_changing_copy(
    tmp_path,
):
    runtime = tmp_path / "runtime-copy"
    _runtime(runtime)
    original = {
        path.name: path.read_bytes()
        for path in runtime.iterdir()
        if path.is_file()
    }

    with pytest.raises(AdminMigrationError, match="TG_ADMIN_ID"):
        migrate_admin(runtime, tmp_path / "backups", None)

    assert not (tmp_path / "backups").exists()
    assert {
        path.name: path.read_bytes()
        for path in runtime.iterdir()
        if path.is_file()
    } == original


def test_ambiguous_wal_fails_without_changing_runtime_copy(tmp_path):
    runtime = tmp_path / "runtime"
    _runtime(runtime)
    (runtime / "asset_release_transactions.json").write_text(
        '{"version":3,"pending":{"corrupt":true}}', encoding="utf-8"
    )
    before = (runtime / "vouchers.json").read_bytes()

    with pytest.raises(AdminMigrationError, match="неоднозначное"):
        migrate_admin(runtime, tmp_path / "backups", "42")

    assert (runtime / "vouchers.json").read_bytes() == before
    assert not (tmp_path / "backups").exists()
