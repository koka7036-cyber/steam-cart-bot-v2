"""Periodic, verified snapshots of bot runtime data."""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from offline_recovery import OfflineRecoveryError, create_backup


DEFAULT_INTERVAL_SECONDS = 6 * 60 * 60


def default_backup_root(data_dir: str | os.PathLike[str]) -> Path:
    """Resolve a persistent per-user backup directory outside runtime data."""
    configured = os.environ.get("CARDBOT_BACKUP_DIR", "").strip()
    if configured:
        root = Path(configured).expanduser().resolve()
    else:
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            base = Path(local_app_data).expanduser()
        elif os.name == "nt":
            base = Path.home() / "AppData" / "Local"
        else:
            base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        root = (base / "SteamCartBot" / "backups").resolve()

    runtime = Path(data_dir).expanduser().resolve()
    if root == runtime or runtime in root.parents:
        raise OfflineRecoveryError(
            "Каталог резервных копий должен находиться вне runtime-каталога."
        )
    return root


class ScheduledBackupWorker:
    """Create and verify a full runtime snapshot on startup and periodically."""

    def __init__(
        self,
        data_dir: str | os.PathLike[str],
        destination_root: str | os.PathLike[str],
        *,
        lock: Any,
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
        logger: logging.Logger | None = None,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("Интервал резервного копирования должен быть положительным.")
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.destination_root = Path(destination_root).expanduser().resolve()
        if (
            self.destination_root == self.data_dir
            or self.data_dir in self.destination_root.parents
        ):
            raise OfflineRecoveryError(
                "Каталог резервных копий должен находиться вне runtime-каталога."
            )
        self.lock = lock
        self.interval_seconds = float(interval_seconds)
        self.logger = logger or logging.getLogger(__name__)
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._successful_backups = 0
        self._last_backup_directory: str | None = None
        self._last_error: str | None = None

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "running": bool(self._thread and self._thread.is_alive()),
                "successful_backups": self._successful_backups,
                "last_backup_directory": self._last_backup_directory,
                "last_error": self._last_error,
            }

    def start(self) -> bool:
        with self._state_lock:
            if self._thread and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="steam-cart-backup",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, *, timeout: float = 10.0) -> bool:
        self._stop_event.set()
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout=max(0.0, timeout))
        return not thread.is_alive()

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self._backup_once()
            if self._stop_event.wait(self.interval_seconds):
                break

    def _backup_once(self) -> None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        destination = self.destination_root / f"steam-cart-bot-backup-{stamp}"
        try:
            result = create_backup(self.data_dir, destination, lock=self.lock)
            with self._state_lock:
                self._successful_backups += 1
                self._last_backup_directory = result["backup_directory"]
                self._last_error = None
            self.logger.info(
                "Автоматическая резервная копия создана и проверена (%s файлов).",
                result["files_checked"],
            )
        except Exception as exc:
            error = f"Не удалось создать или проверить резервную копию ({type(exc).__name__})."
            with self._state_lock:
                self._last_error = error
            self.logger.error("%s", error)
