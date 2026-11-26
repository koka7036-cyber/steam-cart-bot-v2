"""Re-entrant interprocess locking for the bot's shared runtime data directory."""
from __future__ import annotations

import errno
import os
import sys
import threading
import time
from pathlib import Path
from typing import IO


class SharedDataLockError(RuntimeError):
    """Raised when exclusive access to shared runtime data cannot be obtained."""


def _is_lock_contention(exc: OSError) -> bool:
    contention_errnos = {errno.EACCES, errno.EAGAIN, errno.EDEADLK}
    if hasattr(errno, "EDEADLOCK"):
        contention_errnos.add(errno.EDEADLOCK)
    return exc.errno in contention_errnos or getattr(exc, "winerror", None) in {
        33,
        36,
    }


class InterProcessFileLock:
    """A thread-safe, same-thread reentrant OS lock backed by a permanent file.

    The process lock is released by the operating system when its owning process
    exits, including abnormal termination. The file itself is intentionally kept.
    """

    def __init__(
        self,
        path: str | os.PathLike[str],
        timeout: float = 10.0,
        *,
        create: bool = True,
    ):
        if timeout <= 0:
            raise ValueError("Lock timeout must be positive.")
        self.path = os.path.abspath(os.fspath(path))
        self.timeout = float(timeout)
        self.create = create
        self._thread_lock = threading.RLock()
        self._local = threading.local()

    def __enter__(self) -> InterProcessFileLock:
        deadline = time.monotonic() + self.timeout
        remaining = max(0.0, deadline - time.monotonic())
        if not self._thread_lock.acquire(timeout=remaining):
            raise SharedDataLockError(
                f"Timed out waiting for shared-data thread lock: {self.path}"
            )

        depth = getattr(self._local, "depth", 0)
        if depth:
            self._local.depth = depth + 1
            return self

        handle: IO[bytes] | None = None
        try:
            lock_path = Path(self.path)
            if self.create:
                lock_path.parent.mkdir(parents=True, exist_ok=True)
                handle = open(lock_path, "a+b", buffering=0)
            else:
                handle = open(lock_path, "r+b", buffering=0)
            # Windows can lock a byte past EOF. Lock before writing the sentinel
            # so concurrent first opens cannot write into another process's lock.
            self._acquire_os_lock(handle, deadline)
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                if not self.create:
                    raise SharedDataLockError(
                        f"Read-only lock file is empty: {self.path}"
                    )
                handle.write(b"\0")
            self._local.handle = handle
            self._local.depth = 1
            return self
        except Exception:
            try:
                if handle is not None:
                    handle.close()
            finally:
                self._thread_lock.release()
            raise

    def _acquire_os_lock(self, handle: IO[bytes], deadline: float) -> None:
        descriptor = handle.fileno()
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError as exc:
                if not _is_lock_contention(exc):
                    raise SharedDataLockError(
                        f"Could not lock shared runtime data: {self.path}"
                    ) from exc
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SharedDataLockError(
                        f"Timed out waiting for shared runtime data lock: {self.path}"
                    ) from exc
                time.sleep(min(0.05, remaining))

    def __exit__(self, exc_type, _exc_value, _traceback) -> bool:
        depth = getattr(self._local, "depth", 0)
        if depth <= 0:
            raise RuntimeError("Shared-data lock released by a thread that does not own it.")
        self._local.depth = depth - 1

        unlock_error = None
        if depth == 1:
            handle = self._local.handle
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError as error:
                unlock_error = SharedDataLockError(
                    f"Could not unlock shared runtime data: {self.path}"
                )
                unlock_error.__cause__ = error
            finally:
                handle.close()
                del self._local.handle
                del self._local.depth

        self._thread_lock.release()
        if unlock_error is not None and exc_type is None:
            raise unlock_error
        return False


class SharedThreadLock:
    """Preserve a subsystem thread lock while enforcing common lock ordering."""

    def __init__(self, process_lock: InterProcessFileLock):
        self._process_lock = process_lock
        self._thread_lock = threading.RLock()

    def __enter__(self) -> SharedThreadLock:
        self._process_lock.__enter__()
        try:
            if not self._thread_lock.acquire(timeout=self._process_lock.timeout):
                raise SharedDataLockError("Timed out waiting for subsystem thread lock.")
        except Exception:
            self._process_lock.__exit__(*sys.exc_info())
            raise
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        self._thread_lock.release()
        return self._process_lock.__exit__(exc_type, exc_value, traceback)
