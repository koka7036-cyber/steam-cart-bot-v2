"""Локальное хранилище ссылок на удалённые ASF IPC без паролей."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления,
)
from services.asf_remote_instances import (
    _LIMIT_BYTES, _parse_remote_instances, _read_config,
)


class ConflictRemoteAsfStore(ValueError):
    """Настройки были изменены после получения снимка."""


def _encoded(entries: list[dict]) -> bytes:
    try:
        return json.dumps(
            {"экземпляры": entries}, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ValueError("Настройки удалённых ASF должны быть корректным JSON.") from None


def _snapshot(entries: list[dict]) -> dict:
    payload = _encoded(entries)
    if len(payload) > _LIMIT_BYTES:
        raise ValueError("Настройки удалённых ASF превышают допустимый размер.")
    copied = json.loads(payload)["экземпляры"]
    _parse_remote_instances(copied, allow_empty=True)
    return {"версия": hashlib.sha256(payload).hexdigest(), "экземпляры": copied}


def _regular(path: Path) -> os.stat_result | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or _точка_перенаправления(info) or info.st_nlink != 1:
        raise ValueError("Файл настроек ASF должен быть обычным файлом без ссылок.")
    return info


class RemoteAsfStore:
    """Хранилище проекта с атомарной записью и проверкой версии."""

    def __init__(self, project_root: str | Path, *, environment=None, transport=None):
        self._root = Path(os.path.abspath(project_root))
        self._directory = self._root / "var" / "asf-remote"
        self._path = self._directory / "instances.json"
        self._lock_path = self._directory / ".instances.lock"
        self._environment = environment
        self._transport = transport
        self._lock = threading.RLock()

    def _directories(self, *, create: bool = False) -> bool:
        if _сетевой_путь(self._root) or _каталог_и_родители_обычные(self._root) is not True:
            raise ValueError("Каталог проекта должен быть локальным и не содержать ссылок.")
        for path in (self._root / "var", self._directory):
            try:
                info = path.lstat()
            except FileNotFoundError:
                if not create:
                    return False
                try:
                    path.mkdir()
                except FileExistsError:
                    pass
                info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or _точка_перенаправления(info):
                raise ValueError("Каталог настроек ASF не должен содержать перенаправлений.")
        return True

    def snapshot(self) -> dict:
        if not self._directories() or _regular(self._path) is None:
            return _snapshot([])
        before = _regular(self._path)
        document = _read_config(self._path)
        after = _regular(self._path)
        if before is None or after is None or not os.path.samestat(before, after):
            raise ValueError("Файл настроек ASF изменился во время чтения.")
        return _snapshot(document["экземпляры"])

    def _readme(self) -> None:
        path = self._directory / "README.md"
        if _regular(path) is not None:
            return
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(path, flags, 0o600)
        except FileExistsError:
            _regular(path)
            return
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(
                "# Настройки удалённых ASF\n\n"
                "В instances.json хранятся адреса IPC, имена ботов и имена переменных окружения. "
                "Значения паролей сюда не записываются. Файл .instances.lock используется для "
                "согласования записи между процессами. Папка исключена из Git.\n"
            )
            stream.flush()
            os.fsync(stream.fileno())

    @contextmanager
    def _writer_lock(self):
        descriptor = None
        locked = False
        try:
            _regular(self._lock_path)
            flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(self._lock_path, flags, 0o600)
            info = os.fstat(descriptor)
            current = _regular(self._lock_path)
            if current is None or not stat.S_ISREG(info.st_mode) or not os.path.samestat(info, current):
                raise ValueError("Файл блокировки ASF изменился.")
            deadline = time.monotonic() + 5
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        os.lseek(descriptor, 0, os.SEEK_SET)
                        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError as error:
                    if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) or time.monotonic() >= deadline:
                        raise ValueError("Не удалось заблокировать настройки ASF.") from None
                    time.sleep(0.05)
            yield
        except OSError:
            raise ValueError("Не удалось сохранить настройки ASF.") from None
        finally:
            if descriptor is not None:
                if locked:
                    try:
                        if os.name == "nt":
                            import msvcrt
                            os.lseek(descriptor, 0, os.SEEK_SET)
                            msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(descriptor, fcntl.LOCK_UN)
                    except OSError:
                        pass
                os.close(descriptor)

    def save(self, instances: list[dict], expected_revision: str) -> dict:
        if not isinstance(instances, list):
            raise ValueError("Список удалённых ASF задан некорректно.")
        if not isinstance(expected_revision, str) or re.fullmatch(r"[0-9a-f]{64}", expected_revision) is None:
            raise ValueError("Версия настроек ASF задана некорректно.")
        candidate = _snapshot(instances)
        payload = _encoded(candidate["экземпляры"]) + b"\n"
        if len(payload) > _LIMIT_BYTES:
            raise ValueError("Настройки удалённых ASF превышают допустимый размер.")
        temporary = None
        temporary_info = None
        try:
            with self._lock:
                self._directories(create=True)
                self._readme()
                with self._writer_lock():
                    if self.snapshot()["версия"] != expected_revision:
                        raise ConflictRemoteAsfStore("Настройки ASF изменились. Обновите снимок.")
                    self._directories()
                    descriptor, temporary = tempfile.mkstemp(prefix=".instances-", suffix=".tmp", dir=self._directory)
                    with os.fdopen(descriptor, "wb") as stream:
                        temporary_info = os.fstat(stream.fileno())
                        stream.write(payload)
                        stream.flush()
                        os.fsync(stream.fileno())
                    self._directories()
                    if self.snapshot()["версия"] != expected_revision:
                        raise ConflictRemoteAsfStore("Настройки ASF изменились во время сохранения.")
                    current = _regular(Path(temporary))
                    if current is None or not os.path.samestat(temporary_info, current):
                        raise ValueError("Временный файл настроек ASF изменился.")
                    _regular(self._path)
                    os.replace(temporary, self._path)
                    temporary = None
        finally:
            if temporary is not None and temporary_info is not None:
                try:
                    current = _regular(Path(temporary))
                    if current is not None and os.path.samestat(temporary_info, current):
                        os.unlink(temporary)
                except (OSError, ValueError):
                    pass
        return candidate

    def _registry(self):
        entries = self.snapshot()["экземпляры"]
        options = {"environment": self._environment, "allow_empty": True}
        if self._transport is not None:
            options["transport"] = self._transport
        return _parse_remote_instances(entries, **options)

    def list_public(self):
        return self._registry().list_public()

    def client_for_bot(self, name):
        return self._registry().client_for_bot(name)

    def inspect_instance(self, instance_id, bot_names, *, expected_ids=None):
        """Диагностировать выбранный экземпляр по одному снимку настроек."""
        return self._registry().inspect_instance(instance_id, bot_names, expected_ids=expected_ids)
