"""Управление проектными копиями из локальной панели."""
from __future__ import annotations

from datetime import datetime, timezone
import hmac
from pathlib import Path
import re
import secrets
import threading
from uuid import uuid4

from services import listing_backup
from services.listing_storage import _plain, listing_storage_path

_ID = re.compile(r"[0-9a-f]{32}\Z")


def _identity(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError("Некорректный номер копии")
    return value


class ListingBackupPanel:
    def __init__(self, project: Path):
        self.project = project
        self._lock = threading.Lock()

    def _folder(self, name, create=False):
        base = listing_storage_path(self.project, "listing-rules.sqlite3", create=create).parent
        folder = base / name
        if create:
            folder.mkdir(exist_ok=True)
        if folder.exists() or folder.is_symlink():
            _plain(folder, directory=True)
        return folder

    def _archive(self, identity):
        path = self._folder("listing-backups") / (_identity(identity) + ".scb")
        _plain(path)
        return path

    def list(self):
        try:
            folder = self._folder("listing-backups")
        except FileNotFoundError:
            return []
        if not folder.exists():
            return []
        entries = []
        for path in folder.iterdir():
            if path.suffix != ".scb" or not _ID.fullmatch(path.stem):
                continue
            _plain(path)
            info = path.stat()
            entries.append({"id": path.stem, "created_at": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(),
                            "bytes": info.st_size})
            if len(entries) > 1000:
                raise ValueError("Слишком много резервных копий")
        return sorted(entries, key=lambda item: item["created_at"], reverse=True)

    def execute(self, action, phrase, identity=None):
        if action not in ("create", "verify", "restore") or (action == "create" and identity is not None):
            raise ValueError("Некорректное действие")
        if not self._lock.acquire(blocking=False):
            raise ValueError("Другая операция резервирования ещё выполняется")
        try:
            if action == "create":
                from runtime_backup import _passphrase_bytes
                _passphrase_bytes(phrase)
                if len(self.list()) >= 1000:
                    raise ValueError("Достигнут лимит резервных копий")
                identity = uuid4().hex
                target = self._folder("listing-backups", create=True) / (identity + ".scb")
                result = listing_backup.create(self.project, target, phrase)
            elif action == "verify":
                result = listing_backup.verify(self._archive(identity), phrase)
            else:
                archive = self._archive(identity)
                destination = self._folder("listing-restore-checks", create=True) / uuid4().hex
                result = listing_backup.restore(archive, destination, phrase)
                result["destination"] = "var/listing-restore-checks/" + destination.name
            return {**result, "id": identity, "demo": False}
        finally:
            self._lock.release()


class DemoListingBackupPanel:
    """Синтетические операции без файлов и сохранения парольной фразы."""

    def __init__(self):
        self._entries = {}
        self._lock = threading.Lock()
        self._key = secrets.token_bytes(32)

    def list(self):
        with self._lock:
            return [dict(entry[0]) for entry in self._entries.values()][::-1]

    def execute(self, action, phrase, identity=None):
        from runtime_backup import _passphrase_bytes
        digest = hmac.digest(self._key, _passphrase_bytes(phrase), "sha256")
        with self._lock:
            if action == "create" and identity is None:
                if len(self._entries) >= 1000:
                    raise ValueError("Достигнут лимит резервных копий")
                identity = uuid4().hex
                entry = {"id": identity, "created_at": datetime.now(timezone.utc).isoformat(), "bytes": 0}
                self._entries[identity] = (entry, digest)
            elif action in ("verify", "restore"):
                entry = self._entries.get(_identity(identity))
                if not entry or not hmac.compare_digest(entry[1], digest):
                    raise ValueError("Копия или парольная фраза не подтверждены")
            else:
                raise ValueError("Некорректное действие")
            return {"id": identity, "files": 1, "source_bytes": 0, "demo": True,
                    **({"destination": "Демо, восстановление в памяти"} if action == "restore" else {})}
