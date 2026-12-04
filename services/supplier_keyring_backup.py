"""Переносимый AEAD-архив внешнего Supplier Vault keyring; без файлового IO."""
from __future__ import annotations

import base64
import binascii
import json
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from services.supplier_delivery_vault import (
    ОшибкаКонфигурацииКлючей,
    ВнешнееКольцоКлючей,
    _создать_keyring,
)


ФОРМАТ_АРХИВА = "steam-cart-supplier-keyring"
ВЕРСИЯ_АРХИВА = 1
МАКС_РАЗМЕР_АРХИВА = 1_048_576
МИН_ДЛИНА_ПАРОЛЯ = 16
МАКС_ДЛИНА_ПАРОЛЯ = 1024
МАКС_ДЛИНА_ПАРОЛЯ_UTF8 = 4096
МАКС_ВЕРСИЙ_КЛЮЧЕЙ = 256
_РАЗМЕР_СОЛИ = 16
_РАЗМЕР_NONCE = 12
_РАЗМЕР_КЛЮЧА_AES = 32
_РАЗМЕР_ТЕГА = 16
_ПАРАМЕТРЫ_SCRYPT = {"name": "scrypt", "n": 2**14, "r": 8, "p": 1}
_AAD = b"steam-cart-supplier-keyring\x00version=1"


class ОшибкаАрхиваKeyring(ValueError):
    """Безопасная ошибка формата/пароля без содержимого секретов."""


def _json_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=True,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("ascii")


def _decode_json(raw: bytes) -> object:
    def reject_duplicate_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Повторное поле JSON")
            result[key] = value
        return result

    def reject_constant(_value: str) -> object:
        raise ValueError("Недопустимая числовая константа")

    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=reject_duplicate_fields,
        parse_constant=reject_constant,
    )


def _парольные_байты(passphrase: object) -> bytes:
    if (
        not isinstance(passphrase, str)
        or not МИН_ДЛИНА_ПАРОЛЯ <= len(passphrase) <= МАКС_ДЛИНА_ПАРОЛЯ
    ):
        raise ОшибкаАрхиваKeyring("Парольная фраза не соответствует требованиям длины")
    try:
        encoded = passphrase.encode("utf-8")
    except UnicodeEncodeError:
        raise ОшибкаАрхиваKeyring("Парольная фраза не соответствует требованиям длины") from None
    if len(encoded) > МАКС_ДЛИНА_ПАРОЛЯ_UTF8:
        raise ОшибкаАрхиваKeyring("Парольная фраза не соответствует требованиям длины")
    return encoded


def _derive_key(passphrase: bytes, salt: bytes) -> bytes:
    return Scrypt(
        salt=salt,
        length=_РАЗМЕР_КЛЮЧА_AES,
        n=_ПАРАМЕТРЫ_SCRYPT["n"],
        r=_ПАРАМЕТРЫ_SCRYPT["r"],
        p=_ПАРАМЕТРЫ_SCRYPT["p"],
    ).derive(passphrase)


def _проверить_keyring(keyring: object) -> ВнешнееКольцоКлючей:
    if not isinstance(keyring, ВнешнееКольцоКлючей):
        raise ОшибкаАрхиваKeyring("Передан keyring неподдерживаемого формата")
    if not 1 <= len(keyring.ключи) <= МАКС_ВЕРСИЙ_КЛЮЧЕЙ:
        raise ОшибкаАрхиваKeyring("Количество версий ключей превышает допустимое")
    return keyring


def зашифровать_keyring(keyring: ВнешнееКольцоКлючей, passphrase: str) -> bytes:
    """Зашифровать версии ключей и метаданные; файловое IO остаётся CLI обязанностью."""
    validated = _проверить_keyring(keyring)
    password = _парольные_байты(passphrase)
    plaintext = _json_bytes(
        {
            "current_key_id": validated.текущий_ключ_id,
            "keys": {
                key_id: base64.b64encode(key).decode("ascii")
                for key_id, key in validated.ключи.items()
            },
        }
    )
    salt = secrets.token_bytes(_РАЗМЕР_СОЛИ)
    nonce = secrets.token_bytes(_РАЗМЕР_NONCE)
    encryption_key = _derive_key(password, salt)
    ciphertext = AESGCM(encryption_key).encrypt(nonce, plaintext, _AAD)
    archive = _json_bytes(
        {
            "format": ФОРМАТ_АРХИВА,
            "version": ВЕРСИЯ_АРХИВА,
            "scrypt": dict(_ПАРАМЕТРЫ_SCRYPT),
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
    )
    if len(archive) > МАКС_РАЗМЕР_АРХИВА:
        raise ОшибкаАрхиваKeyring("Размер архива превышает допустимый")
    return archive


def _decode_base64(value: object, *, exact_size: int | None = None) -> bytes:
    if not isinstance(value, str) or len(value) > МАКС_РАЗМЕР_АРХИВА:
        raise ОшибкаАрхиваKeyring("Архив содержит некорректные данные")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise ОшибкаАрхиваKeyring("Архив содержит некорректные данные") from None
    if base64.b64encode(decoded).decode("ascii") != value:
        raise ОшибкаАрхиваKeyring("Архив содержит некорректные данные")
    if exact_size is not None and len(decoded) != exact_size:
        raise ОшибкаАрхиваKeyring("Архив содержит некорректные данные")
    return decoded


def расшифровать_keyring(archive: bytes, passphrase: str) -> ВнешнееКольцоКлючей:
    """Строго проверить формат, затем расшифровать все версии или безопасно отказать."""
    if not isinstance(archive, bytes) or not archive or len(archive) > МАКС_РАЗМЕР_АРХИВА:
        raise ОшибкаАрхиваKeyring("Архив пустой или превышает допустимый размер")
    password = _парольные_байты(passphrase)
    try:
        header = _decode_json(archive)
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError):
        raise ОшибкаАрхиваKeyring("Архив повреждён или имеет неподдерживаемый формат") from None
    if (
        not isinstance(header, dict)
        or set(header) != {"format", "version", "scrypt", "salt", "nonce", "ciphertext"}
        or header.get("format") != ФОРМАТ_АРХИВА
        or type(header.get("version")) is not int
        or header.get("version") != ВЕРСИЯ_АРХИВА
        or not isinstance(header.get("scrypt"), dict)
        or set(header["scrypt"]) != set(_ПАРАМЕТРЫ_SCRYPT)
        or any(type(header["scrypt"].get(name)) is not int for name in ("n", "r", "p"))
        or header["scrypt"] != _ПАРАМЕТРЫ_SCRYPT
    ):
        raise ОшибкаАрхиваKeyring("Архив имеет неподдерживаемый формат или параметры")

    salt = _decode_base64(header["salt"], exact_size=_РАЗМЕР_СОЛИ)
    nonce = _decode_base64(header["nonce"], exact_size=_РАЗМЕР_NONCE)
    ciphertext = _decode_base64(header["ciphertext"])
    if len(ciphertext) < _РАЗМЕР_ТЕГА:
        raise ОшибкаАрхиваKeyring("Архив повреждён или имеет неподдерживаемый формат")

    try:
        encryption_key = _derive_key(password, salt)
        plaintext = AESGCM(encryption_key).decrypt(nonce, ciphertext, _AAD)
    except (InvalidTag, ValueError):
        raise ОшибкаАрхиваKeyring(
            "Неверная парольная фраза или архив повреждён"
        ) from None

    try:
        payload = _decode_json(plaintext)
        if not isinstance(payload, dict) or set(payload) != {"current_key_id", "keys"}:
            raise ValueError("Недопустимая структура")
        keyring = _создать_keyring(payload["current_key_id"], payload["keys"])
        return _проверить_keyring(keyring)
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError, ОшибкаКонфигурацииКлючей):
        raise ОшибкаАрхиваKeyring("Зашифрованный архив содержит недопустимый keyring") from None
