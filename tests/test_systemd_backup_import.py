"""Проверки безопасного импорта ключа для пользовательской службы systemd."""
import base64
import os
import subprocess
import sys

import pytest

import runtime_backup as backup


PASSWORD = "synthetic-backup-passphrase-0123456789"
RECOVERY = "independent-synthetic-recovery-0123456789"


def test_import_dispatches_only_after_bundle_authentication(tmp_path, monkeypatch, capsys):
    bundle = tmp_path / "key.scbkey"
    bundle.write_bytes(backup.encrypt_backup_key_bundle(PASSWORD, RECOVERY))
    output = tmp_path / "key.cred"
    calls = []
    monkeypatch.setattr(backup, "_write_systemd_user_backup_credential", lambda path, key: calls.append((path, key)))
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", lambda **kwargs: "incorrect-synthetic-passphrase-0123456789")
    args = ["import-key", "--bundle", str(bundle), "--systemd-user-output", str(output)]
    assert backup.main(args) != 0
    assert not calls and not output.exists()
    monkeypatch.setattr(backup, "_prompt_recovery_passphrase", lambda **kwargs: RECOVERY)
    assert backup.main(args) == 0
    assert calls == [(output, PASSWORD)]
    captured = capsys.readouterr()
    assert PASSWORD not in captured.out + captured.err
    assert RECOVERY not in captured.out + captured.err


@pytest.mark.skipif(sys.platform != "linux", reason="Нужны права и семантика файлов Linux")
def test_systemd_import_creates_only_verified_encrypted_file(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(backup.shutil, "which", lambda _: "/usr/bin/systemd-creds")

    def run(command, *, input, **kwargs):
        calls.append((command, input))
        assert PASSWORD not in " ".join(command)
        assert kwargs["stderr"] == subprocess.DEVNULL
        assert "--user" in command and "--name=steam-cart-runtime-backup" in command
        data = (b"encrypted:" + base64.b64encode(input) if command[1] == "encrypt"
                else base64.b64decode(input.removeprefix(b"encrypted:")))
        return subprocess.CompletedProcess(command, 0, stdout=data)

    monkeypatch.setattr(backup.subprocess, "run", run)
    output = tmp_path / "runtime-backup.cred"
    backup._write_systemd_user_backup_credential(output, PASSWORD)
    assert [call[0][1] for call in calls] == ["encrypt", "decrypt"]
    assert PASSWORD.encode() not in output.read_bytes()
    assert os.stat(output).st_mode & 0o077 == 0
    original = output.read_bytes()
    with pytest.raises(backup.RuntimeBackupError, match="already exists"):
        backup._write_systemd_user_backup_credential(output, PASSWORD)
    assert output.read_bytes() == original


@pytest.mark.skipif(sys.platform != "linux", reason="Нужны права и семантика файлов Linux")
@pytest.mark.parametrize("failure", ["command", "mismatch", "unsafe-directory"])
def test_systemd_import_never_publishes_on_failure(tmp_path, monkeypatch, failure):
    monkeypatch.setattr(backup.shutil, "which", lambda _: "/usr/bin/systemd-creds")
    if failure == "unsafe-directory":
        tmp_path.chmod(0o777)

    def run(command, **kwargs):
        if failure == "command":
            raise subprocess.TimeoutExpired(command, 30)
        return subprocess.CompletedProcess(command, 0, stdout=b"different")

    monkeypatch.setattr(backup.subprocess, "run", run)
    output = tmp_path / "runtime-backup.cred"
    with pytest.raises(backup.RuntimeBackupError):
        backup._write_systemd_user_backup_credential(output, PASSWORD)
    assert not output.exists()
    assert not list(tmp_path.iterdir())
