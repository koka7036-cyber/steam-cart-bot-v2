"""Проверки локальной резервной DLL ASF без запуска ASF."""
import hashlib
import os

import pytest

from services.asf_plugin_rollback import verify_plugin_rollback
from services.asf_plugin_update_plan import preview_plugin_update


@pytest.fixture
def copies(tmp_path):
    current = tmp_path / "installed" / "ASFEnhance.dll"
    backup = tmp_path / "backup" / "ASFEnhance.dll"
    current.parent.mkdir()
    backup.parent.mkdir()
    current.write_bytes(b"synthetic installed DLL")
    backup.write_bytes(current.read_bytes())
    return current, backup, hashlib.sha256(current.read_bytes()).hexdigest()


def test_preview_verifies_separate_dll_without_enabling_update(copies):
    current, backup, digest = copies
    before = (current.read_bytes(), backup.read_bytes())
    plan = preview_plugin_update("ASFEnhance", "3.0.0.5", "3.0.0.6", "7.0.1.0",
                                 installed_sha256=digest, installed_dll=current, backup_dll=backup)
    checks = {row["проверка"]: row for row in plan["проверки"]}
    assert checks["Резервная DLL"]["состояние"] == "подтверждено"
    assert checks["Резервная копия"]["состояние"] == "нет данных"
    assert plan["разрешено_исполнение"] is False
    assert str(current.parent) not in repr(plan) and str(backup.parent) not in repr(plan)
    assert (current.read_bytes(), backup.read_bytes()) == before


@pytest.mark.parametrize("damage", ["current", "backup", "hash", "missing", "same", "other_name", "large"])
def test_unverified_backup_never_confirms(copies, damage):
    current, backup, digest = copies
    if damage == "current":
        current.write_bytes(b"changed")
    elif damage == "backup":
        backup.write_bytes(b"changed")
    elif damage == "hash":
        digest = "0" * 64
    elif damage == "missing":
        backup.unlink()
    elif damage == "same":
        backup = current
    elif damage == "other_name":
        backup = backup.rename(backup.with_name("Other.dll"))
    elif damage == "large":
        with backup.open("wb") as stream:
            stream.truncate(32 * 1024 * 1024 + 1)
    assert verify_plugin_rollback("ASFEnhance", current, backup, digest)["состояние"] == "блокирует"


def test_hardlinked_copy_is_not_independent(copies):
    current, backup, digest = copies
    backup.unlink()
    try:
        os.link(current, backup)
    except OSError:
        pytest.skip("Файловая система не поддерживает жёсткие ссылки")
    assert verify_plugin_rollback("ASFEnhance", current, backup, digest)["состояние"] == "блокирует"


def test_change_during_comparison_is_detected(copies, monkeypatch):
    from services import asf_plugin_rollback as module
    current, backup, digest = copies
    original = module._hash_file
    def changing(path):
        result = original(path)
        if path == backup:
            current.write_bytes(b"changed during check")
        return result
    monkeypatch.setattr(module, "_hash_file", changing)
    assert verify_plugin_rollback("ASFEnhance", current, backup, digest)["состояние"] == "блокирует"


def test_partial_or_invalid_metadata_is_rejected(copies):
    current, backup, digest = copies
    with pytest.raises(ValueError):
        preview_plugin_update("ASFEnhance", "3.0.0.5", "3.0.0.6", "7.0.1.0", installed_dll=current)
    with pytest.raises(ValueError):
        verify_plugin_rollback("ASFEnhance", current, backup, "bad")
    assert verify_plugin_rollback("ASFEnhance", current.relative_to(current.anchor), backup, digest)["состояние"] == "блокирует"
