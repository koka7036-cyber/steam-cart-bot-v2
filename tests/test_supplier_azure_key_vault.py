from __future__ import annotations

import base64
import hashlib
import json
from types import SimpleNamespace

import pytest

from services import supplier_azure_key_vault as azure_keyring
from services import supplier_delivery_vault as vault_module
from services import supplier_vault_runtime as runtime_vault
from services.sqlite_trading_store import SQLiteТорговоеХранилище


URL = "https://cards-vault.vault.azure.net/"
CLIENT_ID = "12345678-1234-5678-90ab-1234567890ab"
KEY_V1 = b"A" * 32
KEY_V2 = b"B" * 32


def _environment(url=URL):
    return {
        "STEAM_CART_SUPPLIER_AZURE_KEY_VAULT_URL": url,
        "STEAM_CART_SUPPLIER_AZURE_CLIENT_ID": CLIENT_ID,
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "key-v2",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": json.dumps(["key-v1", "key-v2"]),
    }


def _encoded(value):
    return base64.b64encode(value).decode("ascii")


def test_azure_secret_names_are_stable_safe_and_independent_of_secret_material():
    name = azure_keyring.azure_secret_name_for_key_id("key-v1")

    assert name == "scb-supplier-vault-" + hashlib.sha256(b"key-v1").hexdigest()
    assert len(name) <= 127
    assert all(char.isascii() and (char.isalnum() or char == "-") for char in name)
    with pytest.raises(vault_module.ОшибкаКонфигурацииКлючей):
        azure_keyring.azure_secret_name_for_key_id("key/id")


def test_azure_keyring_reads_every_declared_version_with_managed_identity_and_closes_clients():
    calls = {"credential": [], "client": [], "get": [], "closed": []}

    class FakeClient:
        def get_secret(self, name):
            calls["get"].append(name)
            values = {
                azure_keyring.azure_secret_name_for_key_id("key-v1"): _encoded(KEY_V1),
                azure_keyring.azure_secret_name_for_key_id("key-v2"): _encoded(KEY_V2),
            }
            return SimpleNamespace(value=values[name])

        def close(self):
            calls["closed"].append("client")

    def credential_factory(**kwargs):
        calls["credential"].append(kwargs)
        return SimpleNamespace(close=lambda: calls["closed"].append("credential"))

    def client_factory(**kwargs):
        calls["client"].append(kwargs)
        return FakeClient()

    result = azure_keyring.настройка_keyring_из_azure_key_vault(
        _environment(), credential_factory=credential_factory, client_factory=client_factory,
    )

    assert dict(result.ключи) == {"key-v1": KEY_V1, "key-v2": KEY_V2}
    assert result.текущий_ключ_id == "key-v2"
    assert calls["credential"] == [{"client_id": CLIENT_ID}]
    assert calls["client"][0]["vault_url"] == "https://cards-vault.vault.azure.net"
    assert calls["get"] == [
        azure_keyring.azure_secret_name_for_key_id("key-v1"),
        azure_keyring.azure_secret_name_for_key_id("key-v2"),
    ]
    assert set(calls["closed"]) == {"client", "credential"}


@pytest.mark.parametrize("url", (
    "http://cards-vault.vault.azure.net",
    "https://attacker.example",
    "https://user:pass@cards-vault.vault.azure.net",
    "https://cards-vault.vault.azure.net/other",
    "https://cards-vault.vault.azure.net:8443",
    "https://cards-vault.vault.azure.net/?",
    "https://cards-vault.vault.azure.net/#",
))
def test_invalid_azure_key_vault_url_is_rejected_before_credentials(url):
    calls = []

    with pytest.raises(vault_module.ОшибкаКонфигурацииКлючей):
        azure_keyring.настройка_keyring_из_azure_key_vault(
            _environment(url),
            credential_factory=lambda **_kwargs: calls.append("credential"),
            client_factory=lambda **_kwargs: calls.append("client"),
        )

    assert calls == []


def test_azure_keyring_missing_version_fails_closed_without_disclosing_error():
    calls = {"closed": []}

    class MissingClient:
        def get_secret(self, _name):
            raise RuntimeError("TOP_SECRET_SENTINEL")

        def close(self):
            calls["closed"].append("client")

    credential = SimpleNamespace(close=lambda: calls["closed"].append("credential"))

    with pytest.raises(vault_module.ОшибкаКонфигурацииКлючей) as error:
        azure_keyring.настройка_keyring_из_azure_key_vault(
            _environment(),
            credential_factory=lambda **_kwargs: credential,
            client_factory=lambda **_kwargs: MissingClient(),
        )

    assert "TOP_SECRET_SENTINEL" not in str(error.value)
    assert set(calls["closed"]) == {"client", "credential"}


def test_azure_keyring_rejects_invalid_key_material_without_disclosure():
    class InvalidClient:
        def get_secret(self, _name):
            return SimpleNamespace(value="PRIVATE_KEY_MATERIAL")

        def close(self):
            pass

    with pytest.raises(vault_module.ОшибкаКонфигурацииКлючей) as error:
        azure_keyring.настройка_keyring_из_azure_key_vault(
            _environment(),
            credential_factory=lambda **_kwargs: SimpleNamespace(close=lambda: None),
            client_factory=lambda **_kwargs: InvalidClient(),
        )

    assert "PRIVATE_KEY_MATERIAL" not in str(error.value)


def test_runtime_vault_uses_azure_key_source_only_when_selected(tmp_path, monkeypatch):
    ring = vault_module.ВнешнееКольцоКлючей({"test-v1": KEY_V1}, "test-v1")
    calls = []
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_azure_key_vault",
        lambda environment: calls.append(environment) or ring,
    )
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        lambda _environment: pytest.fail("Windows keyring не должен загружаться для Azure"),
    )
    store = SQLiteТорговоеХранилище(tmp_path / "vault.sqlite3")

    result = runtime_vault.создать_runtime_vault(
        store,
        проверить_доступ=lambda *_args: True,
        environment={
            "STEAM_CART_SUPPLIER_VAULT_ENABLED": "1",
            "STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE": "azure_key_vault",
        },
    )

    assert result is not None
    assert len(calls) == 1


def test_runtime_vault_rejects_unknown_key_source_before_reading_any_keyring(tmp_path, monkeypatch):
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        lambda _environment: pytest.fail("Неизвестный key source не должен читать Windows keyring"),
    )
    store = SQLiteТорговоеХранилище(tmp_path / "vault.sqlite3")

    with pytest.raises(vault_module.ОшибкаКонфигурацииКлючей):
        runtime_vault.создать_runtime_vault(
            store,
            проверить_доступ=lambda *_args: True,
            environment={
                "STEAM_CART_SUPPLIER_VAULT_ENABLED": "1",
                "STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE": "unknown",
            },
        )


def test_disabled_runtime_vault_never_loads_azure_keyring(tmp_path, monkeypatch):
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_azure_key_vault",
        lambda _environment: pytest.fail("Выключенный runtime не должен загружать Azure keyring"),
    )

    result = runtime_vault.создать_runtime_vault(
        SQLiteТорговоеХранилище(tmp_path / "vault.sqlite3"),
        проверить_доступ=lambda *_args: True,
        environment={
            "STEAM_CART_SUPPLIER_VAULT_ENABLED": "0",
            "STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE": "azure_key_vault",
        },
    )

    assert result is None


def test_optional_azure_sdk_exposes_managed_identity_and_named_secret_reads():
    import inspect

    identity = pytest.importorskip("azure.identity")
    secrets = pytest.importorskip("azure.keyvault.secrets")

    assert "client_id" in inspect.signature(identity.ManagedIdentityCredential).parameters
    assert "get_secret" in inspect.signature(secrets.SecretClient).parameters or hasattr(
        secrets.SecretClient, "get_secret",
    )
