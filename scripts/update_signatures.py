"""Проверка подписи манифеста обновления Windows-панели."""
from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

# Ключи издателя добавляются в исходный код после независимой проверки.
# Пустой список запрещает установку сетевых обновлений.
TRUSTED_UPDATE_KEYS: tuple[bytes, ...] = ()
_CONTEXT = b"SteamCartManager/update-manifest/v1\x00"
SIGNATURE_SIZE = 64


def public_bytes(key: Ed25519PrivateKey) -> bytes:
    from cryptography.hazmat.primitives import serialization
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def sign_manifest(manifest: bytes, key: Ed25519PrivateKey) -> bytes:
    public = public_bytes(key)
    return hashlib.sha256(public).digest() + key.sign(_CONTEXT + manifest)


def verify_manifest(manifest: bytes, signature: bytes) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if len(signature) != 32 + SIGNATURE_SIZE:
        raise ValueError("Некорректная подпись обновления")
    key_id, signed = signature[:32], signature[32:]
    for public in TRUSTED_UPDATE_KEYS:
        if hashlib.sha256(public).digest() == key_id:
            try:
                Ed25519PublicKey.from_public_bytes(public).verify(signed, _CONTEXT + manifest)
            except (InvalidSignature, ValueError) as error:
                raise ValueError("Подпись обновления не подтверждена") from error
            return
    raise ValueError("Ключ издателя обновления не входит в доверенный список")
