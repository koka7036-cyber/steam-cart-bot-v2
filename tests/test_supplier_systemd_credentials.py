"""Проверки read-only загрузчика systemd credentials для Supplier Vault."""

from __future__ import annotations

import base64
import json
import os
import sys

import pytest

from services.supplier_delivery_vault import ОшибкаКонфигурацииКлючей
from services import supplier_systemd_credentials as systemd_keyring


_KEY = bytes(range(32))


def _keyring_json():
    return json.dumps({
        "current_key_id": "vault-v1",
        "keys": {"vault-v1": base64.b64encode(_KEY).decode("ascii")},
    })


def _credentials_directory(tmp_path):
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    return credentials


def _linux_only():
    return pytest.mark.skipif(
        sys.platform != "linux", reason="systemd credentials доступны только на Linux",
    )


@_linux_only()
def test_systemd_loader_reads_fixed_credential_and_reuses_strict_keyring_parser(tmp_path):
    credentials = _credentials_directory(tmp_path)
    path = credentials / "steam-cart-supplier-vault-keyring"
    path.write_text(_keyring_json(), encoding="utf-8")
    environment = {"CREDENTIALS_DIRECTORY": str(credentials)}

    result = systemd_keyring.настройка_keyring_из_systemd_credentials(environment)

    assert dict(result.ключи) == {"vault-v1": _KEY}
    assert result.текущий_ключ_id == "vault-v1"
    assert environment == {"CREDENTIALS_DIRECTORY": str(credentials)}


def test_systemd_loader_rejects_non_linux_before_opening_credentials(tmp_path, monkeypatch):
    credentials = _credentials_directory(tmp_path)
    monkeypatch.setattr(systemd_keyring.sys, "platform", "win32")

    with pytest.raises(ОшибкаКонфигурацииКлючей, match="только на Linux"):
        systemd_keyring.настройка_keyring_из_systemd_credentials(
            {"CREDENTIALS_DIRECTORY": str(credentials)},
        )


@_linux_only()
@pytest.mark.parametrize("directory", ("relative/credentials", "/run/../tmp/credentials"))
def test_systemd_loader_rejects_non_absolute_or_non_normalized_directory(directory):
    with pytest.raises(ОшибкаКонфигурацииКлючей, match="абсолютным нормализованным"):
        systemd_keyring.настройка_keyring_из_systemd_credentials(
            {"CREDENTIALS_DIRECTORY": directory},
        )


@_linux_only()
def test_systemd_loader_fails_closed_for_missing_credential(tmp_path):
    credentials = _credentials_directory(tmp_path)

    with pytest.raises(ОшибкаКонфигурацииКлючей) as error:
        systemd_keyring.настройка_keyring_из_systemd_credentials(
            {"CREDENTIALS_DIRECTORY": str(credentials)},
        )

    assert str(credentials) not in str(error.value)


@_linux_only()
def test_systemd_loader_rejects_symlink_without_reading_its_target(tmp_path):
    credentials = _credentials_directory(tmp_path)
    target = tmp_path / "outside.json"
    target.write_text(_keyring_json(), encoding="utf-8")
    (credentials / "steam-cart-supplier-vault-keyring").symlink_to(target)

    with pytest.raises(ОшибкаКонфигурацииКлючей):
        systemd_keyring.настройка_keyring_из_systemd_credentials(
            {"CREDENTIALS_DIRECTORY": str(credentials)},
        )


@_linux_only()
def test_systemd_loader_rejects_symlink_credentials_directory(tmp_path):
    credentials = _credentials_directory(tmp_path)
    link = tmp_path / "credentials-link"
    link.symlink_to(credentials, target_is_directory=True)

    with pytest.raises(ОшибкаКонфигурацииКлючей):
        systemd_keyring.настройка_keyring_из_systemd_credentials(
            {"CREDENTIALS_DIRECTORY": str(link)},
        )


@_linux_only()
def test_systemd_loader_rejects_non_regular_file_without_blocking(tmp_path):
    credentials = _credentials_directory(tmp_path)
    os.mkfifo(credentials / "steam-cart-supplier-vault-keyring")

    with pytest.raises(ОшибкаКонфигурацииКлючей, match="обычным файлом"):
        systemd_keyring.настройка_keyring_из_systemd_credentials(
            {"CREDENTIALS_DIRECTORY": str(credentials)},
        )


@_linux_only()
def test_systemd_loader_rejects_oversized_credential_without_disclosing_content(tmp_path):
    credentials = _credentials_directory(tmp_path)
    path = credentials / "steam-cart-supplier-vault-keyring"
    path.write_text("SYNTHETIC_SECRET_SENTINEL" + "x" * 65_536, encoding="utf-8")

    with pytest.raises(ОшибкаКонфигурацииКлючей, match="допустимый размер") as error:
        systemd_keyring.настройка_keyring_из_systemd_credentials(
            {"CREDENTIALS_DIRECTORY": str(credentials)},
        )

    assert "SYNTHETIC_SECRET_SENTINEL" not in str(error.value)


@_linux_only()
def test_systemd_loader_hides_invalid_json_and_key_material_errors(tmp_path):
    credentials = _credentials_directory(tmp_path)
    (credentials / "steam-cart-supplier-vault-keyring").write_text(
        '{"invalid":"SYNTHETIC_SECRET_SENTINEL"}', encoding="utf-8",
    )

    with pytest.raises(ОшибкаКонфигурацииКлючей) as error:
        systemd_keyring.настройка_keyring_из_systemd_credentials(
            {"CREDENTIALS_DIRECTORY": str(credentials)},
        )

    assert "SYNTHETIC_SECRET_SENTINEL" not in str(error.value)
