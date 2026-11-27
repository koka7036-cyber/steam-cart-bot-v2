"""Атомарный heartbeat процесса для внешнего наблюдателя."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path


def записать_heartbeat(путь: str | Path, *, revision: str, timestamp: float | None = None) -> None:
    if not revision.strip():
        raise ValueError("revision heartbeat обязательна")
    target = Path(путь)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"timestamp": time.time() if timestamp is None else timestamp, "pid": os.getpid(), "revision": revision}
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
