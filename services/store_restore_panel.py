"""Проверка восстановления полной копии из настроенного каталога."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading

import runtime_backup as backup
from runtime.backup_recovery_proof import _plain_path

_ARCHIVE = re.compile(r"store-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.scbkp\Z", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)


def _separate(path: Path, other: Path) -> bool:
    return path != other and path not in other.parents and other not in path.parents


def _signature(path: Path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400):
        raise ValueError("Архив недоступен")
    return backup.archive_signature(info)


def _fingerprint(path, signature):
    return sha256(json.dumps([path.name, signature], separators=(",", ":")).encode()).hexdigest()


def _status_path(project, *, create=False):
    root = Path(project).expanduser()
    _plain_path(root / ".check")
    if not any((root / marker).is_file() for marker in ("listing_snapshots.py", "bot.py")):
        raise ValueError("Каталог проекта не подтверждён")
    folder = root / "var"
    if create:
        folder.mkdir(exist_ok=True)
    if not folder.exists() and not folder.is_symlink():
        return None
    _plain_path(folder / ".check")
    path = folder / "store-restore-check.json"
    if path.exists() or path.is_symlink():
        _signature(path)  # Не читать и не заменять ссылки.
    return path


def _read_status(project):
    path = _status_path(project)
    if path is None or not path.exists():
        return None
    info = path.lstat()
    if info.st_size > 1024:
        raise ValueError("Отметка проверки слишком велика")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened):
            raise ValueError("Отметка проверки изменилась")
        raw = stream.read(1025)
        if backup.archive_signature(os.fstat(stream.fileno())) != backup.archive_signature(opened):
            raise ValueError("Отметка проверки изменилась")
    if _signature(path) != backup.archive_signature(info) or len(raw) > 1024:
        raise ValueError("Отметка проверки слишком велика")
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) != {"version", "archive", "state", "checked_at", "files"}
            or type(data["version"]) is not int or data["version"] != 1
            or not isinstance(data["archive"], str) or not _DIGEST.fullmatch(data["archive"])
            or data["state"] not in ("verified", "failed")
            or type(data["files"]) is not int or not 0 <= data["files"] <= 10000
            or not isinstance(data["checked_at"], str)):
        raise ValueError("Отметка проверки некорректна")
    checked = datetime.fromisoformat(data["checked_at"])
    if checked.utcoffset() is None or checked > datetime.now(timezone.utc):
        raise ValueError("Время проверки некорректно")
    return data


def _write_status(project, fingerprint, state, files):
    path = _status_path(project, create=True)
    _read_status(project)  # Не перезаписываем неизвестный файл.
    record = {"version": 1, "archive": fingerprint, "state": state, "files": files,
              "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    fd, temporary = tempfile.mkstemp(prefix=".store-restore-check-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        _status_path(project)  # Повторно проверяем назначение перед заменой.
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return record["checked_at"]


class StoreRestorePanel:
    """Восстанавливает только последнюю копию в отдельный временный каталог."""

    def __init__(self, backup_directory, project_directory, data_directory):
        self.backup_directory = backup_directory
        self.project_directory = project_directory
        self.data_directory = data_directory
        self._lock = threading.Lock()

    def _latest(self):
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
                candidates.append(path)
        if not candidates:
            raise ValueError("Полная копия не найдена")
        archive = max(candidates, key=lambda path: path.name)
        return archive, _signature(archive), project, data, root

    def _record(self, project, fingerprint, state, files):
        try:
            return _write_status(project, fingerprint, state, files)
        except (OSError, ValueError):
            return None

    def status(self):
        try:
            archive, signature, project, _, _ = self._latest()
            record = _read_status(project)
        except (OSError, ValueError, TypeError, RecursionError):
            return {"state": "unavailable", "demo": False}
        if record is None:
            return {"state": "never", "demo": False}
        state = record["state"] if record["archive"] == _fingerprint(archive, signature) else "new_archive"
        return {"state": state, "checked_at": record["checked_at"], "files": record["files"], "demo": False}

    def rehearse(self, phrase):
        backup._passphrase_bytes(phrase)
        if not self._lock.acquire(blocking=False):
            raise ValueError("Проверка уже выполняется")
        try:
            archive, before, project, data, root = self._latest()
            fingerprint = _fingerprint(archive, before)
            work = Path(tempfile.gettempdir())
            _plain_path(work / ".check")
            work = work.resolve(strict=True)
            if not all(_separate(work, path) for path in (project, data, root)):
                raise ValueError("Временный каталог должен быть отдельным")
            try:
                with tempfile.TemporaryDirectory(prefix="steam-cart-restore-drill-", dir=work) as temporary:
                    target = Path(temporary) / "restored"
                    backup.restore_backup(archive, target, phrase, required_files=backup._STORE_DATA_FILES)
                    result = backup.verify_restored_backup(archive, target, phrase, required_files=backup._STORE_DATA_FILES)
                    if _signature(archive) != before:
                        raise ValueError("Архив изменился во время проверки")
            except Exception:
                self._record(project, fingerprint, "failed", 0)
                raise
            saved_at = self._record(project, fingerprint, "verified", result["files"])
            return {"files": result["files"], "source_bytes": result["source_bytes"],
                    "checked_at": saved_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "status_saved": saved_at is not None, "demo": False}
        finally:
            self._lock.release()


class DemoStoreRestorePanel:
    def __init__(self):
        self._last = {"state": "never", "demo": True}

    def status(self):
        return dict(self._last)

    def rehearse(self, phrase):
        backup._passphrase_bytes(phrase)
        checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._last = {"state": "verified", "checked_at": checked, "files": 5, "demo": True}
        return {"files": 5, "source_bytes": 0, "checked_at": checked, "status_saved": True, "demo": True}
