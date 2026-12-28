"""Опциональные согласованные копии работающего магазина."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import logging
from pathlib import Path
import secrets
import threading

import runtime_backup as backup
from runtime.backup_recovery_proof import _plain_path, verify_recovery_proof
from runtime.backup_run_status import write_backup_run_status
from runtime.process_guards import acquire_store_snapshot_guard
from runtime.store_operation_gate import StoreOperationGate


class StoreBackupService:
    """Копирует только при явной настройке и проверенном переносимом ключе."""

    def __init__(
        self, *, data_dir: Path, project_dir: Path, output_dir: Path, proof_file: Path,
        gate: StoreOperationGate, credential_source: str = "windows", logger: logging.Logger | None = None,
    ) -> None:
        self.data_dir = Path(data_dir).resolve(strict=True)
        self.project_dir = Path(project_dir).resolve(strict=True)
        self.output_dir = Path(output_dir)
        self.proof_file = Path(proof_file)
        self.gate = gate
        if credential_source not in ("windows", "systemd"):
            raise ValueError("Неизвестный источник ключа копирования.")
        self.credential_source = credential_source
        self.logger = logger or logging.getLogger(__name__)
        self._running = threading.Lock()

    def validate_paths(self) -> None:
        _plain_path(self.output_dir / ".check")
        _plain_path(self.proof_file)
        output = self.output_dir.resolve(strict=True)
        proof = self.proof_file.resolve(strict=False)
        for root in (self.data_dir, self.project_dir):
            if output == root or root in output.parents:
                raise ValueError("Каталог копий должен находиться вне проекта и данных.")
        if self.data_dir in proof.parents:
            raise ValueError("Подтверждение должно находиться вне данных магазина.")
        if self.data_dir == self.project_dir or self.data_dir in self.project_dir.parents or self.project_dir in self.data_dir.parents:
            raise ValueError("Каталоги проекта и данных должны быть раздельными.")
        if not self.output_dir.is_dir():
            raise ValueError("Каталог копий не найден.")

    @contextmanager
    def _pause_writers(self):
        with self.gate.pause(timeout=30):
            guard = acquire_store_snapshot_guard(self.data_dir)
            if guard is None:
                raise RuntimeError("Каталог снимка занят.")
            with guard:
                yield

    def create_once(self) -> Path:
        if not self._running.acquire(blocking=False):
            raise RuntimeError("Копирование уже выполняется.")
        try:
            self.validate_paths()
            passphrase = (backup._read_windows_backup_passphrase() if self.credential_source == "windows"
                          else backup._read_systemd_backup_passphrase())
            verify_recovery_proof(self.proof_file, passphrase)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            output = self.output_dir / f"store-{stamp}-{secrets.token_hex(4)}.scbkp"
            backup.create_coordinated_store_backup(
                self.data_dir, output, passphrase, self._pause_writers, project_dir=self.project_dir,
                verify_before_publish=True,
            )
            backup.verify_backup(output, passphrase, required_files=(
                name for name in backup._STORE_DATA_FILES if name not in backup._OPTIONAL_STORE_DATABASE_FILES
            ), record_verification=True)
            return output
        finally:
            self._running.release()

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                self.create_once()
            except Exception as exc:
                self.logger.error("Резервная копия магазина не подтверждена (%s).", type(exc).__name__)
                self._record_status(verified=False)
                delay = 15 * 60
            else:
                self.logger.info("Зашифрованная копия магазина создана и проверена.")
                self._record_status(verified=True)
                delay = 6 * 60 * 60
            stop.wait(delay)

    def _record_status(self, *, verified: bool) -> None:
        try:
            self.validate_paths()
            write_backup_run_status(self.output_dir, verified=verified)
        except (OSError, ValueError) as exc:
            self.logger.warning("Не удалось записать состояние копирования (%s).", type(exc).__name__)
