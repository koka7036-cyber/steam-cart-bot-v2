"""Чтение Supplier Vault keyring из systemd service credentials на Linux."""

from __future__ import annotations

import os
import re
import stat
import sys
from collections.abc import Mapping

from services.supplier_delivery_vault import (
    ОшибкаКонфигурацииКлючей,
    ВнешнееКольцоКлючей,
    настройка_keyring_из_окружения,
)


_ИМЯ_CREDENTIAL = "steam-cart-supplier-vault-keyring"
_МАКС_РАЗМЕР_CREDENTIAL = 65_536


def настройка_keyring_из_systemd_credentials(
    environment: Mapping[str, str] | None = None,
) -> ВнешнееКольцоКлючей:
    """Загрузить JSON keyring из фиксированного файла systemd credentials.

    Содержимое не записывается в `os.environ`, а передаётся существующему
    строгому parser-у напрямую в памяти. Файл открывается только на чтение.
    """
    contents = прочитать_systemd_credential(_ИМЯ_CREDENTIAL, environment)
    try:
        keyring_json = contents.decode("utf-8")
    except UnicodeDecodeError:
        raise ОшибкаКонфигурацииКлючей("Credential keyring должен содержать UTF-8 JSON") from None
    return настройка_keyring_из_окружения({"STEAM_CART_SUPPLIER_VAULT_KEYRING": keyring_json})


def прочитать_systemd_credential(
    имя: str, environment: Mapping[str, str] | None = None,
) -> bytes:
    """Прочитать именованный credential без перехода по ссылкам."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", имя):
        raise ОшибкаКонфигурацииКлючей("Некорректное имя systemd credential")
    if environment is None:
        environment = os.environ
    if not isinstance(environment, Mapping):
        raise ОшибкаКонфигурацииКлючей("Окружение systemd keyring задано некорректно")
    if sys.platform != "linux":
        raise ОшибкаКонфигурацииКлючей(
            "Источник systemd credentials доступен только на Linux"
        )

    directory = environment.get("CREDENTIALS_DIRECTORY")
    if (
        not isinstance(directory, str)
        or not directory
        or not os.path.isabs(directory)
        or os.path.normpath(directory) != directory
    ):
        raise ОшибкаКонфигурацииКлючей(
            "Каталог systemd credentials должен быть абсолютным нормализованным путём"
        )
    if (
        not hasattr(os, "O_DIRECTORY")
        or not hasattr(os, "O_NOFOLLOW")
        or os.open not in os.supports_dir_fd
    ):
        raise ОшибкаКонфигурацииКлючей(
            "ОС не поддерживает безопасное чтение systemd credentials"
        )

    directory_fd = None
    credential_fd = None
    try:
        directory_fd = os.open(
            directory,
            os.O_RDONLY
            | os.O_DIRECTORY
            | os.O_NOFOLLOW
            | getattr(os, "O_CLOEXEC", 0),
        )
        if not stat.S_ISDIR(os.fstat(directory_fd).st_mode):
            raise ОшибкаКонфигурацииКлючей(
                "Каталог systemd credentials должен быть директорией"
            )
        credential_fd = os.open(
            имя,
            os.O_RDONLY
            | os.O_NOFOLLOW
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NONBLOCK", 0),
            dir_fd=directory_fd,
        )
        metadata = os.fstat(credential_fd)
        if not stat.S_ISREG(metadata.st_mode):
            raise ОшибкаКонфигурацииКлючей(
                "Credential keyring должен быть обычным файлом"
            )
        if metadata.st_size > _МАКС_РАЗМЕР_CREDENTIAL:
            raise ОшибкаКонфигурацииКлючей(
                "Credential keyring превышает допустимый размер"
            )
        with os.fdopen(credential_fd, "rb") as stream:
            credential_fd = None
            contents = stream.read(_МАКС_РАЗМЕР_CREDENTIAL + 1)
        if len(contents) > _МАКС_РАЗМЕР_CREDENTIAL:
            raise ОшибкаКонфигурацииКлючей(
                "Credential keyring превышает допустимый размер"
            )
        return contents
    except ОшибкаКонфигурацииКлючей:
        raise
    except OSError:
        raise ОшибкаКонфигурацииКлючей(
            "Не удалось безопасно прочитать systemd credential keyring"
        ) from None
    finally:
        if credential_fd is not None:
            os.close(credential_fd)
        if directory_fd is not None:
            os.close(directory_fd)
