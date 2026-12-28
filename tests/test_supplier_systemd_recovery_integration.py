"""Настоящий systemd-creds только в изолированном контейнере CI."""
import base64
import getpass
import json
import os
import subprocess
import sys

import pytest

from scripts import manage_supplier_vault_keyring_backup as cli
from services.supplier_delivery_vault import ВнешнееКольцоКлючей, настройка_keyring_из_окружения
from services.supplier_keyring_backup import расшифровать_keyring, зашифровать_keyring
from services.supplier_systemd_credentials import _ИМЯ_CREDENTIAL

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or os.environ.get("SCB_SYSTEMD_INTEGRATION") != "1",
    reason="Требуется отдельный контейнер Linux с подготовленным ключом systemd",
)


@pytest.mark.parametrize("scope", ["system", "user"])
def test_real_systemd_supplier_keyring_roundtrip(tmp_path, monkeypatch, scope):
    ring = ВнешнееКольцоКлючей({"v1": bytes(range(32)), "v2": b"x" * 32}, "v2")
    phrase = "synthetic integration passphrase"
    archive = tmp_path / "supplier.scvbackup"
    archive.write_bytes(зашифровать_keyring(ring, phrase))
    output = tmp_path / "supplier.cred"
    monkeypatch.setattr(getpass, "getpass", lambda _: phrase)
    args = ["--restore-systemd", str(archive), "--credential-output", str(output),
            "--systemd-scope", scope, "--systemd-key", "host"]
    assert cli.main(args) == 0
    encrypted = output.read_bytes()
    assert base64.b64encode(ring.ключи["v1"]) not in encrypted
    assert cli.main(args) == 2
    assert output.read_bytes() == encrypted

    command = ["systemd-creds", "--name=" + _ИМЯ_CREDENTIAL, "--newline=no"]
    if scope == "user":
        command.append("--user")
    command.extend(["decrypt", "-", "-"])
    decoded = subprocess.run(command, input=encrypted, capture_output=True, timeout=30, check=False)
    assert decoded.returncode == 0
    restored = настройка_keyring_из_окружения({
        "STEAM_CART_SUPPLIER_VAULT_KEYRING": decoded.stdout.decode("ascii"),
    })
    assert dict(restored.ключи) == dict(ring.ключи)
    assert restored.текущий_ключ_id == ring.текущий_ключ_id
    assert subprocess.run(command, input=b"invalid", capture_output=True, timeout=30, check=False).returncode != 0

    # Синтетический credential имитирует каталог, предоставленный службой.
    credentials = tmp_path / "credentials"
    credentials.mkdir(mode=0o700)
    (credentials / _ИМЯ_CREDENTIAL).write_text(json.dumps({
        "current_key_id": ring.текущий_ключ_id,
        "keys": {key: base64.b64encode(value).decode("ascii") for key, value in ring.ключи.items()},
    }), encoding="utf-8")
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(credentials))
    second_archive = tmp_path / "export.scvbackup"
    assert cli.main(["--backup", str(second_archive), "--backup-source", "systemd"]) == 0
    assert dict(расшифровать_keyring(second_archive.read_bytes(), phrase).ключи) == dict(ring.ключи)
