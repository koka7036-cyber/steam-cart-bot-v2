"""Проверки CLI восстановления без системных credentials."""
import getpass
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import manage_supplier_vault_keyring_backup as cli
from services.supplier_delivery_vault import ВнешнееКольцоКлючей
from services.supplier_keyring_backup import расшифровать_keyring, зашифровать_keyring
from services.supplier_systemd_recovery import ОшибкаSystemdRecovery


def _ring():
    return ВнешнееКольцоКлючей({"v1": b"x" * 32}, "v1")


def _prepare(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "_systemd_available", lambda: True)
    monkeypatch.setattr(cli, "__file__", str(tmp_path / "project" / "scripts" / "cli.py"))
    monkeypatch.setattr(cli.os, "geteuid", lambda: tmp_path.stat().st_uid, raising=False)
    original_stat = Path.stat

    def private_stat(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        if path == tmp_path:
            return SimpleNamespace(st_mode=(info.st_mode & ~0o077) | 0o700,
                                   st_uid=info.st_uid, st_file_attributes=0)
        return info

    monkeypatch.setattr(Path, "stat", private_stat)
    monkeypatch.setattr(getpass, "getpass", lambda _: "secure phrase 123456")


def _restore_args(archive, output):
    return ["--restore-systemd", str(archive), "--credential-output", str(output),
            "--systemd-scope", "system", "--systemd-key", "host"]


def test_systemd_backup_uses_only_requested_source(tmp_path, monkeypatch):
    _prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "настройка_keyring_из_systemd_credentials", _ring)
    monkeypatch.setattr(cli, "настройка_keyring_из_windows_credential_manager",
                        lambda: pytest.fail("Недопустимый запасной источник"))
    archive = tmp_path / "backup"
    assert cli.main(["--backup", str(archive), "--backup-source", "systemd"]) == 0
    assert dict(расшифровать_keyring(archive.read_bytes(), "secure phrase 123456").ключи) == dict(_ring().ключи)


def test_systemd_restore_creates_new_verified_credential(tmp_path, monkeypatch):
    _prepare(monkeypatch, tmp_path)
    archive = tmp_path / "backup"
    original = зашифровать_keyring(_ring(), "secure phrase 123456")
    archive.write_bytes(original)
    output = tmp_path / "credential"

    def seal(ring, *, scope, key_policy):
        assert dict(ring.ключи) == dict(_ring().ключи)
        assert (scope, key_policy) == ("system", "host")
        return b"encrypted credential"

    monkeypatch.setattr(cli, "создать_зашифрованный_systemd_credential", seal)
    assert cli.main(_restore_args(archive, output)) == 0
    assert output.read_bytes() == b"encrypted credential"
    assert archive.read_bytes() == original
    assert cli.main(_restore_args(archive, output)) == 2
    assert output.read_bytes() == b"encrypted credential"


def test_failed_verification_never_writes_credential(tmp_path, monkeypatch):
    _prepare(monkeypatch, tmp_path)
    archive = tmp_path / "backup"
    archive.write_bytes(зашифровать_keyring(_ring(), "secure phrase 123456"))
    output = tmp_path / "credential"

    def fail(*args, **kwargs):
        raise ОшибкаSystemdRecovery("Проверка не прошла.")

    monkeypatch.setattr(cli, "создать_зашифрованный_systemd_credential", fail)
    assert cli.main(_restore_args(archive, output)) == 2
    assert not output.exists()


def test_restore_rejects_project_and_unsupported_platform_before_prompt(tmp_path, monkeypatch):
    _prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(getpass, "getpass", lambda _: pytest.fail("Не запрашивать пароль"))
    assert cli.main(_restore_args(tmp_path / "missing", tmp_path / "project" / "credential")) == 2
    monkeypatch.setattr(cli, "_systemd_available", lambda: False)
    assert cli.main(_restore_args(tmp_path / "missing", tmp_path / "credential")) == 2
    assert cli.main(["--backup", str(tmp_path / "backup"), "--backup-source", "systemd"]) == 2


def test_wrong_passphrase_does_not_create_output(tmp_path, monkeypatch):
    _prepare(monkeypatch, tmp_path)
    archive = tmp_path / "backup"
    archive.write_bytes(зашифровать_keyring(_ring(), "secure phrase 123456"))
    monkeypatch.setattr(getpass, "getpass", lambda _: "wrong phrase 123456")
    monkeypatch.setattr(cli, "создать_зашифрованный_systemd_credential",
                        lambda *a, **k: pytest.fail("Не шифровать"))
    output = tmp_path / "credential"
    assert cli.main(_restore_args(archive, output)) == 2
    assert not output.exists()


@pytest.mark.parametrize("arguments", [
    ["--verify", "archive", "--backup-source", "systemd"],
    ["--restore-systemd", "archive"],
    ["--backup", "archive", "--systemd-scope", "system"],
    ["--restore-systemd", "archive", "--credential-output", "output",
     "--systemd-scope", "system", "--systemd-key", "null"],
])
def test_invalid_options_are_rejected(arguments):
    with pytest.raises(SystemExit) as exc:
        cli.main(arguments)
    assert exc.value.code == 2


def test_output_requires_absolute_private_directory(tmp_path, monkeypatch):
    _prepare(monkeypatch, tmp_path)
    with pytest.raises(ОшибкаSystemdRecovery):
        cli._validate_systemd_output(Path("relative"))
    monkeypatch.setattr(cli.os, "geteuid", lambda: tmp_path.stat().st_uid + 1)
    with pytest.raises(ОшибкаSystemdRecovery):
        cli._validate_systemd_output(tmp_path / "credential")
