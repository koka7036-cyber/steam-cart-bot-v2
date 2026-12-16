"""Small POSIX process locks used by the optional Linux/VPS runtime."""
from __future__ import annotations

import hashlib
import errno
import os
import re
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO


STORE_DATA_LOCK_NAME = ".cardbot-store-data.lock"
STORE_SNAPSHOT_LOCK_NAME = ".cardbot-store-snapshot.lock"
BACKUP_KEY_IMPORT_LOCK_NAME = ".steam-cart-runtime-backup-key-import.lock"


def _acquire_store_lock(data_dir: str | os.PathLike[str], name: str) -> BinaryIO | None:
    path = Path(data_dir).resolve(strict=True) / name
    try:
        previous = path.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(previous.st_mode) or (
            getattr(previous, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OSError("store lock is not a regular file")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    stream = os.fdopen(os.open(path, flags, 0o600), "r+b", buffering=0)
    try:
        opened = os.fstat(stream.fileno())
        current = path.lstat()
        if not (
            stat.S_ISREG(current.st_mode)
            and not getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and os.path.samestat(opened, current)
        ):
            raise OSError("store lock changed during open")
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        stream.close()
        if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
            return None
        raise
    except BaseException:
        stream.close()
        raise
    return stream


def acquire_store_data_lock(data_dir: str | os.PathLike[str]) -> BinaryIO | None:
    """Prevent a second bot or offline store backup on the same host."""
    return _acquire_store_lock(data_dir, STORE_DATA_LOCK_NAME)


def acquire_store_snapshot_guard(data_dir: str | os.PathLike[str]) -> BinaryIO | None:
    """Exclude cooperating metadata writers while a store snapshot is read."""
    return _acquire_store_lock(data_dir, STORE_SNAPSHOT_LOCK_NAME)


def acquire_backup_key_import_lock(lock_dir: str | os.PathLike[str]) -> BinaryIO | None:
    """Serialize no-overwrite backup-key imports across local processes."""
    return _acquire_store_lock(lock_dir, BACKUP_KEY_IMPORT_LOCK_NAME)


def acquire_polling_instance(project_dir: str | os.PathLike[str]):
    """Return the existing Telegram polling guard, or None if occupied."""
    if os.name != "nt":
        return acquire_posix_file_lock("telegram-polling", project_dir)

    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    create_mutex.restype = ctypes.c_void_p
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [ctypes.c_void_p]
    close_handle.restype = ctypes.c_bool
    ctypes.set_last_error(0)
    handle = create_mutex(None, True, "Local\\CardBotPythonTelegramPolling")
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    if error == 183:  # ERROR_ALREADY_EXISTS
        close_handle(handle)
        return None
    return handle


@contextmanager
def acquire_polling_guard(project_dir: str | os.PathLike[str]):
    handle = acquire_polling_instance(project_dir)
    try:
        yield handle is not None
    finally:
        if handle is not None:
            if os.name == "nt":
                import ctypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.ReleaseMutex.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.ReleaseMutex(handle)
                kernel32.CloseHandle(handle)
            else:
                handle.close()


def acquire_posix_file_lock(
    name: str,
    project_dir: str | os.PathLike[str],
    *,
    timeout_ms: int = 0,
) -> BinaryIO | None:
    """Acquire a per-project advisory lock, or return ``None`` if busy.

    A zero timeout is non-blocking. Positive timeouts raise ``TimeoutError``
    when the lock stays busy. Closing the returned file releases the lock.
    Lock files intentionally remain in the system temporary directory: unlinking
    a held flock file could let another process lock a different inode.
    """
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_-]{1,48}", name):
        raise ValueError("invalid process lock name")
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or timeout_ms < 0:
        raise ValueError("invalid process lock timeout")

    import fcntl

    project_key = hashlib.sha256(
        os.fsencode(os.path.realpath(os.fspath(project_dir)))
    ).hexdigest()[:24]
    user_key = str(os.geteuid()) if hasattr(os, "geteuid") else "user"
    path = Path(tempfile.gettempdir()) / f"steam-cart-bot-v2-{user_key}-{project_key}-{name}.lock"
    flags = os.O_CREAT | os.O_RDWR
    flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        file_stat = os.fstat(descriptor)
        if not stat.S_ISREG(file_stat.st_mode):
            raise OSError("process lock is not a regular file")
        if hasattr(os, "geteuid") and file_stat.st_uid != os.geteuid():
            raise OSError("process lock is owned by another user")
        os.fchmod(descriptor, 0o600)
        stream = os.fdopen(descriptor, "r+b", buffering=0)
    except BaseException:
        os.close(descriptor)
        raise

    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return stream
        except BlockingIOError:
            if timeout_ms == 0 or time.monotonic() >= deadline:
                stream.close()
                if timeout_ms == 0:
                    return None
                raise TimeoutError("process lock remained busy")
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
        except BaseException:
            stream.close()
            raise
