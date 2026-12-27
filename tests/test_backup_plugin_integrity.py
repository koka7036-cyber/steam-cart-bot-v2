"""Проверки снимка расширений при восстановлении архива."""
from contextlib import closing
from hashlib import sha256
import sqlite3

import pytest

from plugin_manager import МенеджерМодулей
from plugin_registry import МанифестМодуля
import runtime_backup as backup


def make_store(path):
    manager = МенеджерМодулей(path, authorize=lambda *_: True, verify_source=lambda *_: True)
    for version, package in (("1.0.0", b"first fake package"), ("2.0.0", b"second fake package")):
        manifest = МанифестМодуля(
            название="catalog", версия=version, автор_источник="test",
            контрольная_сумма=sha256(package).hexdigest(),
            совместимая_версия_проекта=">=2.0", лицензия="MIT",
        )
        if version == "1.0.0":
            manager.установить(manifest, package, actor_id=1)
        else:
            manager.обновить(manifest, package, actor_id=1)
    manager.включить("catalog", actor_id=1)


def test_valid_plugin_history_is_verified_without_modifying_source(tmp_path):
    path = tmp_path / "plugin_manager.sqlite3"
    make_store(path)
    original = path.read_bytes()
    backup._validate_backup_member(path.name, original)
    assert path.read_bytes() == original
    archive = tmp_path / "store.scbkp"
    phrase = "synthetic-backup-passphrase-0123456789"
    backup._publish_archive(archive, phrase, backup._archive_contents([(path.name, original)]))
    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, phrase)
    assert backup.verify_restored_backup(archive, restored, phrase)["files"] == 1
    assert (restored / path.name).read_bytes() == original


@pytest.mark.parametrize("statement", [
    "UPDATE plugin_versions SET package=x'00' WHERE version='1.0.0'",
    "UPDATE plugin_versions SET manifest_json='{}' WHERE version='1.0.0'",
    "UPDATE plugin_current SET active_version='missing'",
    "PRAGMA user_version=999",
    "CREATE TRIGGER unexpected AFTER INSERT ON plugin_current BEGIN SELECT 1; END",
    "ALTER TABLE plugin_current ADD COLUMN unexpected TEXT",
])
def test_corrupt_plugin_snapshot_is_rejected_without_writing(tmp_path, statement):
    path = tmp_path / "plugin_manager.sqlite3"
    make_store(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(statement)
    original = path.read_bytes()
    with pytest.raises(backup.RuntimeBackupError, match="plugin store integrity"):
        backup._validate_backup_member(path.name, original)
    assert path.read_bytes() == original
    archive = tmp_path / "broken.scbkp"
    phrase = "synthetic-backup-passphrase-0123456789"
    backup._publish_archive(archive, phrase, backup._archive_contents([(path.name, original)]))
    destination = tmp_path / "restored"
    with pytest.raises(backup.RuntimeBackupError, match="plugin store integrity"):
        backup.restore_backup(archive, destination, phrase)
    assert not destination.exists()
