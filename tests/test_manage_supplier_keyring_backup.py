"""CLI резервной копии keyring без чтения настоящих credentials."""

import base64
import getpass
import json

import pytest

from services.supplier_delivery_vault import ВнешнееКольцоКлючей
from services.supplier_keyring_backup import зашифровать_keyring, расшифровать_keyring
from services import supplier_delivery_vault as модуль_keyring
from scripts import manage_supplier_vault_keyring_backup as cli


def _fake_keyring():
    return ВнешнееКольцоКлючей(
        {"vault-v1": bytes(range(32)), "vault-v2": bytes(range(32, 64))},
        "vault-v2",
    )


def test_backup_cli_writes_only_encrypted_bytes_and_confirms_hidden_phrase(
    tmp_path, monkeypatch, capsys
):
    ring = _fake_keyring()
    phrase = "correct horse battery staple 2048"
    received_prompts = []
    prompts = iter([phrase, phrase])
    monkeypatch.setattr(cli, "настройка_keyring_из_windows_credential_manager", lambda: ring)
    monkeypatch.setattr(
        getpass,
        "getpass",
        lambda prompt: (received_prompts.append(prompt), next(prompts))[1],
    )
    destination = tmp_path / "supplier-keyring.scvbackup"

    assert cli.main(["--backup", str(destination)]) == 0

    saved = destination.read_bytes()
    restored = расшифровать_keyring(saved, phrase)
    assert dict(restored.ключи) == dict(ring.ключи)
    assert len(received_prompts) == 2
    assert phrase.encode() not in saved
    assert base64.b64encode(bytes(range(32))) not in saved
    output = capsys.readouterr().out
    assert phrase not in output
    assert "2" in output


def test_backup_cli_refuses_existing_destination_before_reading_secrets(
    tmp_path, monkeypatch, capsys
):
    destination = tmp_path / "existing.scvbackup"
    destination.write_bytes(b"preserve existing contents")

    def forbidden(*_args, **_kwargs):
        pytest.fail("Existing destination must be rejected before secret input")

    monkeypatch.setattr(cli, "настройка_keyring_из_windows_credential_manager", forbidden)
    monkeypatch.setattr(getpass, "getpass", forbidden)

    assert cli.main(["--backup", str(destination)]) == 2
    assert destination.read_bytes() == b"preserve existing contents"
    assert "перезапись" in capsys.readouterr().err.lower()


def test_verify_cli_outputs_safe_archive_summary(tmp_path, monkeypatch, capsys):
    archive_path = tmp_path / "keyring.scvbackup"
    archive_path.write_bytes(зашифровать_keyring(_fake_keyring(), "secure phrase 123456"))
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: "secure phrase 123456")

    assert cli.main(["--verify", str(archive_path)]) == 0

    output = capsys.readouterr().out
    assert "2" in output
    assert "vault-v1" not in output
    assert "secure phrase" not in output
    assert base64.b64encode(bytes(range(32))).decode() not in output


def test_verify_cli_refuses_oversized_and_symlink_archive_before_prompt(
    tmp_path, monkeypatch, capsys
):
    oversized = tmp_path / "oversized.scvbackup"
    oversized.write_bytes(b"x" * (cli.МАКС_РАЗМЕР_АРХИВА + 1))

    def forbidden(*_args, **_kwargs):
        pytest.fail("Oversized archive must be rejected before passphrase prompt")

    monkeypatch.setattr(getpass, "getpass", forbidden)
    assert cli.main(["--verify", str(oversized)]) == 2
    assert "размер" in capsys.readouterr().err.lower()

    link = tmp_path / "linked.scvbackup"
    try:
        link.symlink_to(oversized)
    except (OSError, NotImplementedError):
        pytest.skip("Создание symlink недоступно на этой файловой системе")
    assert cli.main(["--verify", str(link)]) == 2
    assert "ссылк" in capsys.readouterr().err.lower()


def test_backup_cli_fails_closed_when_hidden_input_is_unavailable(tmp_path, monkeypatch):
    destination = tmp_path / "no-backup.scvbackup"
    monkeypatch.setattr(cli, "настройка_keyring_из_windows_credential_manager", _fake_keyring)

    def no_hidden_input(_prompt):
        raise getpass.GetPassWarning("terminal cannot disable echo")

    monkeypatch.setattr(getpass, "getpass", no_hidden_input)

    assert cli.main(["--backup", str(destination)]) == 2
    assert not destination.exists()


def test_restore_cli_restores_all_fake_keys_as_loadable_ring(tmp_path, monkeypatch, capsys):
    ring = _fake_keyring()
    archive_path = tmp_path / "keyring.scvbackup"
    phrase = "secure phrase 123456"
    archive_path.write_bytes(зашифровать_keyring(ring, phrase))

    class Backend:
        def __init__(self):
            self.values = {}
            self.persist = None
            self.set_calls = []

        def get_credential(self, service, username):
            value = self.values.get((service, username))
            if value is not None:
                return type("Credential", (), {"username": username, "password": value})()
            if not username:
                for (known_service, known_user), known_value in self.values.items():
                    if known_service == service:
                        return type(
                            "Credential", (), {"username": known_user, "password": known_value}
                        )()
            return None

        def set_password(self, service, username, password):
            self.set_calls.append(username)
            self.values[(service, username)] = password

    backend = Backend()
    monkeypatch.setattr(cli, "_создать_windows_credential_backend", lambda: backend, raising=False)
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: phrase)

    assert cli.main(["--restore", str(archive_path)]) == 0

    assert len(backend.values) == 2
    assert len(backend.set_calls) == 2
    monkeypatch.setattr(
        модуль_keyring,
        "_создать_windows_credential_backend",
        lambda: backend,
        raising=False,
    )
    restored = модуль_keyring.настройка_keyring_из_windows_credential_manager(
        {
            модуль_keyring._ПЕРЕМЕННАЯ_ТЕКУЩЕГО_КЛЮЧА: ring.текущий_ключ_id,
            модуль_keyring._ПЕРЕМЕННАЯ_СПИСКА_КЛЮЧЕЙ: json.dumps(list(ring.ключи)),
        }
    )
    assert dict(restored.ключи) == dict(ring.ключи)
    assert restored.текущий_ключ_id == ring.текущий_ключ_id
    output = capsys.readouterr().out
    assert "2" in output
    assert phrase not in output
    assert base64.b64encode(bytes(range(32))).decode() not in output


def test_restore_cli_refuses_conflicting_credentials_without_writes(tmp_path, monkeypatch, capsys):
    ring = _fake_keyring()
    archive_path = tmp_path / "keyring.scvbackup"
    phrase = "secure phrase 123456"
    archive_path.write_bytes(зашифровать_keyring(ring, phrase))

    class Backend:
        persist = None

        def __init__(self):
            key_id = "vault-v1"
            service = модуль_keyring.windows_credential_service_for_key(key_id)
            self.values = {(service, key_id): base64.b64encode(b"C" * 32).decode("ascii")}
            self.set_calls = []

        def get_credential(self, service, username):
            value = self.values.get((service, username))
            if value is not None:
                return type("Credential", (), {"username": username, "password": value})()
            if not username:
                for (known_service, known_user), known_value in self.values.items():
                    if known_service == service:
                        return type(
                            "Credential", (), {"username": known_user, "password": known_value}
                        )()
            return None

        def set_password(self, *args):
            self.set_calls.append(args)

    backend = Backend()
    monkeypatch.setattr(cli, "_создать_windows_credential_backend", lambda: backend, raising=False)
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: phrase)

    assert cli.main(["--restore", str(archive_path)]) == 2

    assert not backend.set_calls
    assert len(backend.values) == 1
    assert "конфликт" in capsys.readouterr().err.lower()
