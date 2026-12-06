"""Явное подключение keyring к runtime Supplier Vault без автозапуска."""

from __future__ import annotations

import os
from collections.abc import Mapping

from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.supplier_azure_key_vault import настройка_keyring_из_azure_key_vault
from services.supplier_systemd_credentials import настройка_keyring_из_systemd_credentials
from services.supplier_delivery_vault import (
    ЗашифрованноеХранилищеВыдачи,
    ОшибкаКонфигурацииКлючей,
    настройка_keyring_из_windows_credential_manager,
)


_ПЕРЕМЕННАЯ_ВКЛЮЧЕНИЯ = "STEAM_CART_SUPPLIER_VAULT_ENABLED"
_ПЕРЕМЕННАЯ_ИСТОЧНИКА = "STEAM_CART_SUPPLIER_VAULT_KEY_SOURCE"


def создать_runtime_vault(
    хранилище: SQLiteТорговоеХранилище,
    *,
    проверить_доступ,
    environment: Mapping[str, str] | None = None,
) -> ЗашифрованноеХранилищеВыдачи | None:
    """Создать vault только при точном opt-in `..._ENABLED=1`.

    По умолчанию не читает keyring и не создаёт/изменяет хранилище. Источник
    по умолчанию — Windows Credential Manager; Azure Key Vault включается
    отдельным селектором и использует Managed Identity; Linux VPS может явно
    выбрать systemd credentials. Отсутствие любой версии ключа приводит к
    безопасному отказу.
    """
    if environment is None:
        environment = os.environ
    if not isinstance(environment, Mapping):
        raise ОшибкаКонфигурацииКлючей("Окружение runtime keyring задано некорректно")

    enabled = environment.get(_ПЕРЕМЕННАЯ_ВКЛЮЧЕНИЯ)
    if enabled is None or enabled == "0":
        return None
    if enabled != "1":
        raise ОшибкаКонфигурацииКлючей(
            f"{_ПЕРЕМЕННАЯ_ВКЛЮЧЕНИЯ} должна иметь точное значение 0 или 1"
        )
    if not isinstance(хранилище, SQLiteТорговоеХранилище):
        raise ОшибкаКонфигурацииКлючей(
            "Для включённого Supplier Vault требуется уже созданное SQLite-ядро"
        )
    if not callable(проверить_доступ):
        raise ОшибкаКонфигурацииКлючей(
            "Для включённого Supplier Vault требуется явная политика доступа"
        )

    source = environment.get(_ПЕРЕМЕННАЯ_ИСТОЧНИКА, "windows_credential_manager")
    if source == "windows_credential_manager":
        keyring = настройка_keyring_из_windows_credential_manager(environment)
    elif source == "azure_key_vault":
        keyring = настройка_keyring_из_azure_key_vault(environment)
    elif source == "systemd_credentials":
        keyring = настройка_keyring_из_systemd_credentials(environment)
    else:
        raise ОшибкаКонфигурацииКлючей("Источник ключей Supplier Vault не поддерживается")
    return ЗашифрованноеХранилищеВыдачи(
        хранилище,
        keyring=keyring.ключи,
        текущий_ключ_id=keyring.текущий_ключ_id,
        проверить_доступ=проверить_доступ,
    )
