"""Проверка восстановления полной копии из настроенного каталога."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import stat
import tempfile
import threading

import runtime_backup as backup
from runtime.backup_recovery_proof import _plain_path

_ARCHIVE = re.compile(r"store-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.scbkp\Z", re.ASCII)


def _separate(path: Path, other: Path) -> bool:
    return path != other and path not in other.parents and other not in path.parents


def _signature(path: Path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ValueError("Архив недоступен")
    return backup.archive_signature(info)


class StoreRestorePanel:
    """Восстанавливает только последнюю копию в отдельный временный каталог."""

    def __init__(self, backup_directory, project_directory, data_directory):
        self.backup_directory = backup_directory
        self.project_directory = project_directory
        self.data_directory = data_directory
        self._lock = threading.Lock()

    def rehearse(self, phrase):
        backup._passphrase_bytes(phrase)
        if not self._lock.acquire(blocking=False):
            raise ValueError("Проверка уже выполняется")
        try:
            if not all((self.backup_directory, self.project_directory, self.data_directory)):
                raise ValueError("Каталоги не настроены")
            root = Path(self.backup_directory).expanduser()
            project = Path(self.project_directory).expanduser().resolve(strict=True)
            data = Path(self.data_directory).expanduser().resolve(strict=True)
            _plain_path(root / ".check")
            root = root.resolve(strict=True)
            if not _separate(root, project) or not _separate(root, data):
                raise ValueError("Каталог копий должен быть отдельно от проекта и данных")
            candidates = []
            for index, path in enumerate(root.iterdir(), 1):
                if index > 10000:
                    raise ValueError("Слишком много файлов")
                if _ARCHIVE.fullmatch(path.name):
                    candidates.append((path.name, path, _signature(path)))
            if not candidates:
                raise ValueError("Полная копия не найдена")
            _, archive, before = max(candidates, key=lambda item: item[0])
            work = Path(tempfile.gettempdir())
            _plain_path(work / ".check")
            work = work.resolve(strict=True)
            if not all(_separate(work, path) for path in (project, data, root)):
                raise ValueError("Временный каталог должен быть отдельным")
            with tempfile.TemporaryDirectory(prefix="steam-cart-restore-drill-", dir=work) as temporary:
                target = Path(temporary) / "restored"
                backup.restore_backup(archive, target, phrase, required_files=backup._STORE_DATA_FILES)
                result = backup.verify_restored_backup(archive, target, phrase, required_files=backup._STORE_DATA_FILES)
                if _signature(archive) != before:
                    raise ValueError("Архив изменился во время проверки")
            return {"files": result["files"], "source_bytes": result["source_bytes"],
                    "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "demo": False}
        finally:
            self._lock.release()


class DemoStoreRestorePanel:
    def rehearse(self, phrase):
        backup._passphrase_bytes(phrase)
        return {"files": 5, "source_bytes": 0,
                "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "demo": True}
