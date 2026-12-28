"""Проверка восстановления systemd без доступа к системным ключам."""
import base64
import json
import subprocess
from types import SimpleNamespace

import pytest

from services.supplier_delivery_vault import ВнешнееКольцоКлючей, настройка_keyring_из_окружения
from services.supplier_systemd_credentials import _ИМЯ_CREDENTIAL
from services.supplier_systemd_recovery import (
    ОшибкаSystemdRecovery,
    создать_зашифрованный_systemd_credential,
)


def _ring():
    return ВнешнееКольцоКлючей({"v1": bytes(range(32)), "v2": b"x" * 32}, "v2")


@pytest.mark.parametrize("scope,policy", [("system", "host"), ("user", "host+tpm2")])
def test_roundtrip_uses_only_stdin_and_checks_identity(scope, policy, monkeypatch):
    monkeypatch.setenv("PRIVATE_TEST_SECRET", "must-not-be-passed")
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        assert "PRIVATE_TEST_SECRET" not in kwargs["env"]
        assert kwargs["stderr"] == subprocess.DEVNULL
        assert kwargs["timeout"] == 60
        assert command[0] == "systemd-creds"
        assert "--name=" + _ИМЯ_CREDENTIAL in command
        assert ("--user" in command) == (scope == "user")
        assert command[-2:] == ["-", "-"]
        if "encrypt" in command:
            assert "--with-key=" + policy in command
            config = json.loads(kwargs["input"])
            assert base64.b64decode(config["keys"]["v1"]) == bytes(range(32))
            return SimpleNamespace(returncode=0, stdout=b"sealed:" + kwargs["input"])
        assert "--newline=no" in command
        return SimpleNamespace(returncode=0, stdout=kwargs["input"][7:])

    encrypted = создать_зашифрованный_systemd_credential(
        _ring(), scope=scope, key_policy=policy, runner=run,
    )
    restored = настройка_keyring_из_окружения({
        "STEAM_CART_SUPPLIER_VAULT_KEYRING": encrypted[7:].decode("ascii"),
    })
    assert dict(restored.ключи) == dict(_ring().ключи)
    assert restored.текущий_ключ_id == "v2"
    assert len(calls) == 2
    assert all("eHh4" not in str(command) for command, _ in calls)


@pytest.mark.parametrize("failure", ["encrypt", "decrypt", "mismatch", "timeout"])
def test_systemd_errors_do_not_return_unverified_credential(failure):
    def run(command, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 60)
        if "encrypt" in command:
            return SimpleNamespace(returncode=int(failure == "encrypt"), stdout=b"sealed")
        return SimpleNamespace(returncode=int(failure == "decrypt"), stdout=b"wrong")

    with pytest.raises(ОшибкаSystemdRecovery):
        создать_зашифрованный_systemd_credential(_ring(), scope="system", key_policy="host", runner=run)


@pytest.mark.parametrize("scope,policy", [("auto", "host"), ("system", "null"), ("user", "auto")])
def test_unsafe_policy_is_rejected_before_process(scope, policy):
    def forbidden(*args, **kwargs):
        pytest.fail("Процесс не должен запускаться")

    with pytest.raises(ОшибкаSystemdRecovery):
        создать_зашифрованный_systemd_credential(_ring(), scope=scope, key_policy=policy, runner=forbidden)


def test_invalid_keyring_is_rejected_before_process():
    with pytest.raises(ОшибкаSystemdRecovery):
        создать_зашифрованный_systemd_credential(
            ВнешнееКольцоКлючей({"v1": b"short"}, "v1"),
            scope="system", key_policy="host", runner=lambda *a, **k: pytest.fail("unexpected process"),
        )
