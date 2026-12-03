"""Тесты переносимого зашифрованного архива fake keyring поставщика."""

import base64
import json

import pytest

from services import supplier_delivery_vault as модуль_keyring
from services.supplier_delivery_vault import ВнешнееКольцоКлючей
from services import supplier_keyring_backup as модуль_backup


def _fake_keyring():
    return ВнешнееКольцоКлючей(
        {
            "vault-old": bytes(range(32)),
            "vault-current": bytes(range(32, 64)),
        },
        "vault-current",
    )


def test_archive_roundtrip_encrypts_all_versions_and_metadata():
    keyring = _fake_keyring()
    phrase = "correct horse battery staple 2048"

    archive = модуль_backup.зашифровать_keyring(keyring, phrase)
    restored = модуль_backup.расшифровать_keyring(archive, phrase)

    assert dict(restored.ключи) == dict(keyring.ключи)
    assert restored.текущий_ключ_id == keyring.текущий_ключ_id
    assert b"vault-old" not in archive
    assert b"vault-current" not in archive
    for raw_key in keyring.ключи.values():
        assert raw_key not in archive
        assert base64.b64encode(raw_key) not in archive


def test_archive_wrong_phrase_and_tampering_share_safe_error():
    archive = модуль_backup.зашифровать_keyring(_fake_keyring(), "secure phrase 123456")
    parsed = json.loads(archive)
    ciphertext = bytearray(base64.b64decode(parsed["ciphertext"], validate=True))
    ciphertext[-1] ^= 1
    parsed["ciphertext"] = base64.b64encode(ciphertext).decode("ascii")
    tampered = json.dumps(parsed, separators=(",", ":")).encode("utf-8")

    with pytest.raises(модуль_backup.ОшибкаАрхиваKeyring) as wrong:
        модуль_backup.расшифровать_keyring(archive, "different secure phrase")
    with pytest.raises(модуль_backup.ОшибкаАрхиваKeyring) as corrupt:
        модуль_backup.расшифровать_keyring(tampered, "secure phrase 123456")

    assert str(wrong.value) == str(corrupt.value)
    assert "secure phrase" not in str(wrong.value)
    assert "secure phrase" not in str(corrupt.value)


def test_archive_rejects_duplicate_header_fields_before_kdf(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("KDF нельзя запускать до строгой проверки заголовка")

    monkeypatch.setattr(модуль_backup, "_derive_key", forbidden, raising=False)

    with pytest.raises(модуль_backup.ОшибкаАрхиваKeyring):
        модуль_backup.расшифровать_keyring(b'{"format":1,"format":1}', "secure phrase 123456")


def test_archive_rejects_tampered_kdf_parameters_before_derivation(monkeypatch):
    archive = модуль_backup.зашифровать_keyring(_fake_keyring(), "secure phrase 123456")
    header = json.loads(archive)
    header["scrypt"]["n"] *= 2
    tampered = json.dumps(header, separators=(",", ":")).encode("utf-8")

    def forbidden(*_args, **_kwargs):
        pytest.fail("Неподдерживаемые параметры KDF не должны запускать derivation")

    monkeypatch.setattr(модуль_backup, "_derive_key", forbidden)

    with pytest.raises(модуль_backup.ОшибкаАрхиваKeyring):
        модуль_backup.расшифровать_keyring(tampered, "secure phrase 123456")


@pytest.mark.parametrize("phrase", ["too short", "x" * 1025])
def test_archive_rejects_out_of_range_passphrase(phrase):
    with pytest.raises(модуль_backup.ОшибкаАрхиваKeyring):
        модуль_backup.зашифровать_keyring(_fake_keyring(), phrase)


def test_archive_rejects_oversized_input_before_json_or_kdf(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("Oversized data reached parser/KDF")

    monkeypatch.setattr(модуль_backup, "_derive_key", forbidden, raising=False)
    archive = b"{" * (модуль_backup.МАКС_РАЗМЕР_АРХИВА + 1)

    with pytest.raises(модуль_backup.ОшибкаАрхиваKeyring):
        модуль_backup.расшифровать_keyring(archive, "secure phrase 123456")


class FakeWindowsCredentialBackend:
    def __init__(self):
        self.values = {}
        self.set_calls = []
        self.persist = None
        self.fail_key_once = None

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
        self.set_calls.append((service, username, password))
        if username == self.fail_key_once:
            self.fail_key_once = None
            raise OSError("fake write failure")
        self.values[(service, username)] = password


def _restore_keyring():
    return ВнешнееКольцоКлючей(
        {"vault-v1": bytes(range(32)), "vault-v2": bytes(range(32, 64))},
        "vault-v2",
    )


def test_restore_windows_keyring_skips_identical_entry_and_adds_missing():
    keyring = _restore_keyring()
    backend = FakeWindowsCredentialBackend()
    existing_key_id = "vault-v1"
    existing_service = модуль_keyring.windows_credential_service_for_key(existing_key_id)
    backend.values[(existing_service, existing_key_id)] = base64.b64encode(
        keyring.ключи[existing_key_id]
    ).decode("ascii")

    report = модуль_keyring.восстановить_windows_keyring(keyring, backend=backend)

    assert report.добавлено == 1
    assert report.уже_существовало == 1
    assert len(backend.set_calls) == 1
    assert backend.set_calls[0][1] == "vault-v2"
    assert backend.persist == "local machine"


def test_restore_windows_keyring_detects_all_conflicts_before_writing():
    keyring = _restore_keyring()
    backend = FakeWindowsCredentialBackend()
    first_id = "vault-v1"
    first_service = модуль_keyring.windows_credential_service_for_key(first_id)
    backend.values[(first_service, first_id)] = base64.b64encode(b"X" * 32).decode("ascii")

    with pytest.raises(модуль_keyring.ОшибкаКонфигурацииКлючей, match="конфликт"):
        модуль_keyring.восстановить_windows_keyring(keyring, backend=backend)

    assert not backend.set_calls
    assert len(backend.values) == 1


def test_restore_windows_keyring_can_retry_after_partial_backend_failure():
    keyring = _restore_keyring()
    backend = FakeWindowsCredentialBackend()
    backend.fail_key_once = "vault-v2"

    with pytest.raises(модуль_keyring.ОшибкаКонфигурацииКлючей, match="повтор"):
        модуль_keyring.восстановить_windows_keyring(keyring, backend=backend)

    assert len(backend.values) == 1
    report = модуль_keyring.восстановить_windows_keyring(keyring, backend=backend)

    assert report.добавлено == 1
    assert report.уже_существовало == 1
    assert len(backend.values) == 2
