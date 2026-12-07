"""Проверки явного opt-in для загрузки runtime Supplier Vault."""

import pytest

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services import supplier_delivery_vault as модуль_хранилища
from services import supplier_vault_runtime as runtime_vault


def test_runtime_vault_is_disabled_by_default_without_reading_keyring(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        lambda environment: calls.append(environment),
    )
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_systemd_credentials",
        lambda environment: calls.append(environment),
        raising=False,
    )

    result = runtime_vault.создать_runtime_vault(
        SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3"),
        environment={},
        проверить_доступ=lambda actor, platform, order_id: False,
    )

    assert result is None
    assert calls == []


def test_runtime_vault_loads_windows_keyring_only_after_exact_opt_in(tmp_path, monkeypatch):
    ring = модуль_хранилища.ВнешнееКольцоКлючей(
        {"vault-v1": bytes(range(32))}, "vault-v1",
    )
    calls = []
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        lambda environment: calls.append(environment) or ring,
    )
    environment = {
        "STEAM_CART_SUPPLIER_VAULT_ENABLED": "1",
        "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "vault-v1",
        "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": '["vault-v1"]',
    }
    access_check = lambda actor, platform, order_id: False

    result = runtime_vault.создать_runtime_vault(
        SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3"),
        environment=environment,
        проверить_доступ=access_check,
    )

    assert isinstance(result, модуль_хранилища.ЗашифрованноеХранилищеВыдачи)
    assert result._текущий_ключ_id == "vault-v1"
    assert calls == [environment]


@pytest.mark.parametrize("value", ["true", "yes", "01", "2", " "])
def test_runtime_vault_rejects_ambiguous_opt_in_values_without_reading_keys(
    tmp_path, monkeypatch, value,
):
    calls = []
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        lambda environment: calls.append(environment),
    )

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей):
        runtime_vault.создать_runtime_vault(
            SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3"),
            environment={"STEAM_CART_SUPPLIER_VAULT_ENABLED": value},
            проверить_доступ=lambda actor, platform, order_id: False,
        )

    assert calls == []


def test_runtime_vault_disabled_by_zero_does_not_read_configured_key_ids(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        lambda environment: calls.append(environment),
    )

    result = runtime_vault.создать_runtime_vault(
        SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3"),
        environment={
            "STEAM_CART_SUPPLIER_VAULT_ENABLED": "0",
            "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID": "missing",
            "STEAM_CART_SUPPLIER_VAULT_KEY_IDS": "not-json",
        },
        проверить_доступ=lambda actor, platform, order_id: False,
    )

    assert result is None
    assert calls == []


def test_runtime_vault_requires_access_policy_before_reading_any_key(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        lambda environment: calls.append(environment),
    )

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей):
        runtime_vault.создать_runtime_vault(
            SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3"),
            environment={"STEAM_CART_SUPPLIER_VAULT_ENABLED": "1"},
            проверить_доступ=None,
        )

    assert calls == []


def test_runtime_vault_fails_closed_when_keyring_is_unavailable(tmp_path, monkeypatch):
    calls = []

    def keyring_unavailable(environment):
        calls.append(environment)
        raise модуль_хранилища.ОшибкаКонфигурацииКлючей(
            "Не удалось прочитать версию ключа из Windows Credential Manager"
        )

    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        keyring_unavailable,
    )

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей) as error:
        runtime_vault.создать_runtime_vault(
            SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3"),
            environment={"STEAM_CART_SUPPLIER_VAULT_ENABLED": "1"},
            проверить_доступ=lambda actor, platform, order_id: False,
        )

    assert len(calls) == 1
    assert "ключ" in str(error.value).lower()
    assert "FAKE-SECRET" not in str(error.value)


def test_runtime_vault_loads_systemd_credentials_only_after_explicit_opt_in(tmp_path, monkeypatch):
    ring = модуль_хранилища.ВнешнееКольцоКлючей({"vault-v1": bytes(range(32))}, "vault-v1")
    calls = []
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_systemd_credentials",
        lambda environment: calls.append(environment) or ring,
        raising=False,
    )

    vault = runtime_vault.создать_runtime_vault(
        SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3"),
        environment={
            "STEAM_CART_SUPPLIER_VAULT_ENABLED": "1",
            "STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE": "systemd_credentials",
            "CREDENTIALS_DIRECTORY": "/run/credentials/test.service",
        },
        проверить_доступ=lambda _actor, _platform, _order_id: False,
    )

    assert isinstance(vault, модуль_хранилища.ЗашифрованноеХранилищеВыдачи)
    assert vault._текущий_ключ_id == "vault-v1"
    assert dict(vault._ключи) == {"vault-v1": bytes(range(32))}
    assert len(calls) == 1
    assert calls[0]["CREDENTIALS_DIRECTORY"] == "/run/credentials/test.service"


def test_runtime_vault_does_not_fallback_after_systemd_keyring_failure(tmp_path, monkeypatch):
    calls = []

    def missing_systemd_keyring(environment):
        calls.append("systemd_credentials")
        raise модуль_хранилища.ОшибкаКонфигурацииКлючей("systemd keyring недоступен")

    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_systemd_credentials",
        missing_systemd_keyring,
        raising=False,
    )
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_windows_credential_manager",
        lambda _environment: calls.append("windows") or None,
    )
    monkeypatch.setattr(
        runtime_vault,
        "настройка_keyring_из_azure_key_vault",
        lambda _environment: calls.append("azure") or None,
    )

    with pytest.raises(модуль_хранилища.ОшибкаКонфигурацииКлючей):
        runtime_vault.создать_runtime_vault(
            SQLiteТорговоеХранилище(tmp_path / "trading.sqlite3"),
            environment={
                "STEAM_CART_SUPPLIER_VAULT_ENABLED": "1",
                "STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE": "systemd_credentials",
                "CREDENTIALS_DIRECTORY": "/run/credentials/test.service",
            },
            проверить_доступ=lambda _actor, _platform, _order_id: False,
        )

    assert calls == ["systemd_credentials"]
