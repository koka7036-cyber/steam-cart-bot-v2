"""Шифрованное хранение цифрового содержимого поставщика, отключённое от runtime."""
from __future__ import annotations

import base64
import binascii
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
import re
import sys
import uuid
from types import MappingProxyType
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes

from services.sqlite_trading_store import (
    SQLiteТорговоеХранилище, MANUAL_STOCK_SOURCE, КонфликтРезервирования,
)
from supplier_purchase import ОтветЗакупки, СостояниеЗакупки


_МАКС_ЕДИНИЦ = 10_000
_МАКС_МАТЕРИАЛА = 256 * 1024
_МАКС_ПАРТИИ = 2 * 1024 * 1024
_МАКС_КОНФИГУРАЦИИ_KEYRING = 65_536
_ПЕРЕМЕННАЯ_KEYRING = "STEAM_CART_SUPPLIER_VAULT_KEYRING"
_ПЕРЕМЕННАЯ_ТЕКУЩЕГО_КЛЮЧА = "STEAM_CART_SUPPLIER_VAULT_CURRENT_KEY_ID"
_ПЕРЕМЕННАЯ_СПИСКА_КЛЮЧЕЙ = "STEAM_CART_SUPPLIER_VAULT_KEY_IDS"
_ПРЕФИКС_WINDOWS_CREDENTIAL = "steam-cart-bot-supplier-vault-"
_МАКС_ВЕРСИЙ_KEYRING = 256
_ИДЕНТИФИКАТОР_ПРОЦЕССА = re.compile(r"[A-Za-z0-9._:-]{1,128}\Z", re.ASCII)


class ОшибкаХранилищаВыдачи(RuntimeError):
    """Безопасная ошибка без сырых данных поставщика или цифрового кода."""


class КонфликтМатериала(ОшибкаХранилищаВыдачи):
    """Материал уже присутствует или уникальность не подтверждена."""


@dataclass(frozen=True)
class ОтчётУникальностиМатериалов:
    """Только агрегаты полной проверки, без идентификаторов и содержимого."""

    поставок: int
    единиц: int
    повторов: int


class ОшибкаКонфигурацииКлючей(ValueError):
    """Безопасная ошибка внешней конфигурации ключей без исходного значения."""


@dataclass(frozen=True)
class ВнешнееКольцоКлючей:
    """Неизменяемый снимок уже созданных ключей из управляющего окружения."""

    ключи: Mapping[str, bytes] = field(repr=False)
    текущий_ключ_id: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "ключи", MappingProxyType(dict(self.ключи)))


def _создать_keyring(current_key_id: object, encoded_keys: object) -> ВнешнееКольцоКлючей:
    if (
        not isinstance(current_key_id, str)
        or not _ИДЕНТИФИКАТОР_ПРОЦЕССА.fullmatch(current_key_id)
        or not isinstance(encoded_keys, dict)
        or not encoded_keys
    ):
        raise ОшибкаКонфигурацииКлючей("Идентификаторы или количество ключей заданы некорректно")

    keys: dict[str, bytes] = {}
    for key_id, encoded_key in encoded_keys.items():
        if (
            not isinstance(key_id, str)
            or not _ИДЕНТИФИКАТОР_ПРОЦЕССА.fullmatch(key_id)
            or not isinstance(encoded_key, str)
        ):
            raise ОшибкаКонфигурацииКлючей("Идентификатор или формат ключа задан некорректно")
        try:
            decoded_key = base64.b64decode(encoded_key, validate=True)
        except (binascii.Error, ValueError):
            raise ОшибкаКонфигурацииКлючей("Ключ должен быть задан стандартным Base64") from None
        if (
            len(decoded_key) != 32
            or base64.b64encode(decoded_key).decode("ascii") != encoded_key
        ):
            raise ОшибкаКонфигурацииКлючей("Ключ должен быть каноническим Base64 ровно 32 байтов")
        keys[key_id] = decoded_key

    if current_key_id not in keys:
        raise ОшибкаКонфигурацииКлючей("Активная версия ключа отсутствует в keyring")
    return ВнешнееКольцоКлючей(keys, current_key_id)


def настройка_keyring_из_окружения(
    environment: Mapping[str, str] | None = None,
) -> ВнешнееКольцоКлючей:
    """Загрузить строгий keyring по явному вызову, не выводя значения секретов."""
    if environment is None:
        environment = os.environ
    if not isinstance(environment, Mapping):
        raise ОшибкаКонфигурацииКлючей("Окружение keyring задано некорректно")
    raw = environment.get(_ПЕРЕМЕННАЯ_KEYRING)
    if not isinstance(raw, str) or not raw:
        raise ОшибкаКонфигурацииКлючей(
            f"Не задана переменная {_ПЕРЕМЕННАЯ_KEYRING}"
        )
    if len(raw) > _МАКС_КОНФИГУРАЦИИ_KEYRING:
        raise ОшибкаКонфигурацииКлючей("Конфигурация keyring превышает допустимый размер")

    def object_without_duplicate_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Повторное поле JSON")
            result[key] = value
        return result

    try:
        config = json.loads(raw, object_pairs_hook=object_without_duplicate_fields)
    except (ValueError, TypeError, RecursionError):
        raise ОшибкаКонфигурацииКлючей("Конфигурация keyring содержит некорректный JSON") from None

    if not isinstance(config, dict) or set(config) != {"current_key_id", "keys"}:
        raise ОшибкаКонфигурацииКлючей("Структура конфигурации keyring задана некорректно")
    return _создать_keyring(config["current_key_id"], config["keys"])


def windows_credential_service_for_key(key_id: str) -> str:
    """Вернуть непредсказуемое имя записи Windows Credential Manager для версии ключа."""
    if not isinstance(key_id, str) or not _ИДЕНТИФИКАТОР_ПРОЦЕССА.fullmatch(key_id):
        raise ОшибкаКонфигурацииКлючей("Идентификатор версии ключа задан некорректно")
    digest = hashlib.sha256(key_id.encode("utf-8")).hexdigest()
    return f"{_ПРЕФИКС_WINDOWS_CREDENTIAL}{digest}"


def добавить_новый_windows_ключ(key_id: str, encoded_key: str) -> None:
    """Сохранить новую версию в Windows Credential Manager без перезаписи.

    Функция не создаёт ключ и не вызывается автоматически; вызывающий слой
    должен передать уже полученный Base64 ключ по защищённому каналу.
    """
    _создать_keyring(key_id, {key_id: encoded_key})
    service = windows_credential_service_for_key(key_id)
    backend = _создать_windows_credential_backend()
    try:
        existing_default = backend.get_credential(service, "")
        existing_version = backend.get_credential(service, key_id)
    except Exception:
        raise ОшибкаКонфигурацииКлючей(
            "Не удалось проверить существующую запись Windows Credential Manager"
        ) from None
    if existing_default is not None or existing_version is not None:
        raise ОшибкаКонфигурацииКлючей(
            "Запись для этой версии уже существует; перезапись запрещена"
        )

    try:
        backend.persist = "local machine"
        backend.set_password(service, key_id, encoded_key)
        stored = backend.get_credential(service, key_id)
    except Exception:
        raise ОшибкаКонфигурацииКлючей(
            "Не удалось сохранить версию ключа в Windows Credential Manager"
        ) from None
    if (
        stored is None
        or getattr(stored, "username", None) != key_id
        or getattr(stored, "password", None) != encoded_key
    ):
        raise ОшибкаКонфигурацииКлючей(
            "Windows Credential Manager не подтвердил сохранённую версию ключа"
        )


@dataclass(frozen=True)
class ОтчётВосстановленияWindowsKeyring:
    """Сводка восстановления без ключевых значений."""

    добавлено: int
    уже_существовало: int


def восстановить_windows_keyring(
    keyring: ВнешнееКольцоКлючей,
    *,
    backend=None,
) -> ОтчётВосстановленияWindowsKeyring:
    """Добавить отсутствующие версии, заранее проверив все существующие записи.

    Повтор после сбоя безопасен: совпадающие записи пропускаются, отличающиеся
    блокируют запись. Backend можно передать явно только для fake-тестов.
    """
    if not isinstance(keyring, ВнешнееКольцоКлючей):
        raise ОшибкаКонфигурацииКлючей("Архив содержит неподдерживаемый keyring")
    try:
        encoded_keys = {
            key_id: base64.b64encode(value).decode("ascii")
            for key_id, value in keyring.ключи.items()
        }
        keyring = _создать_keyring(keyring.текущий_ключ_id, encoded_keys)
    except (AttributeError, TypeError, ОшибкаКонфигурацииКлючей):
        raise ОшибкаКонфигурацииКлючей("Архив содержит некорректные версии ключей") from None
    if len(keyring.ключи) > _МАКС_ВЕРСИЙ_KEYRING:
        raise ОшибкаКонфигурацииКлючей("Архив содержит слишком много версий ключей")
    if backend is None:
        backend = _создать_windows_credential_backend()

    present: set[str] = set()
    missing: list[str] = []
    expected_encoded = {
        key_id: base64.b64encode(value).decode("ascii")
        for key_id, value in keyring.ключи.items()
    }
    for key_id, encoded_key in expected_encoded.items():
        service = windows_credential_service_for_key(key_id)
        try:
            existing_default = backend.get_credential(service, "")
            existing_version = backend.get_credential(service, key_id)
        except Exception:
            raise ОшибкаКонфигурацииКлючей(
                "Не удалось проверить существующие записи перед восстановлением"
            ) from None
        if existing_default is not None and getattr(existing_default, "username", None) != key_id:
            raise ОшибкаКонфигурацииКлючей(
                "Обнаружен конфликт версии keyring; восстановление отменено"
            )
        if existing_version is not None:
            if (
                getattr(existing_version, "username", None) != key_id
                or getattr(existing_version, "password", None) != encoded_key
            ):
                raise ОшибкаКонфигурацииКлючей(
                    "Обнаружен конфликт версии keyring; восстановление отменено"
                )
            present.add(key_id)
        elif existing_default is not None:
            raise ОшибкаКонфигурацииКлючей(
                "Обнаружен конфликт версии keyring; восстановление отменено"
            )
        else:
            missing.append(key_id)

    added = 0
    for key_id in missing:
        service = windows_credential_service_for_key(key_id)
        encoded_key = expected_encoded[key_id]
        try:
            # Повторно проверить конкретную запись перед операцией, поскольку
            # CredentialWrite заменяет запись с тем же target/username.
            existing_default = backend.get_credential(service, "")
            existing_version = backend.get_credential(service, key_id)
            if existing_default is not None or existing_version is not None:
                if (
                    existing_default is not None
                    and getattr(existing_default, "username", None) != key_id
                ) or (
                    existing_version is None
                    or getattr(existing_version, "username", None) != key_id
                    or getattr(existing_version, "password", None) != encoded_key
                ):
                    raise ОшибкаКонфигурацииКлючей(
                        "Обнаружен конфликт версии keyring; повтор восстановления безопасен"
                    )
                present.add(key_id)
                continue
            backend.persist = "local machine"
            backend.set_password(service, key_id, encoded_key)
            stored = backend.get_credential(service, key_id)
        except ОшибкаКонфигурацииКлючей:
            raise
        except Exception:
            raise ОшибкаКонфигурацииКлючей(
                "Восстановление могло сохранить часть отсутствующих версий; повтор безопасен"
            ) from None
        if (
            stored is None
            or getattr(stored, "username", None) != key_id
            or getattr(stored, "password", None) != encoded_key
        ):
            raise ОшибкаКонфигурацииКлючей(
                "Восстановление могло сохранить часть отсутствующих версий; повтор безопасен"
            )
        added += 1
    return ОтчётВосстановленияWindowsKeyring(
        добавлено=added,
        уже_существовало=len(present),
    )


def запросить_и_добавить_windows_ключ(key_id: str) -> None:
    """Спросить существующий Base64 ключ без эха и добавить новую версию."""
    import getpass
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            encoded_key = getpass.getpass(
                "Введите стандартный Base64 существующего ключа AES-256: "
            )
        except getpass.GetPassWarning:
            raise ОшибкаКонфигурацииКлючей(
                "Безопасный скрытый ввод ключа недоступен в этом терминале"
            ) from None
    _создать_keyring(key_id, {key_id: encoded_key})
    добавить_новый_windows_ключ(key_id, encoded_key)


def _создать_windows_credential_backend():
    if sys.platform != "win32":
        raise ОшибкаКонфигурацииКлючей("Системный keyring сейчас поддерживается только в Windows")
    try:
        from keyring.backends.Windows import WinVaultKeyring

        backend = WinVaultKeyring()
        if backend.priority <= 0:
            raise RuntimeError
    except Exception:
        raise ОшибкаКонфигурацииКлючей(
            "Не удалось безопасно подключить Windows Credential Manager"
        ) from None
    return backend


def прочитать_версии_keyring(
    environment: Mapping[str, str] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Проверить список требуемых версий без чтения секретного материала."""
    if environment is None:
        environment = os.environ
    if not isinstance(environment, Mapping):
        raise ОшибкаКонфигурацииКлючей("Окружение keyring задано некорректно")
    current_key_id = environment.get(_ПЕРЕМЕННАЯ_ТЕКУЩЕГО_КЛЮЧА)
    raw_key_ids = environment.get(_ПЕРЕМЕННАЯ_СПИСКА_КЛЮЧЕЙ)
    if not isinstance(raw_key_ids, str) or not raw_key_ids:
        raise ОшибкаКонфигурацииКлючей("Не задан список версий keyring")
    if len(raw_key_ids) > _МАКС_КОНФИГУРАЦИИ_KEYRING:
        raise ОшибкаКонфигурацииКлючей("Список версий keyring превышает допустимый размер")
    try:
        key_ids = json.loads(raw_key_ids)
    except (ValueError, TypeError, RecursionError):
        raise ОшибкаКонфигурацииКлючей("Список версий keyring задан некорректно") from None
    if (
        not isinstance(current_key_id, str)
        or not _ИДЕНТИФИКАТОР_ПРОЦЕССА.fullmatch(current_key_id)
        or not isinstance(key_ids, list)
        or not key_ids
        or len(key_ids) > _МАКС_ВЕРСИЙ_KEYRING
        or any(
            not isinstance(key_id, str)
            or not _ИДЕНТИФИКАТОР_ПРОЦЕССА.fullmatch(key_id)
            for key_id in key_ids
        )
        or len(set(key_ids)) != len(key_ids)
        or current_key_id not in key_ids
    ):
        raise ОшибкаКонфигурацииКлючей("Список или активная версия keyring заданы некорректно")
    return current_key_id, tuple(key_ids)


def создать_внешнее_кольцо_ключей(
    текущий_ключ_id: object,
    encoded_keys: object,
) -> ВнешнееКольцоКлючей:
    """Проверить канонические Base64-значения и создать неизменяемый keyring."""
    return _создать_keyring(текущий_ключ_id, encoded_keys)


def настройка_keyring_из_windows_credential_manager(
    environment: Mapping[str, str] | None = None,
) -> ВнешнееКольцоКлючей:
    """Прочитать версии ключей из Windows Credential Manager по явному вызову.

    Используется только явно заданный WinVault backend; автоматический выбор
    стороннего или файлового keyring backend не выполняется.
    """
    if environment is None:
        environment = os.environ
    current_key_id, key_ids = прочитать_версии_keyring(environment)
    backend = _создать_windows_credential_backend()
    encoded_keys: dict[str, str] = {}
    for key_id in key_ids:
        try:
            credential = backend.get_credential(
                windows_credential_service_for_key(key_id), key_id,
            )
        except Exception:
            raise ОшибкаКонфигурацииКлючей(
                "Не удалось прочитать версию ключа из Windows Credential Manager"
            ) from None
        if (
            credential is None
            or getattr(credential, "username", None) != key_id
            or not isinstance(getattr(credential, "password", None), str)
        ):
            raise ОшибкаКонфигурацииКлючей(
                "Версия ключа отсутствует или принадлежит другой записи Windows Credential Manager"
            )
        encoded_keys[key_id] = credential.password
    return _создать_keyring(current_key_id, encoded_keys)

class ДекодерПоставки(Protocol):
    """Доверенный декодер одной версии схемы конкретного товара поставщика."""

    поставщик_id: str
    товар_поставщика_id: int
    схема_id: str

    def декодировать(self, данные: object, количество: int) -> Sequence[str | bytes]: ...


@dataclass(frozen=True)
class ВыдаваемыйМатериал:
    единица_id: str
    материал: str | bytes = field(repr=False)


@dataclass(frozen=True)
class ОтчётПакетнойРотации:
    """Сводка пакетной ротации без раскрытия ссылок партий."""

    перешифровано: int
    уже_актуально: int


@dataclass(frozen=True)
class ОтчётКлючейВосстановления:
    """Безопасная сводка доступности версий без проверки или раскрытия материала."""

    требуемые_версии: tuple[str, ...]
    отсутствующие_версии: tuple[str, ...]

    @property
    def готово(self) -> bool:
        return not self.отсутствующие_версии


class ЗашифрованноеХранилищеВыдачи:
    """AEAD vault: ключи передаются снаружи, склад хранит только UUID и ciphertext."""

    def __init__(
        self,
        хранилище: SQLiteТорговоеХранилище,
        *,
        keyring: Mapping[str, bytes],
        текущий_ключ_id: str,
        проверить_доступ: Callable[[str, str, str], bool],
    ) -> None:
        if not isinstance(хранилище, SQLiteТорговоеХранилище):
            raise ValueError("Защищённое хранилище требует SQLite торгового ядра")
        if not isinstance(keyring, Mapping) or not keyring:
            raise ValueError("Требуется передать внешнее хранилище ключей")
        keys: dict[str, bytes] = {}
        for key_id, key in keyring.items():
            if (
                not isinstance(key_id, str) or key_id != key_id.strip()
                or not _ИДЕНТИФИКАТОР_ПРОЦЕССА.fullmatch(key_id)
            ):
                raise ValueError("Версия ключа задана некорректно")
            if not isinstance(key, bytes) or len(key) != 32:
                raise ValueError("Ключ AES-GCM должен содержать 32 байта")
            keys[key_id] = bytes(key)
        if текущий_ключ_id not in keys:
            raise ValueError("Текущая версия ключа отсутствует во внешнем keyring")
        if not callable(проверить_доступ):
            raise ValueError("Для чтения содержимого обязателен внешний контроль доступа")
        self._хранилище = хранилище
        self._ключи = keys
        self._текущий_ключ_id = текущий_ключ_id
        self._проверить_доступ = проверить_доступ

    def проверить_ключи_для_восстановления(self) -> ОтчётКлючейВосстановления:
        """Сверить key ID SQLite-копии с внешним keyring без расшифрования."""
        try:
            required = self._хранилище.версии_ключей_защищённых_поставок()
        except Exception:
            raise ОшибкаХранилищаВыдачи(
                "Не удалось проверить версии ключей защищённого склада"
            ) from None
        missing = tuple(key_id for key_id in required if key_id not in self._ключи)
        return ОтчётКлючейВосстановления(required, missing)

    def проверить_криптографическую_целостность_поставки(
        self, поставщик_id: str, заказ_поставщика_id: str,
    ) -> int:
        """Проверить AEAD и keyed HMAC, не возвращая содержимое и не меняя выдачу."""
        try:
            receipt = self._хранилище.получить_метаданные_защищённой_поставки(
                поставщик_id, заказ_поставщика_id,
            )
            if (
                receipt is None or receipt.ключ_id is None
                or receipt.material_hmac is None or receipt.количество <= 0
            ):
                raise ОшибкаХранилищаВыдачи("Защищённая поставка не найдена")
            master_key = self._ключи.get(receipt.ключ_id)
            if master_key is None:
                raise ОшибкаХранилищаВыдачи("Ключ версии недоступен")
            encryption_key, hmac_key = self._derive(master_key, receipt.ключ_id)
            records = self._хранилище.получить_зашифрованные_единицы_поставки(
                поставщик_id, заказ_поставщика_id,
            )
            if len(records) != receipt.количество:
                raise ОшибкаХранилищаВыдачи("Состав поставки не совпадает с квитанцией")
            materials: list[str | bytes] = []
            for record in records:
                if record.ключ_id != receipt.ключ_id or record.товар_id != receipt.товар_id:
                    raise ОшибкаХранилищаВыдачи("Метаданные единиц поставки расходятся")
                aad = self._aad(
                    record.поставщик_id, record.заказ_поставщика_id,
                    record.товар_id, record.единица_id,
                )
                try:
                    packed = AESGCM(encryption_key).decrypt(
                        record.nonce, record.ciphertext, aad,
                    )
                except (InvalidTag, ValueError):
                    raise ОшибкаХранилищаВыдачи("Целостность не подтверждена") from None
                materials.append(self._unpack(packed))
            actual_hmac = self._digest(hmac_key, materials)
            if not hmac.compare_digest(receipt.material_hmac, actual_hmac):
                raise ОшибкаХранилищаВыдачи("Квитанция поставки не совпадает с содержимым")
            return len(materials)
        except ОшибкаХранилищаВыдачи:
            raise
        except Exception:
            raise ОшибкаХранилищаВыдачи(
                "Не удалось проверить целостность защищённой поставки",
            ) from None

    def проверить_целостность_всех_поставок(self) -> int:
        """Проверить AEAD/HMAC всех защищённых партий без возврата материала."""
        if self._хранилище.количество_незашифрованных_поставок():
            raise ОшибкаХранилищаВыдачи(
                "Есть поставки без подтверждённого шифрования",
            )
        batches = self._хранилище.защищённые_поставки_для_проверки()
        for supplier_id, supplier_order_id in batches:
            self.проверить_криптографическую_целостность_поставки(
                supplier_id, supplier_order_id,
            )
        return len(batches)

    def импортировать_поставку(
        self,
        поставщик_id: str,
        ответ: ОтветЗакупки,
        *,
        товар_поставщика_id: int,
        локальный_товар_id: str,
        декодер: ДекодерПоставки,
    ) -> bool:
        """Нормализовать явным decoder, зашифровать и атомарно добавить партию."""
        if not isinstance(ответ, ОтветЗакупки) or ответ.состояние is not СостояниеЗакупки.ВЫДАН:
            raise ОшибкаХранилищаВыдачи("Импорт возможен только после подтверждённой выдачи поставщика")
        if (
            isinstance(товар_поставщика_id, bool)
            or not isinstance(товар_поставщика_id, int)
            or ответ.товар_id != товар_поставщика_id
        ):
            raise ОшибкаХранилищаВыдачи("ID выданного товара не совпадает с явной привязкой каталога")
        safe_supplier_id = self._идентификатор(поставщик_id, "Идентификатор поставщика", 128)
        if safe_supplier_id.casefold() == MANUAL_STOCK_SOURCE.casefold():
            raise ОшибкаХранилищаВыдачи("Источник ручного импорта зарезервирован")
        safe_order_id = self._идентификатор(ответ.идентификатор, "Идентификатор заказа", 128)
        safe_product_id = self._идентификатор(локальный_товар_id, "Идентификатор товара", 256)
        try:
            decoder_supplier_id = декодер.поставщик_id
            decoder_supplier_product_id = декодер.товар_поставщика_id
            decoder_schema_id = декодер.схема_id
        except Exception:
            raise ОшибкаХранилищаВыдачи(
                "Проверенный форматный декодер не привязан к поставщику и товару"
            ) from None
        if (
            decoder_supplier_id != safe_supplier_id
            or isinstance(decoder_supplier_product_id, bool)
            or not isinstance(decoder_supplier_product_id, int)
            or decoder_supplier_product_id != товар_поставщика_id
            or not isinstance(decoder_schema_id, str)
            or not _ИДЕНТИФИКАТОР_ПРОЦЕССА.fullmatch(decoder_schema_id)
        ):
            raise ОшибкаХранилищаВыдачи(
                "Проверенный форматный декодер не привязан к поставщику, товару и схеме"
            )
        decoder = getattr(декодер, "декодировать", None)
        if not callable(decoder):
            raise ОшибкаХранилищаВыдачи("Не задан проверенный форматный декодер поставки")
        try:
            decoded = decoder(ответ.данные_выдачи, ответ.количество)
            materials = self._проверить_материалы(decoded, ответ.количество)
        except Exception:
            raise ОшибкаХранилищаВыдачи(
                "Не удалось безопасно разобрать формат выдачи; склад не изменён"
            ) from None

        return self._импортировать_материалы(
            safe_supplier_id, safe_order_id, safe_product_id, materials, manual=False,
        )

    def _импортировать_ручные_материалы(self, product_id, batch_id, materials):
        """Вызывается только валидатором ручного импорта, без фиктивной закупки."""
        product_id = self._идентификатор(product_id, "Идентификатор товара", 256)
        batch_id = self._идентификатор(batch_id, "Идентификатор партии", 128)
        materials = self._проверить_материалы(materials, len(materials))
        return self._импортировать_материалы(
            MANUAL_STOCK_SOURCE, batch_id, product_id, materials, manual=True,
        )

    def _сканировать_уникальность(self, connection, incoming=None):
        """Проверить все партии в одном снимке транзакции, включая старые ключи."""
        # Ограничиваем объём до сортировки и чтения ciphertext в Python.
        for table in ("supplier_inventory_imports", "supplier_inventory_import_units"):
            if connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 100_000:
                raise КонфликтМатериала("Превышен лимит проверки склада")
        count, size = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(length(ciphertext)), 0) FROM supplier_delivery_materials"
        ).fetchone()
        if count > 100_000 or size > 128 * 1024 * 1024:
            raise КонфликтМатериала("Превышен лимит проверки склада")
        if connection.execute(
            "SELECT 1 FROM supplier_inventory_imports "
            "WHERE delivery_key_id IS NULL OR delivery_hmac IS NULL LIMIT 1"
        ).fetchone():
            raise КонфликтМатериала("Есть неподтверждённые старые поставки")
        if connection.execute(
            """SELECT 1 FROM supplier_delivery_materials m
               LEFT JOIN supplier_inventory_import_units l ON l.unit_id = m.unit_id
               LEFT JOIN supplier_inventory_imports r
                 ON r.supplier_id = l.supplier_id AND r.supplier_order_id = l.supplier_order_id
               WHERE r.supplier_id IS NULL LIMIT 1"""
        ).fetchone() or connection.execute(
            """SELECT 1 FROM supplier_inventory_import_units l
               LEFT JOIN supplier_inventory_imports r
                 ON r.supplier_id = l.supplier_id AND r.supplier_order_id = l.supplier_order_id
               WHERE r.supplier_id IS NULL LIMIT 1"""
        ).fetchone():
            raise КонфликтМатериала("Состав склада не подтверждён")

        incoming_hashes = None
        if incoming is not None:
            incoming_hashes = {
                hashlib.sha256(v.encode("utf-8") if isinstance(v, str) else v).digest()
                for v in incoming
            }
            if len(incoming_hashes) != len(incoming):
                raise КонфликтМатериала("Материал повторяется в новой партии")

        rows = connection.execute(
            """SELECT r.supplier_id, r.supplier_order_id, r.product_id, r.quantity,
                      r.delivery_key_id, r.delivery_hmac, l.unit_id,
                      m.ordinal, m.key_id, m.nonce, m.ciphertext
               FROM supplier_inventory_imports r
               LEFT JOIN supplier_inventory_import_units l
                 ON l.supplier_id = r.supplier_id AND l.supplier_order_id = r.supplier_order_id
               LEFT JOIN supplier_delivery_materials m ON m.unit_id = l.unit_id
               ORDER BY r.supplier_id, r.supplier_order_id, m.ordinal"""
        )
        seen = set()
        derived = {}
        batch = None
        materials = []
        batches = units = duplicates = total = 0

        def finish_batch():
            if batch is None:
                return
            quantity, key_id, expected = batch[3:]
            if len(materials) != quantity or not hmac.compare_digest(
                self._digest(derived[key_id][1], materials), expected,
            ):
                raise КонфликтМатериала("Целостность поставки не подтверждена")

        try:
            for row in rows:
                identity = (row["supplier_id"], row["supplier_order_id"], row["product_id"])
                quantity, key_id, receipt_hmac = row["quantity"], row["delivery_key_id"], row["delivery_hmac"]
                if batch is None or identity != batch[:3]:
                    finish_batch()
                    if (type(quantity) is not int or not 1 <= quantity <= _МАКС_ЕДИНИЦ
                            or not isinstance(key_id, str) or not isinstance(receipt_hmac, bytes)
                            or len(receipt_hmac) != 32):
                        raise КонфликтМатериала("Квитанция поставки не подтверждена")
                    batch = (*identity, quantity, key_id, receipt_hmac)
                    materials = []
                    batches += 1
                units += 1
                if (units > 100_000 or row["unit_id"] is None or row["key_id"] != key_id
                        or type(row["ordinal"]) is not int or row["ordinal"] != len(materials)
                        or not isinstance(row["nonce"], bytes) or len(row["nonce"]) != 12
                        or not isinstance(row["ciphertext"], bytes)
                        or not 17 < len(row["ciphertext"]) <= _МАКС_МАТЕРИАЛА + 17):
                    raise КонфликтМатериала("Уникальность склада не подтверждена")
                total += len(row["ciphertext"])
                if total > 128 * 1024 * 1024:
                    raise КонфликтМатериала("Превышен лимит проверки склада")
                if key_id not in derived:
                    key = self._ключи.get(key_id)
                    if key is None:
                        raise КонфликтМатериала("Недоступна версия ключа склада")
                    derived[key_id] = self._derive(key, key_id)
                aad = self._aad(*identity, row["unit_id"])
                packed = AESGCM(derived[key_id][0]).decrypt(row["nonce"], row["ciphertext"], aad)
                material = self._unpack(packed)
                raw = material.encode("utf-8") if isinstance(material, str) else material
                if not raw:
                    raise КонфликтМатериала("Формат склада не подтверждён")
                fingerprint = hashlib.sha256(raw).digest()
                if fingerprint in seen:
                    duplicates += 1
                seen.add(fingerprint)
                if incoming_hashes is not None and fingerprint in incoming_hashes:
                    raise КонфликтМатериала("Материал уже присутствует на складе")
                materials.append(material)
            finish_batch()
        except КонфликтМатериала:
            raise
        except (InvalidTag, ValueError, TypeError, ОшибкаХранилищаВыдачи):
            raise КонфликтМатериала("Целостность склада не подтверждена") from None
        return ОтчётУникальностиМатериалов(batches, units, duplicates)

    def проверить_уникальность_всех_материалов(self) -> ОтчётУникальностиМатериалов:
        """Прочитать агрегаты повторов всех партий без выдачи и изменения склада."""
        try:
            with self._хранилище._транзакция() as connection:
                return self._сканировать_уникальность(connection)
        except КонфликтМатериала:
            raise
        except Exception:
            raise КонфликтМатериала("Уникальность склада не подтверждена") from None

    def _проверить_уникальность_материалов(self, connection, materials, manual):
        # Проверка вызывается внутри BEGIN IMMEDIATE перед вставкой любой партии.
        report = self._сканировать_уникальность(connection, materials)
        if report.повторов:
            raise КонфликтМатериала("В существующем складе обнаружены повторы")

    def _импортировать_материалы(self, safe_supplier_id, safe_order_id, safe_product_id, materials, *, manual):
        receipt = self._хранилище.получить_метаданные_защищённой_поставки(
            safe_supplier_id, safe_order_id,
        )
        if receipt is not None:
            if receipt.ключ_id is None or receipt.material_hmac is None:
                raise ОшибкаХранилищаВыдачи(
                    "Заказ уже связан с обычным импортом; безопасный повтор заблокирован"
                )
            old_master_key = self._ключи.get(receipt.ключ_id)
            if old_master_key is None:
                raise ОшибкаХранилищаВыдачи("Ключ версии недоступен; повтор импорта остановлен")
            _, old_hmac_key = self._derive(old_master_key, receipt.ключ_id)
            expected = self._digest(old_hmac_key, materials)
            if manual and not self._хранилище._это_ручная_партия(safe_order_id):
                raise КонфликтМатериала("Источник партии не подтверждён")
            if (
                receipt.товар_id == safe_product_id
                and receipt.количество == len(materials)
                and hmac.compare_digest(receipt.material_hmac, expected)
            ):
                if manual:
                    try:
                        self.проверить_криптографическую_целостность_поставки(
                            safe_supplier_id, safe_order_id,
                        )
                    except ОшибкаХранилищаВыдачи:
                        raise КонфликтМатериала("Целостность партии не подтверждена") from None
                return False
            raise КонфликтМатериала("Заказ уже связан с другими данными")

        master_key = self._ключи[self._текущий_ключ_id]
        encryption_key, hmac_key = self._derive(master_key, self._текущий_ключ_id)
        material_hmac = self._digest(hmac_key, materials)
        encrypted: list[tuple[str, bytes, bytes]] = []
        for material in materials:
            unit_id = uuid.uuid4().hex
            aad = self._aad(safe_supplier_id, safe_order_id, safe_product_id, unit_id)
            nonce = os.urandom(12)
            packed = (b"\x00" + material.encode("utf-8")) if isinstance(material, str) else (b"\x01" + material)
            encrypted.append((unit_id, nonce, AESGCM(encryption_key).encrypt(nonce, packed, aad)))
        try:
            check = lambda connection, is_manual: self._проверить_уникальность_материалов(
                connection, materials, is_manual,
            )
            if manual:
                return self._хранилище._импортировать_зашифрованную_поставку(
                    safe_supplier_id, safe_order_id, safe_product_id, self._текущий_ключ_id,
                    material_hmac, tuple(encrypted), manual=True, проверить_уникальность=check,
                )
            return self._хранилище.импортировать_зашифрованную_поставку(
                safe_supplier_id, safe_order_id, safe_product_id, self._текущий_ключ_id,
                material_hmac, tuple(encrypted), _проверить_уникальность=check,
            )
        except КонфликтМатериала:
            raise
        except КонфликтРезервирования:
            raise КонфликтМатериала("Конфликт партии или состава склада") from None
        except Exception:
            raise ОшибкаХранилищаВыдачи(
                "Защищённая поставка не импортирована; транзакция склада отменена"
            ) from None

    def получить_для_выдачи(
        self, резерв_id: str, *, actor: str,
    ) -> tuple[ВыдаваемыйМатериал, ...]:
        """Вернуть plaintext только после права доступа и активного durable intent."""
        if not isinstance(actor, str) or not _ИДЕНТИФИКАТОР_ПРОЦЕССА.fullmatch(actor):
            raise ОшибкаХранилищаВыдачи("Идентификатор адаптера выдачи задан некорректно")
        context = self._хранилище.контекст_резерва_материала(резерв_id)
        if context is None:
            raise ОшибкаХранилищаВыдачи("Резерв для выдачи не найден")
        allowed = False
        try:
            allowed = self._проверить_доступ(actor, context.площадка, context.заказ_id) is True
        except Exception:
            allowed = False
        if not allowed or not context.выдача_активна:
            self._хранилище.записать_аудит_доступа_к_материалу(
                резерв_id, actor, разрешён=False,
            )
            raise ОшибкаХранилищаВыдачи("Доступ запрещён или нет активной попытки выдачи")

        try:
            records = self._хранилище.получить_зашифрованный_материал_для_выдачи(резерв_id)
            result: list[ВыдаваемыйМатериал] = []
            for record in records:
                master_key = self._ключи.get(record.ключ_id)
                if master_key is None:
                    raise ОшибкаХранилищаВыдачи("Ключ версии недоступен")
                encryption_key, _ = self._derive(master_key, record.ключ_id)
                aad = self._aad(
                    record.поставщик_id, record.заказ_поставщика_id,
                    record.товар_id, record.единица_id,
                )
                try:
                    packed = AESGCM(encryption_key).decrypt(record.nonce, record.ciphertext, aad)
                except (InvalidTag, ValueError):
                    raise ОшибкаХранилищаВыдачи("Целостность не подтверждена") from None
                if not packed:
                    raise ОшибкаХранилищаВыдачи("Целостность не подтверждена")
                if packed[0] == 0:
                    try:
                        material: str | bytes = packed[1:].decode("utf-8")
                    except UnicodeDecodeError:
                        raise ОшибкаХранилищаВыдачи("Целостность не подтверждена") from None
                elif packed[0] == 1:
                    material = packed[1:]
                else:
                    raise ОшибкаХранилищаВыдачи("Целостность не подтверждена")
                result.append(ВыдаваемыйМатериал(record.единица_id, material))
            if not self._хранилище.завершить_одноразовое_раскрытие_материала(
                резерв_id, actor,
            ):
                raise ОшибкаХранилищаВыдачи(
                    "Доступ запрещён: материал уже раскрыт или intent выдачи завершён"
                )
            return tuple(result)
        except ОшибкаХранилищаВыдачи:
            self._хранилище.записать_аудит_доступа_к_материалу(
                резерв_id, actor, разрешён=False,
            )
            raise
        except Exception:
            self._хранилище.записать_аудит_доступа_к_материалу(
                резерв_id, actor, разрешён=False,
            )
            raise ОшибкаХранилищаВыдачи("Защищённое содержимое не удалось прочитать") from None

    def ротировать_ключ(self, поставщик_id: str, заказ_поставщика_id: str) -> bool:
        """Перешифровать партию новой версией ключа без смены складских ID."""
        receipt = self._хранилище.получить_метаданные_защищённой_поставки(
            поставщик_id, заказ_поставщика_id,
        )
        if receipt is None or receipt.ключ_id is None or receipt.material_hmac is None:
            raise ОшибкаХранилищаВыдачи("Зашифрованная поставка для ротации не найдена")
        old_master_key = self._ключи.get(receipt.ключ_id)
        new_master_key = self._ключи.get(self._текущий_ключ_id)
        if old_master_key is None:
            raise ОшибкаХранилищаВыдачи("Старый ключ версии недоступен; ротация остановлена")
        if new_master_key is None or receipt.ключ_id == self._текущий_ключ_id:
            raise ОшибкаХранилищаВыдачи("Для ротации требуется новая доступная версия ключа")
        old_encryption_key, _ = self._derive(old_master_key, receipt.ключ_id)
        new_encryption_key, new_hmac_key = self._derive(new_master_key, self._текущий_ключ_id)
        records = self._хранилище.получить_зашифрованные_единицы_поставки(
            поставщик_id, заказ_поставщика_id,
        )
        plaintext: list[tuple[str, bytes]] = []
        for record in records:
            if record.ключ_id != receipt.ключ_id:
                raise ОшибкаХранилищаВыдачи("Версии ключей партии расходятся; ротация остановлена")
            aad = self._aad(
                record.поставщик_id, record.заказ_поставщика_id,
                record.товар_id, record.единица_id,
            )
            try:
                packed = AESGCM(old_encryption_key).decrypt(record.nonce, record.ciphertext, aad)
            except (InvalidTag, ValueError):
                raise ОшибкаХранилищаВыдачи("Целостность не подтверждена; ротация остановлена") from None
            plaintext.append((record.единица_id, packed))
        materials = tuple(self._unpack(packed) for _, packed in plaintext)
        material_hmac = self._digest(new_hmac_key, materials)
        encrypted = []
        for (unit_id, packed), record in zip(plaintext, records, strict=True):
            nonce = os.urandom(12)
            aad = self._aad(
                record.поставщик_id, record.заказ_поставщика_id,
                record.товар_id, unit_id,
            )
            encrypted.append((unit_id, nonce, AESGCM(new_encryption_key).encrypt(nonce, packed, aad)))
        try:
            self._хранилище.ротировать_ключ_поставки(
                поставщик_id, заказ_поставщика_id, receipt.ключ_id,
                self._текущий_ключ_id, material_hmac, tuple(encrypted),
            )
        except Exception:
            raise ОшибкаХранилищаВыдачи("Ротация ключа не сохранена; прежняя версия сохранена") from None
        return True

    def ротировать_все_поставки(self) -> ОтчётПакетнойРотации:
        """Проверить все партии до ротации и возобновляемо сменить их ключи."""
        if self._хранилище.количество_незашифрованных_поставок():
            raise ОшибкаХранилищаВыдачи(
                "Пакетная ротация остановлена: найдены поставки без подтверждённого шифрования"
            )

        references = self._хранилище.защищённые_поставки_для_проверки()
        planned: list[tuple[str, str, str]] = []
        already_current = 0
        for supplier_id, supplier_order_id in references:
            receipt = self._хранилище.получить_метаданные_защищённой_поставки(
                supplier_id, supplier_order_id,
            )
            if receipt is None or receipt.ключ_id is None or receipt.material_hmac is None:
                raise ОшибкаХранилищаВыдачи(
                    "Пакетная ротация остановлена: состав поставок изменился"
                )
            self.проверить_криптографическую_целостность_поставки(
                supplier_id, supplier_order_id,
            )
            if receipt.ключ_id == self._текущий_ключ_id:
                already_current += 1
            else:
                planned.append((supplier_id, supplier_order_id, receipt.ключ_id))

        rotated = 0
        for supplier_id, supplier_order_id, expected_key_id in planned:
            receipt = self._хранилище.получить_метаданные_защищённой_поставки(
                supplier_id, supplier_order_id,
            )
            if receipt is None or receipt.ключ_id is None:
                raise ОшибкаХранилищаВыдачи(
                    "Пакетная ротация остановлена: состав поставок изменился"
                )
            if receipt.ключ_id == self._текущий_ключ_id:
                already_current += 1
                continue
            if receipt.ключ_id != expected_key_id:
                raise ОшибкаХранилищаВыдачи(
                    "Пакетная ротация остановлена: версия ключа изменилась во время операции"
                )
            self.ротировать_ключ(supplier_id, supplier_order_id)
            rotated += 1

        if self._хранилище.количество_незашифрованных_поставок() or any(
            key_id != self._текущий_ключ_id
            for key_id in self._хранилище.версии_ключей_защищённых_поставок()
        ):
            raise ОшибкаХранилищаВыдачи(
                "Пакетная ротация остановлена: остались поставки на другой версии ключа"
            )
        return ОтчётПакетнойРотации(rotated, already_current)

    @staticmethod
    def _проверить_материалы(
        values: object, expected_quantity: int,
    ) -> tuple[str | bytes, ...]:
        if not isinstance(values, (tuple, list)) or len(values) != expected_quantity:
            raise ValueError("Decoder должен вернуть список ровно заданного размера")
        result: list[str | bytes] = []
        total = 0
        for value in values:
            if isinstance(value, str):
                raw = value.encode("utf-8")
            elif isinstance(value, bytes):
                raw = value
            else:
                raise ValueError("Decoder вернул неподдерживаемый тип материала")
            if not raw or len(raw) > _МАКС_МАТЕРИАЛА:
                raise ValueError("Decoder вернул пустой или слишком большой материал")
            total += len(raw)
            if total > _МАКС_ПАРТИИ:
                raise ValueError("Материалы превышают допустимый размер партии")
            result.append(value)
        if len(result) > _МАКС_ЕДИНИЦ:
            raise ValueError("Количество материалов превышает безопасный предел")
        return tuple(result)

    @classmethod
    def _derive(cls, master_key: bytes, key_id: str) -> tuple[bytes, bytes]:
        material = HKDF(
            algorithm=hashes.SHA256(), length=64,
            salt=hashlib.sha256(key_id.encode("utf-8")).digest(),
            info=b"SteamCartBot3 supplier delivery vault v1",
        ).derive(master_key)
        return material[:32], material[32:]

    @staticmethod
    def _digest(hmac_key: bytes, materials: Sequence[str | bytes]) -> bytes:
        digest = hmac.new(hmac_key, digestmod=hashlib.sha256)
        digest.update(b"SCB3-DELIVERY-MATERIALS-V1\x00")
        digest.update(len(materials).to_bytes(4, "big"))
        for material in materials:
            raw = material.encode("utf-8") if isinstance(material, str) else material
            digest.update(b"s" if isinstance(material, str) else b"b")
            digest.update(len(raw).to_bytes(8, "big"))
            digest.update(raw)
        return digest.digest()

    @staticmethod
    def _aad(supplier_id: str, order_id: str, product_id: str, unit_id: str) -> bytes:
        return json.dumps(
            [supplier_id, order_id, product_id, unit_id],
            ensure_ascii=True, separators=(",", ":"),
        ).encode("ascii")

    @staticmethod
    def _идентификатор(value: str, label: str, maximum: int) -> str:
        if not isinstance(value, str):
            raise ОшибкаХранилищаВыдачи(f"{label} задан некорректно")
        normalized = value.strip()
        if (
            not normalized or len(normalized) > maximum
            or any(ord(char) < 32 or ord(char) == 127 for char in normalized)
        ):
            raise ОшибкаХранилищаВыдачи(f"{label} задан некорректно")
        return normalized

    @staticmethod
    def _unpack(packed: bytes) -> str | bytes:
        if not packed:
            raise ОшибкаХранилищаВыдачи("Целостность не подтверждена")
        if packed[0] == 0:
            try:
                return packed[1:].decode("utf-8")
            except UnicodeDecodeError:
                raise ОшибкаХранилищаВыдачи("Целостность не подтверждена") from None
        if packed[0] == 1:
            return packed[1:]
        raise ОшибкаХранилищаВыдачи("Целостность не подтверждена")
