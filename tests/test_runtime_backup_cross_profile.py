"""Проверка переноса зашифрованного ключа между отдельными Windows-runner."""
from __future__ import annotations

import os
import secrets
import shutil
import sys
import uuid
from pathlib import Path

import pytest


_RECOVERY_PHRASE = "synthetic-cross-profile-ci-recovery-phrase-v1"
_STATE = '{"synthetic":true,"order_id":"CI-TRANSFER-1"}\n'


def _интеграционный_этап(этап: str) -> bool:
    return (
        sys.platform == "win32"
        and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
        and os.environ.get("SCB_TEST_CREDENTIALS_ISOLATED") != "1"
        and os.environ.get("SCB_TRANSFER_PHASE") == этап
    )


def _артефакты() -> Path:
    raw = os.environ.get("SCB_TRANSFER_ARTIFACT_DIR")
    if not raw:
        raise AssertionError("SCB_TRANSFER_ARTIFACT_DIR не задан")
    return Path(raw).resolve()


def _ограниченный_credential_backend(backend, service: str):
    """Ограничить настоящий Windows Credential Manager уникальной записью CI."""

    class ScopedCredentialBackend:
        @property
        def persist(self):
            return backend.persist

        @persist.setter
        def persist(self, value):
            backend.persist = value

        @staticmethod
        def _service(requested_service: str) -> str:
            if requested_service != "SteamCartManager/RuntimeBackup":
                raise AssertionError("Неожиданный адрес credentials")
            return service

        def get_credential(self, requested_service: str, username: str):
            return backend.get_credential(self._service(requested_service), username)

        def set_password(self, requested_service: str, username: str, password: str):
            backend.set_password(self._service(requested_service), username, password)

    return ScopedCredentialBackend()


@pytest.mark.skipif(
    not _интеграционный_этап("export"),
    reason="Экспорт запускается только на отдельном GitHub-hosted Windows-runner",
)
def test_export_synthetic_encrypted_bundle_for_another_windows_profile(tmp_path, monkeypatch, capsys):
    import runtime_backup as backup
    from services import supplier_delivery_vault

    backend = supplier_delivery_vault._создать_windows_credential_backend()
    service = f"SteamCartManager/RuntimeBackup/CI-{uuid.uuid4().hex}"
    username = "backup"
    phrase = secrets.token_urlsafe(36)
    artifact_dir = _артефакты()
    artifact_dir.mkdir(parents=True, exist_ok=True)
    bundle = artifact_dir / "runtime-key.scbkey"
    archive = artifact_dir / "synthetic-runtime.scbkp"
    source = tmp_path / "source"
    source.mkdir()
    (source / "runtime-state.json").write_text(_STATE, encoding="utf-8")

    original_persist = backend.persist
    try:
        backend.persist = "local machine"
        backend.set_password(service, username, phrase)
        monkeypatch.setattr(
            supplier_delivery_vault,
            "_создать_windows_credential_backend",
            lambda: _ограниченный_credential_backend(backend, service),
        )
        monkeypatch.setattr(backup, "getpass", lambda *_args: _RECOVERY_PHRASE)

        backup.create_backup(source, archive, phrase)
        assert backup.main(["export-key", "--output", str(bundle)]) == 0
        output = capsys.readouterr().out

        assert "Создана переносимая зашифрованная копия ключа" in output
        assert phrase not in output and _RECOVERY_PHRASE not in output
        assert phrase.encode("utf-8") not in bundle.read_bytes()
        assert _STATE.encode("utf-8") not in archive.read_bytes()
        assert {item.name for item in artifact_dir.iterdir()} == {
            "runtime-key.scbkey", "synthetic-runtime.scbkp",
        }
    finally:
        shutil.rmtree(source, ignore_errors=True)
        if backend.get_credential(service, username) is not None:
            backend.delete_password(service, username)
        backend.persist = original_persist


@pytest.mark.skipif(
    not _интеграционный_этап("import"),
    reason="Импорт запускается на новом GitHub-hosted Windows-runner",
)
def test_import_verify_and_restore_bundle_under_a_separate_windows_profile(
    tmp_path, monkeypatch, capsys,
):
    import runtime_backup as backup
    from services import supplier_delivery_vault

    backend = supplier_delivery_vault._создать_windows_credential_backend()
    service = f"SteamCartManager/RuntimeBackup/CI-{uuid.uuid4().hex}"
    username = "backup"
    artifact_dir = _артефакты()
    bundle = artifact_dir / "runtime-key.scbkey"
    archive = artifact_dir / "synthetic-runtime.scbkp"
    if not bundle.is_file() or not archive.is_file():
        pytest.fail("Артефакты переноса из исходного Windows-runner не найдены")

    destination_backend = _ограниченный_credential_backend(backend, service)
    monkeypatch.setattr(
        supplier_delivery_vault,
        "_создать_windows_credential_backend",
        lambda: destination_backend,
    )
    monkeypatch.setattr(backup, "getpass", lambda *_args: _RECOVERY_PHRASE)
    destination = tmp_path / "restored-runtime"
    original_persist = backend.persist

    try:
        assert backup.main(["import-key", "--bundle", str(bundle)]) == 0
        assert backup.main([
            "verify-key", "--bundle", str(bundle), "--backup", str(archive),
            "--match-windows-credential",
        ]) == 0
        assert backup.main([
            "restore", "--backup", str(archive), "--destination", str(destination),
            "--restore-confirmed", "--windows-credential", "--require-file",
            "runtime-state.json",
        ]) == 0
        output = capsys.readouterr().out
        assert "Переносимая копия ключа проверена" in output
        assert _RECOVERY_PHRASE not in output
        assert (destination / "runtime-state.json").read_text(encoding="utf-8") == _STATE
    finally:
        if backend.get_credential(service, username) is not None:
            backend.delete_password(service, username)
        backend.persist = original_persist
