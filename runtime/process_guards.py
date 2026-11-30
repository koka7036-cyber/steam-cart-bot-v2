"""Small POSIX process locks used by the optional Linux/VPS runtime."""
from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import BinaryIO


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
