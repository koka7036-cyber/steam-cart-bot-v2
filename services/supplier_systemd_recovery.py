"""Подготовка зашифрованного systemd credential из переносимого keyring."""
from __future__ import annotations

import base64
import hmac
import json
import os
import subprocess

from services.supplier_delivery_vault import ВнешнееКольцоКлючей, настройка_keyring_из_окружения
from services.supplier_systemd_credentials import _ИМЯ_CREDENTIAL, _МАКС_РАЗМЕР_CREDENTIAL


class ОшибкаSystemdRecovery(ValueError):
    pass


def создать_зашифрованный_systemd_credential(
    keyring: ВнешнееКольцоКлючей, *, scope: str, key_policy: str, runner=None,
) -> bytes:
    """Зашифровать в памяти и проверить расшифрование до записи вызывающей стороной."""
    if scope not in {"system", "user"} or key_policy not in {"host", "host+tpm2"}:
        raise ОшибкаSystemdRecovery("Нужно явно выбрать область и защищённый ключ systemd.")
    if not isinstance(keyring, ВнешнееКольцоКлючей):
        raise ОшибкаSystemdRecovery("Некорректный keyring.")
    try:
        config = {"current_key_id": keyring.текущий_ключ_id, "keys": {
            name: base64.b64encode(value).decode("ascii") for name, value in keyring.ключи.items()
        }}
        plain = json.dumps(config, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        if len(plain) > _МАКС_РАЗМЕР_CREDENTIAL:
            raise ValueError
        настройка_keyring_из_окружения({"STEAM_CART_SUPPLIER_VAULT_KEYRING": plain.decode("ascii")})
    except (ValueError, TypeError, AttributeError):
        raise ОшибкаSystemdRecovery("Некорректный keyring.") from None

    execute = runner or subprocess.run
    environment = {key: value for key, value in os.environ.items() if key in {
        "PATH", "HOME", "LANG", "LC_ALL", "XDG_RUNTIME_DIR", "SYSTEMROOT", "SystemRoot",
    }}
    options = ["--name=" + _ИМЯ_CREDENTIAL]
    if scope == "user":
        options.append("--user")

    def run(arguments: list[str], data: bytes) -> bytes:
        try:
            result = execute(["systemd-creds", *options, *arguments, "-", "-"], input=data,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment,
                             timeout=60, check=False)
        except (OSError, subprocess.SubprocessError):
            raise ОшибкаSystemdRecovery("systemd-creds недоступен или не завершил операцию.") from None
        if result.returncode or not isinstance(result.stdout, bytes) or not 0 < len(result.stdout) <= 1_048_576:
            raise ОшибкаSystemdRecovery("systemd-creds не подтвердил операцию.")
        return result.stdout

    encrypted = run(["--with-key=" + key_policy, "encrypt"], plain)
    restored = run(["--newline=no", "decrypt"], encrypted)
    if not hmac.compare_digest(plain, restored):
        raise ОшибкаSystemdRecovery("Обратная проверка systemd credential не прошла.")
    return encrypted
