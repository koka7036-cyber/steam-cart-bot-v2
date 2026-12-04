"""Read-only источник keyring из Azure Key Vault через Managed Identity."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import hashlib
import re
import uuid
from urllib.parse import urlsplit

from services.supplier_delivery_vault import (
    ВнешнееКольцоКлючей,
    ОшибкаКонфигурацииКлючей,
    создать_внешнее_кольцо_ключей,
    прочитать_версии_keyring,
)

_ПЕРЕМЕННАЯ_URL = "STEAM_CART_SUPPLIER_AZURE_KEY_VAULT_URL"
_ПЕРЕМЕННАЯ_CLIENT_ID = "STEAM_CART_SUPPLIER_AZURE_CLIENT_ID"
_ИДЕНТИФИКАТОР_КЛЮЧА = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)
_ИМЯ_VAULT = re.compile(r"[a-z0-9][a-z0-9-]{1,22}[a-z0-9]\.vault\.azure\.net\Z", re.ASCII)
_ПРЕФИКС_СЕКРЕТА = "scb-supplier-vault-"


def azure_secret_name_for_key_id(key_id: str) -> str:
    """Вернуть неперсональное стабильное имя секрета для версии ключа."""
    if not isinstance(key_id, str) or not _ИДЕНТИФИКАТОР_КЛЮЧА.fullmatch(key_id):
        raise ОшибкаКонфигурацииКлючей("Идентификатор версии keyring задан некорректно")
    digest = hashlib.sha256(key_id.encode("ascii")).hexdigest()
    return f"{_ПРЕФИКС_СЕКРЕТА}{digest}"


def _проверить_url(value: object) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ОшибкаКонфигурацииКлючей("Не задан корректный URL Azure Key Vault")
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ОшибкаКонфигурацииКлючей("Не задан корректный URL Azure Key Vault") from None
    normalized_host = hostname.lower() if isinstance(hostname, str) else ""
    if (
        parsed.scheme.lower() != "https"
        or not _ИМЯ_VAULT.fullmatch(normalized_host)
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or "?" in value
        or "#" in value
    ):
        raise ОшибкаКонфигурацииКлючей(
            "URL должен указывать на Azure Key Vault в публичном облаке по HTTPS"
        )
    return f"https://{normalized_host}"


def _проверить_client_id(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value != value.strip() or not value:
        raise ОшибкаКонфигурацииКлючей("Client ID управляемой идентичности задан некорректно")
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        raise ОшибкаКонфигурацииКлючей("Client ID управляемой идентичности задан некорректно") from None
    if str(parsed) != value.lower():
        raise ОшибкаКонфигурацииКлючей("Client ID управляемой идентичности задан некорректно")
    return str(parsed)


def настройка_keyring_из_azure_key_vault(
    environment: Mapping[str, str] | None = None,
    *,
    credential_factory: Callable[..., object] | None = None,
    client_factory: Callable[..., object] | None = None,
) -> ВнешнееКольцоКлючей:
    """Загрузить все требуемые версии через Azure Managed Identity.

    Операция только читает конкретные имена секретов, не перечисляет vault и
    не записывает материал. Фабрики допускают изолированные контрактные тесты.
    """
    if environment is None:
        import os

        environment = os.environ
    if not isinstance(environment, Mapping):
        raise ОшибкаКонфигурацииКлючей("Окружение Azure keyring задано некорректно")
    current_key_id, key_ids = прочитать_версии_keyring(environment)
    vault_url = _проверить_url(environment.get(_ПЕРЕМЕННАЯ_URL))
    client_id = _проверить_client_id(environment.get(_ПЕРЕМЕННАЯ_CLIENT_ID))
    if (credential_factory is None) != (client_factory is None):
        raise ОшибкаКонфигурацииКлючей("Фабрики Azure credential и клиента должны задаваться вместе")
    if credential_factory is None:
        try:
            from azure.identity import ManagedIdentityCredential
            from azure.keyvault.secrets import SecretClient
        except ImportError:
            raise ОшибкаКонфигурацииКлючей(
                "Azure SDK не установлен; установите requirements-supplier-azure-lock.txt"
            ) from None
        credential_factory = ManagedIdentityCredential
        client_factory = SecretClient

    credential = None
    client = None
    encoded_keys: dict[str, str] = {}
    try:
        credential = credential_factory(client_id=client_id) if client_id else credential_factory()
        client = client_factory(vault_url=vault_url, credential=credential)
        for key_id in key_ids:
            secret = client.get_secret(azure_secret_name_for_key_id(key_id))
            value = getattr(secret, "value", None)
            if not isinstance(value, str):
                raise ValueError("secret value missing")
            encoded_keys[key_id] = value
    except Exception:
        raise ОшибкаКонфигурацииКлючей(
            "Не удалось прочитать полный keyring из Azure Key Vault; проверьте Managed Identity и записи ключей"
        ) from None
    finally:
        for resource in (client, credential):
            close = getattr(resource, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

    return создать_внешнее_кольцо_ключей(current_key_id, encoded_keys)
