import pytest

import runtime_backup as backup


BACKUP_PHRASE = "synthetic-backup-passphrase-0123456789"
RECOVERY_PHRASE = "synthetic-recovery-passphrase-0123456789"


@pytest.fixture
def drill(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "sample.json").write_text('{"demo": true}', encoding="utf-8")
    archive = tmp_path / "store.scbkp"
    backup.create_backup(source, archive, BACKUP_PHRASE)
    restored = tmp_path / "restored"
    backup.restore_backup(archive, restored, BACKUP_PHRASE)
    bundle = tmp_path / "key.scbkey"
    bundle.write_bytes(backup.encrypt_backup_key_bundle(BACKUP_PHRASE, RECOVERY_PHRASE))
    return archive, restored, bundle


def test_recovery_key_verifies_restored_files_without_credentials(drill, monkeypatch, capsys):
    archive, restored, bundle = drill
    before = (restored / "sample.json").read_bytes()
    monkeypatch.setattr(backup, "getpass", lambda *_: RECOVERY_PHRASE)
    monkeypatch.setattr(backup, "_read_windows_backup_passphrase",
                        lambda: pytest.fail("Credentials must not be accessed"))
    assert backup.main(["verify-key", "--bundle", str(bundle), "--backup", str(archive),
                        "--restored-directory", str(restored)]) == 0
    output = capsys.readouterr().out
    assert BACKUP_PHRASE not in output and RECOVERY_PHRASE not in output
    assert (restored / "sample.json").read_bytes() == before
    (restored / "sample.json").write_text('{"demo": false}', encoding="utf-8")
    assert backup.main(["verify-key", "--bundle", str(bundle), "--backup", str(archive),
                        "--restored-directory", str(restored)]) == 1


def test_recovery_drill_rejects_missing_store_data(drill, monkeypatch):
    archive, restored, bundle = drill
    monkeypatch.setattr(backup, "getpass", lambda *_: RECOVERY_PHRASE)
    assert backup.main(["verify-key", "--bundle", str(bundle), "--backup", str(archive),
                        "--restored-directory", str(restored), "--require-store-data"]) == 1


@pytest.mark.parametrize("option", ["--restored-directory", "--require-store-data"])
def test_recovery_drill_requires_archive_before_prompt(tmp_path, monkeypatch, option):
    monkeypatch.setattr(backup, "getpass", lambda *_: pytest.fail("Unexpected prompt"))
    args = ["verify-key", "--bundle", str(tmp_path / "key")]
    args += [option, str(tmp_path)] if option == "--restored-directory" else [option]
    with pytest.raises(SystemExit) as exc:
        backup.main(args)
    assert exc.value.code == 2
