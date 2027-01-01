"""Integration checks against the disposable GitHub-hosted Windows vault."""
from __future__ import annotations

import os
import secrets
import sys
import uuid

import pytest


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
    or os.environ.get("SCB_TEST_CREDENTIALS_ISOLATED") == "1",
    # Реальный vault проверяет отдельный hosted job вне полного изолированного прогона.
    reason="Writes a unique synthetic entry to the disposable GitHub-hosted Windows vault",
)
def test_backup_key_export_and_import_use_windows_credential_manager(
    monkeypatch, tmp_path, capsys,
):
    from services import supplier_delivery_vault
    import runtime_backup as backup

    backend = supplier_delivery_vault._создать_windows_credential_backend()
    service = f"SteamCartManager/RuntimeBackup/CI-{uuid.uuid4().hex}"
    username = "backup"
    backup_passphrase = secrets.token_urlsafe(36)
    recovery_passphrase = secrets.token_urlsafe(36)

    class ScopedCredentialBackend:
        @property
        def persist(self):
            return backend.persist

        @persist.setter
        def persist(self, value):
            backend.persist = value

        @staticmethod
        def _service(requested_service):
            if requested_service != "SteamCartManager/RuntimeBackup":
                raise AssertionError("Unexpected credential service requested")
            return service

        def get_credential(self, requested_service, requested_username):
            return backend.get_credential(
                self._service(requested_service), requested_username,
            )

        def set_password(self, requested_service, requested_username, password):
            backend.set_password(
                self._service(requested_service), requested_username, password,
            )

    scoped_backend = ScopedCredentialBackend()
    monkeypatch.setattr(
        supplier_delivery_vault,
        "_создать_windows_credential_backend",
        lambda: scoped_backend,
    )
    bundle_path = tmp_path / "runtime-backup-key.scbkey"

    try:
        backend.persist = "local machine"
        backend.set_password(service, username, backup_passphrase)
        monkeypatch.setattr(backup, "getpass", lambda *_args: recovery_passphrase)

        assert backup.main(["export-key", "--output", str(bundle_path)]) == 0
        export_output = capsys.readouterr().out
        assert "Создана переносимая зашифрованная копия ключа" in export_output
        assert backup_passphrase not in export_output
        assert recovery_passphrase not in export_output
        assert backup_passphrase.encode("utf-8") not in bundle_path.read_bytes()

        backend.delete_password(service, username)
        assert backend.get_credential(service, username) is None

        assert backup.main(["import-key", "--bundle", str(bundle_path)]) == 0
        restored = backend.get_credential(service, username)
        assert restored is not None
        assert restored.username == username
        assert secrets.compare_digest(restored.password, backup_passphrase)
        # WinVaultKeyring normalizes CRED_PERSIST_LOCAL_MACHINE to integer 2.
        assert backend.persist == 2
        import_output = capsys.readouterr().out
        assert "Ключ резервной копии восстановлен" in import_output
        assert backup_passphrase not in import_output
        assert recovery_passphrase not in import_output
    finally:
        existing = backend.get_credential(service, username)
        if existing is not None:
            backend.delete_password(service, username)
