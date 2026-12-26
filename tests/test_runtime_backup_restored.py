"""Независимая сверка восстановленного магазина на синтетических данных."""
from contextlib import nullcontext
import json
import os

import pytest

import runtime_backup as backup
from plugin_manager import МенеджерМодулей
from services.sqlite_trading_store import SQLiteТорговоеХранилище


PASSPHRASE = "synthetic-restore-check-01234567890123456789"


@pytest.fixture
def restored_store(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    for name in ("funpay_orders.json", "playerok_orders.json", "vouchers.json"):
        (source / name).write_text(json.dumps({"orders": {}} if name == "playerok_orders.json" else {"synthetic": True}), encoding="utf-8")
    SQLiteТорговоеХранилище(source / "trading_core.sqlite3")
    МенеджерМодулей(
        source / "plugin_manager.sqlite3",
        authorize=lambda *_args: False, verify_source=lambda *_args: False,
    )
    archive = tmp_path / "store.scbkp"
    backup.create_coordinated_store_backup(source, archive, PASSPHRASE, nullcontext)
    restored = tmp_path / "isolated"
    backup.restore_backup(archive, restored, PASSPHRASE, required_files=backup._STORE_DATA_FILES)
    return archive, restored


def test_restored_store_is_checked_without_writing(monkeypatch, restored_store, capsys):
    archive, restored = restored_store
    original = {p.name: p.read_bytes() for p in restored.iterdir()}
    monkeypatch.setattr(backup, "_prompt_passphrase", lambda confirm: PASSPHRASE)
    assert backup.main([
        "verify-restored", "--backup", str(archive), "--directory", str(restored), "--require-store-data",
    ]) == 0
    output = capsys.readouterr().out
    assert "Восстановленный каталог проверен" in output
    assert PASSPHRASE not in output and str(restored) not in output
    assert original == {p.name: p.read_bytes() for p in restored.iterdir()}


@pytest.mark.parametrize("filename", ["playerok_orders.json", "trading_core.sqlite3", "plugin_manager.sqlite3"])
def test_changed_restored_member_is_rejected(restored_store, filename):
    archive, restored = restored_store
    path = restored / filename
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(backup.RuntimeBackupError, match="restored files do not match backup"):
        backup.verify_restored_backup(archive, restored, PASSPHRASE)


@pytest.mark.parametrize("change", ["missing", "extra", "hardlink"])
def test_incomplete_or_unsafe_restored_directory_is_rejected(tmp_path, restored_store, change):
    archive, restored = restored_store
    path = restored / "playerok_orders.json"
    if change == "missing":
        path.unlink()
    elif change == "extra":
        (restored / "unexpected.json").write_text("{}", encoding="utf-8")
    else:
        try:
            os.link(path, tmp_path / "linked")
        except OSError:
            pytest.skip("Файловая система не поддерживает жёсткие ссылки")
    with pytest.raises(backup.RuntimeBackupError):
        backup.verify_restored_backup(archive, restored, PASSPHRASE)


def test_wrong_passphrase_and_missing_requirements_do_not_write(restored_store):
    archive, restored = restored_store
    before = {p.name: p.read_bytes() for p in restored.iterdir()}
    with pytest.raises(backup.RuntimeBackupError):
        backup.verify_restored_backup(archive, restored, "incorrect-passphrase-01234567890123456")
    with pytest.raises(backup.RuntimeBackupError, match="backup is missing required files"):
        backup.verify_restored_backup(archive, restored, PASSPHRASE, required_files=["absent.json"])
    assert before == {p.name: p.read_bytes() for p in restored.iterdir()}


def test_changes_during_verification_are_rejected(monkeypatch, restored_store):
    archive, restored = restored_store
    original = backup._read_stable_file
    changed = False

    def read_then_change(path):
        nonlocal changed
        data = original(path)
        if not changed:
            changed = True
            path.write_bytes(data + b" ")
        return data

    monkeypatch.setattr(backup, "_read_stable_file", read_then_change)
    with pytest.raises(backup.RuntimeBackupError, match="restored files do not match backup"):
        backup.verify_restored_backup(archive, restored, PASSPHRASE)

def test_nested_project_files_are_checked(tmp_path):
    source = tmp_path / "source"
    nested = source / "var"
    nested.mkdir(parents=True)
    (nested / "state.json").write_text('{"synthetic":true}', encoding="utf-8")
    archive = tmp_path / "nested.scbkp"
    backup.create_backup(source, archive, PASSPHRASE)
    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, PASSPHRASE)
    assert backup.verify_restored_backup(archive, restored, PASSPHRASE)["files"] == 1
    (restored / "var" / "state.json").write_text("{}", encoding="utf-8")
    with pytest.raises(backup.RuntimeBackupError, match="restored files do not match backup"):
        backup.verify_restored_backup(archive, restored, PASSPHRASE)


def test_restored_directory_does_not_follow_symlink(tmp_path, restored_store):
    archive, restored = restored_store
    link = tmp_path / "linked-directory"
    try:
        link.symlink_to(restored, target_is_directory=True)
    except OSError:
        pytest.skip("Файловая система не поддерживает символические ссылки")
    with pytest.raises(backup.RuntimeBackupError, match="restored directory is unavailable or unsafe"):
        backup.verify_restored_backup(archive, link, PASSPHRASE)
